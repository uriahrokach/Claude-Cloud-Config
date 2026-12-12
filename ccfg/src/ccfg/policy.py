"""Claude Code ``policyHelper`` entry point.

Contract with Claude Code: run with no arguments, print one JSON object
``{"managedSettings": {...}}`` to stdout and exit 0. A non-zero exit, a timeout or invalid
output makes Claude Code refuse to start, so this module never fails: it degrades through

    effective policy (logged in) -> cached effective -> baseline -> cached baseline -> built-in

and adds a startup announcement telling the user to log in when they are not.
"""

from __future__ import annotations

import contextlib
import enum
import json
import os
import shlex
import sys
import threading
from dataclasses import dataclass
from importlib import resources
from pathlib import Path
from typing import Any

import httpx

from ccfg.config import ClientConfig, ConfigError
from ccfg.oidc import RefreshError, refresh
from ccfg.tokens import TokenSet, TokenStore, default_token_store

NOT_LOGGED_IN = (
    "You are not logged in - please run `ccfg login` to receive your custom configuration."
)
SESSION_EXPIRED = (
    "Your login has expired - please run `ccfg login` to receive your custom configuration."
)
HTTP_TIMEOUT_SECONDS = 3.0
# Claude Code's default policyHelper timeout is 10s; answer well before it.
DEADLINE_SECONDS = 7.0


class PolicySource(enum.StrEnum):
    EFFECTIVE = "effective"
    CACHED_EFFECTIVE = "cached-effective"
    BASELINE = "baseline"
    CACHED_BASELINE = "cached-baseline"
    BUILTIN = "builtin"


@dataclass(frozen=True, slots=True)
class Resolution:
    settings: dict[str, Any]
    source: PolicySource
    version: str | None = None
    announcement: str | None = None

    def managed_settings(self, hook: str | None = None) -> dict[str, Any]:
        """The settings for Claude Code, plus the login reminder when one is due.

        The reminder is shown twice: as a startup announcement, which Claude Code may fold
        under "N more notices hidden", and as a SessionStart hook warning inside the session.
        """
        if self.announcement is None:
            return self.settings
        # Claude Code shows one random entry when there are several: show only ours.
        settings = {**self.settings, "companyAnnouncements": [self.announcement]}
        if hook is not None:
            settings["hooks"] = _with_session_start_hook(settings.get("hooks"), hook)
        return settings


def _with_session_start_hook(hooks: Any, command: str) -> dict[str, Any]:
    """Append our hook without dropping hooks the org policy defines."""
    merged = dict(hooks) if isinstance(hooks, dict) else {}
    merged["SessionStart"] = [
        *(merged.get("SessionStart") or []),
        {
            "matcher": "startup|resume",
            "hooks": [{"type": "command", "command": command, "timeout": 10}],
        },
    ]
    return merged


def hook_command() -> str:
    """Command line for ``ccfg hook session-start``, using the ccfg next to this helper.

    Claude Code runs hook commands through a shell, so the path is quoted for it.
    """
    name = "ccfg.exe" if os.name == "nt" else "ccfg"
    executable = Path(sys.argv[0]).with_name(name)
    if not executable.is_file():
        return "ccfg hook session-start"
    if os.name == "nt":
        return f'"{executable}" hook session-start'
    return f"{shlex.quote(str(executable))} hook session-start"


class PolicyCache:
    """Last known good policies, so an outage never leaves a machine without policy."""

    def __init__(self, directory: Path) -> None:
        self._directory = directory

    def read(self, name: str) -> dict[str, Any] | None:
        try:
            data = json.loads((self._directory / f"{name}.json").read_text(encoding="utf-8"))
        except (FileNotFoundError, ValueError):
            return None
        return data if isinstance(data, dict) else None

    def write(self, name: str, data: dict[str, Any]) -> None:
        self._directory.mkdir(parents=True, exist_ok=True)
        target = self._directory / f"{name}.json"
        tmp = target.with_suffix(".tmp")
        tmp.write_text(json.dumps(data), encoding="utf-8")
        tmp.replace(target)

    def clear(self, name: str) -> None:
        (self._directory / f"{name}.json").unlink(missing_ok=True)


def builtin_baseline() -> dict[str, Any]:
    return json.loads(resources.files("ccfg").joinpath("fallback_baseline.json").read_text())


