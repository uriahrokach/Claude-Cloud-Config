"""Claude Code ``policyHelper``: gives Claude Code the company defaults the user has not overridden.

Claude Code ranks this output above the user's own settings, so anything the user has set is
left out. Claude Code refuses to start when its helper fails, so problems are only logged.
"""

import json
import os
import sys
import threading
import tomllib
import urllib.request
from pathlib import Path
from typing import Any

CACHE_FILE = Path.home() / ".cache" / "ccfg" / "defaults.json"
REQUEST_TIMEOUT_SECONDS = 3
# Covers what the request timeout does not, such as slow DNS. Claude Code gives up after 10 s.
DEADLINE_SECONDS = 7


def main() -> None:
    refresh = threading.Thread(target=refresh_cache, daemon=True)
    refresh.start()
    refresh.join(DEADLINE_SECONDS)

    settings = without_user_choices(read_json(CACHE_FILE), read_json(user_settings_file()))
    print(json.dumps({"managedSettings": settings}))


def without_user_choices(defaults: dict[str, Any], user: dict[str, Any]) -> dict[str, Any]:
    """Return the defaults for everything the user has not set."""
    remaining = {}
    for key, default in defaults.items():
        if key not in user:
            remaining[key] = default
        elif isinstance(default, dict) and isinstance(user[key], dict):
            remaining[key] = without_user_choices(default, user[key])
        elif key == "deny" and user[key]:
            # Claude Code combines both lists, so adding a rule does not drop the company's.
            remaining[key] = default
    return remaining


def refresh_cache() -> None:
    """Download the defaults. On failure, the previous download stays in use."""
    try:
        url = f"{server_url()}/v1/defaults"
        with urllib.request.urlopen(url, timeout=REQUEST_TIMEOUT_SECONDS) as response:  # noqa: S310
            defaults = json.load(response)
        CACHE_FILE.parent.mkdir(parents=True, exist_ok=True)
        # Several sessions can refresh at once, so each writes its own file and swaps it in.
        temporary_file = CACHE_FILE.with_suffix(f".{os.getpid()}.tmp")
        temporary_file.write_text(json.dumps(defaults), encoding="utf-8")
        temporary_file.replace(CACHE_FILE)
    except (OSError, ValueError) as error:
        print(f"ccfg: could not refresh the company defaults: {error}", file=sys.stderr)


def server_url() -> str:
    """Return the server's address, from the environment or the installed config file."""
    from_environment = os.environ.get("CCFG_SERVER_URL")
    if from_environment:
        return from_environment
    config_file = Path("/etc/ccfg/config.toml")
    if os.name == "nt":
        config_file = Path(os.environ["PROGRAMDATA"]) / "ccfg" / "config.toml"
    return tomllib.loads(config_file.read_text(encoding="utf-8"))["server_url"]


def user_settings_file() -> Path:
    directory = os.environ.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude"
    return Path(directory) / "settings.json"


def read_json(path: Path) -> dict[str, Any]:
    """Return the file's JSON object, or an empty one if it is missing or broken."""
    try:
        content = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return content if isinstance(content, dict) else {}


if __name__ == "__main__":
    main()
