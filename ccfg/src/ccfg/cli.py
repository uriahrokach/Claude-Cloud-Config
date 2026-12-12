"""``ccfg`` command line: login, logout, status and a readable view of the current policy."""

from __future__ import annotations

import argparse
import json
import sys

import httpx

from ccfg.config import ClientConfig, ConfigError, cache_dir, system_config_file
from ccfg.oidc import LoginError, ServerAuthConfig, poll_device_flow, start_device_flow
from ccfg.policy import PolicyCache, hook_command, resolve_default
from ccfg.tokens import default_token_store


def login(config: ClientConfig) -> int:
    with httpx.Client(timeout=10.0) as client:
        auth = ServerAuthConfig.fetch(client, config.server_url)
        code, token_endpoint = start_device_flow(client, auth)
        print("To log in, open this page in a browser:\n")
        print(f"    {code.verification_uri_complete or code.verification_uri}\n")
        print(f"and confirm the code: {code.user_code}\n")
        print("Waiting for you to finish logging in...", flush=True)
        tokens = poll_device_flow(
            client, code=code, token_endpoint=token_endpoint, client_id=auth.client_id
        )
    default_token_store(config.data_dir).save(tokens)
    PolicyCache(config.cache_dir).clear("effective")

    resolution = resolve_default()
    print(f"Logged in as {tokens.username}.")
    print(
        f"Your configuration (source: {resolution.source}) applies to new Claude Code sessions;"
        " running sessions pick it up at their next policy refresh."
    )
    return 0


def logout(config: ClientConfig) -> int:
    default_token_store(config.data_dir).clear()
    PolicyCache(config.cache_dir).clear("effective")
    print("Logged out. New Claude Code sessions get the company baseline only.")
    return 0


def status(config: ClientConfig) -> int:
    tokens = default_token_store(config.data_dir).load()
    last_run = PolicyCache(config.cache_dir).read("last-run") or {}
    print(f"Server:       {config.server_url}")
    print(f"Logged in as: {tokens.username if tokens else '(not logged in)'}")
    print(
        f"Last policy:  source={last_run.get('source', '-')} version={last_run.get('version', '-')}"
    )
    return 0


def show_policy(_: ClientConfig) -> int:
    resolution = resolve_default()
    settings = resolution.managed_settings(hook_command())
    print(json.dumps({"managedSettings": settings}, indent=2))
    print(f"\nsource: {resolution.source}  version: {resolution.version}", file=sys.stderr)
    return 0


def session_start_hook() -> int:
    """SessionStart hook: warn inside the session when the last policy run asked to log in.

    Reads only the local record of the last ``ccfg-policy`` run, so it is instant and works
    offline. It prints nothing when there is nothing to say.
    """
    last_run = PolicyCache(cache_dir()).read("last-run") or {}
    message = last_run.get("announcement")
    if message:
        print(json.dumps({"systemMessage": message}))
    return 0


COMMANDS = {
    "login": (login, "Log in with your company account"),
    "logout": (logout, "Forget your login on this machine"),
    "status": (status, "Show login state and the last applied policy"),
    "policy": (show_policy, "Print the policy Claude Code receives on this machine"),
}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="ccfg", description="Company Claude Code configuration")
    commands = parser.add_subparsers(dest="command", required=True)
    for name, (_, help_text) in COMMANDS.items():
        commands.add_parser(name, help=help_text)
    hook = commands.add_parser("hook", help="Claude Code hook handlers (used by the policy)")
    hook.add_argument("event", choices=["session-start"])
    args = parser.parse_args(argv)

    if args.command == "hook":
        # Hooks must never fail or need the server; they only read local state.
        return session_start_hook()

    try:
        config = ClientConfig.load()
        handler, _ = COMMANDS[args.command]
        return handler(config)
    except ConfigError as exc:
        print(f"ccfg: {exc}\n(config file: {system_config_file()})", file=sys.stderr)
    except LoginError as exc:
        print(f"ccfg: {exc}", file=sys.stderr)
    except httpx.HTTPError as exc:
        print(f"ccfg: cannot reach the config service: {exc}", file=sys.stderr)
    except KeyboardInterrupt:
        print("\nccfg: cancelled", file=sys.stderr)
    return 1


if __name__ == "__main__":
    sys.exit(main())
