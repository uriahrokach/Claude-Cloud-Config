import json
import os
import subprocess
import sys
import threading
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from typing import Any

import pytest
from ccfg.policy import without_user_choices

DEFAULTS = {"model": "company", "env": {"A": "1", "B": "1"}, "claudeMd": "Company defaults"}
NOTHING_LISTENS_HERE = "http://127.0.0.1:9"


@pytest.mark.parametrize(
    ("user", "expected"),
    [
        ({}, {"model": "x", "permissions": {"deny": ["a"], "allow": ["b"]}}),
        ({"model": "mine"}, {"permissions": {"deny": ["a"], "allow": ["b"]}}),
        ({"permissions": {"deny": []}}, {"model": "x", "permissions": {"allow": ["b"]}}),
        ({"theme": "dark"}, {"model": "x", "permissions": {"deny": ["a"], "allow": ["b"]}}),
    ],
)
def test_whatever_the_user_set_is_left_out(user: dict[str, Any], expected: dict[str, Any]) -> None:
    defaults = {"model": "x", "permissions": {"deny": ["a"], "allow": ["b"]}}
    assert without_user_choices(defaults, user) == expected


def test_the_users_deny_rules_are_added_to_the_defaults() -> None:
    defaults = {"permissions": {"deny": ["a"]}}
    assert without_user_choices(defaults, {"permissions": {"deny": ["b"]}}) == defaults


@pytest.fixture
def server() -> Iterator[str]:
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            assert self.path == "/v1/defaults"
            self.send_response(200)
            self.end_headers()
            self.wfile.write(json.dumps(DEFAULTS).encode())

    with HTTPServer(("127.0.0.1", 0), Handler) as http_server:
        threading.Thread(target=http_server.serve_forever, daemon=True).start()
        yield f"http://127.0.0.1:{http_server.server_port}"
        http_server.shutdown()


def run_helper(home: Path, server_url: str) -> dict[str, Any]:
    """Run the helper the way Claude Code does, for a user with this home directory."""
    environment = {
        **os.environ,
        "HOME": str(home),
        "USERPROFILE": str(home),
        "CLAUDE_CONFIG_DIR": str(home / ".claude"),
        "CCFG_SERVER_URL": server_url,
    }
    completed = subprocess.run(
        [sys.executable, "-m", "ccfg.policy"],
        env=environment,
        capture_output=True,
        text=True,
        check=True,
        timeout=15,
    )
    return json.loads(completed.stdout)["managedSettings"]


def test_user_settings_win_over_the_defaults(tmp_path: Path, server: str) -> None:
    settings_file = tmp_path / ".claude" / "settings.json"
    settings_file.parent.mkdir()
    settings_file.write_text('{"model": "mine", "env": {"A": "2"}}')
    assert run_helper(tmp_path, server) == {"env": {"B": "1"}, "claudeMd": "Company defaults"}


def test_an_outage_uses_the_last_download(tmp_path: Path, server: str) -> None:
    run_helper(tmp_path, server)
    assert run_helper(tmp_path, NOTHING_LISTENS_HERE) == DEFAULTS


def test_an_outage_on_a_new_machine_still_lets_claude_code_start(tmp_path: Path) -> None:
    assert run_helper(tmp_path, NOTHING_LISTENS_HERE) == {}