def resolve(
    *, server_url: str, store: TokenStore, client: httpx.Client, cache: PolicyCache
) -> Resolution:
    tokens = _load_tokens(store)
    if tokens is None:
        return _resolve_baseline(server_url, client, cache, NOT_LOGGED_IN)
    try:
        tokens = _fresh_tokens(client, store, tokens)
        envelope = _fetch(client, f"{server_url}/v1/policy/effective", tokens.access_token)
        cache.write("effective", envelope)
        return _from_envelope(envelope, PolicySource.EFFECTIVE)
    except RefreshError:
        cache.clear("effective")
        return _resolve_baseline(server_url, client, cache, SESSION_EXPIRED)
    except (httpx.HTTPError, ValueError, KeyError, TypeError):
        if cached := cache.read("effective"):
            return _from_envelope(cached, PolicySource.CACHED_EFFECTIVE)
        return _resolve_baseline(server_url, client, cache, announcement=None)


def _resolve_baseline(
    server_url: str, client: httpx.Client, cache: PolicyCache, announcement: str | None
) -> Resolution:
    """The org policy: from the server, else the cache, else the copy built into ccfg."""
    try:
        envelope = _fetch(client, f"{server_url}/v1/policy/baseline", token=None)
        cache.write("baseline", envelope)
        return _from_envelope(envelope, PolicySource.BASELINE, announcement)
    except (httpx.HTTPError, ValueError, KeyError, TypeError):
        cached = cache.read("baseline")
    if cached is None:
        return Resolution(builtin_baseline(), PolicySource.BUILTIN, announcement=announcement)
    return _from_envelope(cached, PolicySource.CACHED_BASELINE, announcement)


def resolve_default() -> Resolution:
    try:
        config = ClientConfig.load()
    except ConfigError:
        return Resolution(builtin_baseline(), PolicySource.BUILTIN, announcement=NOT_LOGGED_IN)
    cache = PolicyCache(config.cache_dir)
    with httpx.Client(timeout=HTTP_TIMEOUT_SECONDS) as client:
        resolution = resolve(
            server_url=config.server_url,
            store=default_token_store(config.data_dir),
            client=client,
            cache=cache,
        )
    _record_last_run(cache, resolution)
    return resolution


def main() -> None:
    """Entry point for ``ccfg-policy``. Always prints a policy and exits 0."""
    outcome: list[Resolution] = []

    def work() -> None:
        try:
            outcome.append(resolve_default())
        except Exception as exc:
            print(f"ccfg: falling back to built-in baseline: {exc!r}", file=sys.stderr)

    worker = threading.Thread(target=work, daemon=True)
    worker.start()
    worker.join(DEADLINE_SECONDS)
    resolution = outcome[0] if outcome else Resolution(builtin_baseline(), PolicySource.BUILTIN)

    settings = resolution.managed_settings(hook_command())
    sys.stdout.write(json.dumps({"managedSettings": settings}))
    sys.stdout.flush()
    print(f"ccfg: policy source={resolution.source} version={resolution.version}", file=sys.stderr)
    sys.stderr.flush()
    # A worker stuck on the network must not hold the process open past the deadline.
    os._exit(0)


def _load_tokens(store: TokenStore) -> TokenSet | None:
    try:
        return store.load()
    except Exception:
        return None


def _fresh_tokens(client: httpx.Client, store: TokenStore, tokens: TokenSet) -> TokenSet:
    if tokens.access_token_valid():
        return tokens
    refreshed = refresh(client, tokens)
    store.save(refreshed)
    return refreshed


def _fetch(client: httpx.Client, url: str, token: str | None) -> dict[str, Any]:
    headers = {"Authorization": f"Bearer {token}"} if token else {}
    response = client.get(url, headers=headers)
    if token and response.status_code in (401, 403):
        raise RefreshError(response.text)
    response.raise_for_status()
    envelope = response.json()
    if not isinstance(envelope.get("managedSettings"), dict):
        raise ValueError("response has no managedSettings object")
    return envelope


def _from_envelope(
    envelope: dict[str, Any], source: PolicySource, announcement: str | None = None
) -> Resolution:
    return Resolution(envelope["managedSettings"], source, envelope.get("version"), announcement)


def _record_last_run(cache: PolicyCache, resolution: Resolution) -> None:
    with contextlib.suppress(OSError):
        cache.write(
            "last-run",
            {
                "source": resolution.source,
                "version": resolution.version,
                "announcement": resolution.announcement,
            },
        )
