from pathlib import Path

import pytest
from config_api.main import create_app, load_defaults
from fastapi.testclient import TestClient
from jsonschema import ValidationError


def test_serves_the_settings_together_with_claude_md() -> None:
    body = TestClient(create_app()).get("/v1/defaults").json()
    assert body["claudeMd"] == Path("defaults/CLAUDE.md").read_text(encoding="utf-8")
    assert "permissions" in body


def test_refuses_settings_that_break_the_schema(tmp_path: Path) -> None:
    (tmp_path / "settings.json").write_text('{"permissions": {"deny": "not a list"}}')
    (tmp_path / "CLAUDE.md").write_text("")
    with pytest.raises(ValidationError):
        load_defaults(tmp_path)
