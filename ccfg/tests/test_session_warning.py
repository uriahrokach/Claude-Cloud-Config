import json

from ccfg.cli import main
from ccfg.policy import NOT_LOGGED_IN, PolicyCache, PolicySource, Resolution

HOOK = "/usr/bin/ccfg hook session-start"


def test_logged_in_policy_has_no_hook_or_announcement():
    settings = Resolution({"model": "x"}, PolicySource.EFFECTIVE).managed_settings(HOOK)
    assert settings == {"model": "x"}


def test_logged_out_policy_adds_session_start_hook():
    resolution = Resolution({}, PolicySource.BASELINE, announcement=NOT_LOGGED_IN)
    hooks = resolution.managed_settings(HOOK)["hooks"]["SessionStart"]
    assert hooks == [
        {
            "matcher": "startup|resume",
            "hooks": [{"type": "command", "command": HOOK, "timeout": 10}],
        }
    ]


def test_hook_is_appended_to_org_hooks_without_mutating_them():
    org_hooks = {
        "SessionStart": [{"hooks": [{"type": "command", "command": "org-check"}]}],
        "Stop": [{"hooks": [{"type": "command", "command": "org-stop"}]}],
    }
    resolution = Resolution({"hooks": org_hooks}, PolicySource.BASELINE, announcement="x")
    hooks = resolution.managed_settings(HOOK)["hooks"]
    assert [entry["hooks"][0]["command"] for entry in hooks["SessionStart"]] == ["org-check", HOOK]
    assert hooks["Stop"] == org_hooks["Stop"]
    assert len(org_hooks["SessionStart"]) == 1


def test_hook_prints_warning_after_logged_out_policy_run(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("CCFG_CACHE_DIR", str(tmp_path))
    PolicyCache(tmp_path).write("last-run", {"source": "baseline", "announcement": NOT_LOGGED_IN})
    assert main(["hook", "session-start"]) == 0
    assert json.loads(capsys.readouterr().out) == {"systemMessage": NOT_LOGGED_IN}


def test_hook_is_silent_when_logged_in_or_never_run(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("CCFG_CACHE_DIR", str(tmp_path))
    assert main(["hook", "session-start"]) == 0
    PolicyCache(tmp_path).write("last-run", {"source": "effective", "announcement": None})
    assert main(["hook", "session-start"]) == 0
    assert capsys.readouterr().out == ""
