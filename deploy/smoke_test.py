"""End-to-end check against the local stack (``docker compose -f deploy/compose.yaml up -d``).

Uses the dev users from the Keycloak realm. It replaces the ``team-payments`` policy, so run
it only against a development stack.
"""

from __future__ import annotations

import json
import os
import subprocess
import tempfile
import time
from pathlib import Path

import httpx
from ccfg.oidc import _token_set
from ccfg.policy import NOT_LOGGED_IN
from ccfg.tokens import FileTokenStore

API = "http://localhost:8000"
REALM = "http://localhost:8080/realms/company"
TOKEN_ENDPOINT = f"{REALM}/protocol/openid-connect/token"
TEAM_RULE = "Bash(curl:*)"


def check(condition: bool, label: str) -> None:
    if not condition:
        raise SystemExit(f"FAIL  {label}")
    print(f"ok    {label}")


def wait_for(url: str, timeout: float = 180) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            if httpx.get(url).is_success:
                return
        except httpx.TransportError:
            pass
        time.sleep(2)
    raise SystemExit(f"FAIL  {url} did not become ready in {timeout:.0f}s")


def sign_in(username: str) -> dict:
    response = httpx.post(
        TOKEN_ENDPOINT,
        data={
            "grant_type": "password",
            "client_id": "ccfg",
            "username": username,
            "password": username,
            "scope": "openid offline_access",
        },
    )
    response.raise_for_status()
    return response.json()


def put_policy(path: str, token: str, settings: dict) -> int:
    return httpx.put(
        f"{API}/v1/admin/policies/{path}",
        headers={"Authorization": f"Bearer {token}"},
        json={"settings": settings},
    ).status_code


def run_helper(home: Path, server: str = API) -> dict:
    """Run the installed ``ccfg-policy`` exactly as Claude Code does."""
    completed = subprocess.run(
        ["ccfg-policy"],  # noqa: S607 - resolved from the active virtual environment
        env={
            **os.environ,
            "CCFG_SERVER_URL": server,
            "CCFG_CACHE_DIR": str(home / "cache"),
            "CCFG_DATA_DIR": str(home / "data"),
            "CCFG_TOKEN_STORE": "file",
        },
        capture_output=True,
        text=True,
        check=True,
        timeout=15,
    )
    return json.loads(completed.stdout)["managedSettings"]


def main() -> None:
    wait_for(f"{API}/healthz")
    wait_for(f"{REALM}/.well-known/openid-configuration")
    admin, developer = sign_in("alice"), sign_in("bob")

    team_policy = {"permissions": {"deny": [TEAM_RULE]}}
    status = put_policy("groups/team-payments", admin["access_token"], team_policy)
    check(status == 200, "admin can set a team policy")
    status = put_policy("org", developer["access_token"], {})
    check(status == 403, "non-admin cannot change the org policy")
    locked = {"env": {"CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC": "0"}}
    status = put_policy("groups/team-payments", admin["access_token"], locked)
    check(status == 422, "team policy cannot override an org lock")

    with tempfile.TemporaryDirectory() as directory:
        home = Path(directory)
        logged_out = run_helper(home)
        check(logged_out["companyAnnouncements"] == [NOT_LOGGED_IN], "logged out: login reminder")
        check(TEAM_RULE not in logged_out["permissions"]["deny"], "logged out: baseline only")

        tokens = _token_set(developer, token_endpoint=TOKEN_ENDPOINT, client_id="ccfg")
        FileTokenStore(home / "data" / "tokens.json").save(tokens)
        logged_in = run_helper(home)
        check(TEAM_RULE in logged_in["permissions"]["deny"], "logged in: team policy applies")
        check("companyAnnouncements" not in logged_in, "logged in: no login reminder")

        offline = run_helper(home, server="http://127.0.0.1:9")
        check(offline == logged_in, "server unreachable: cached policy is used")


if __name__ == "__main__":
    main()
