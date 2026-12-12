import json
import os
import subprocess
import sys
import time

import httpx
import pytest
import respx
from ccfg.policy import (
    NOT_LOGGED_IN,
    SESSION_EXPIRED,
    PolicyCache,
    PolicySource,
    builtin_baseline,
    resolve,
)
from ccfg.tokens import TokenSet

SERVER = "http://config.test"
TOKEN_ENDPOINT = "http://idp.test/token"


class MemoryStore:
    def __init__(self, tokens=None):
        self.tokens = tokens

    def load(self):
        return self.tokens

    def save(self, tokens):
        self.tokens = tokens

    def clear(self):
        self.tokens = None


def tokens(expires_in=300):
    return TokenSet(
        access_token="access",
        refresh_token="refresh",
        expires_at=time.time() + expires_in,
        token_endpoint=TOKEN_ENDPOINT,
        client_id="ccfg",
        username="bob",
    )


def envelope(settings, version="v1"):
    return {"managedSettings": settings, "version": version, "sources": []}


@pytest.fixture
def cache(tmp_path):
    return PolicyCache(tmp_path)


def run(store, cache):
    with httpx.Client() as client:
        return resolve(server_url=SERVER, store=store, client=client, cache=cache)


@respx.mock
def test_logged_out_gets_baseline_and_login_announcement(cache):
    respx.get(f"{SERVER}/v1/policy/baseline").respond(json=envelope({"model": "base"}))
    result = run(MemoryStore(), cache)
    assert result.source is PolicySource.BASELINE
    assert result.managed_settings() == {
        "model": "base",
        "companyAnnouncements": [NOT_LOGGED_IN],
    }


@respx.mock
def test_logged_in_gets_effective_policy_without_announcement(cache):
    route = respx.get(f"{SERVER}/v1/policy/effective").respond(json=envelope({"model": "team"}))
    result = run(MemoryStore(tokens()), cache)
    assert result.source is PolicySource.EFFECTIVE
    assert result.managed_settings() == {"model": "team"}
    assert route.calls.last.request.headers["Authorization"] == "Bearer access"


@respx.mock
def test_expired_access_token_is_refreshed_and_saved(cache):
    respx.post(TOKEN_ENDPOINT).respond(json={"access_token": "new", "expires_in": 300})
    respx.get(f"{SERVER}/v1/policy/effective").respond(json=envelope({"model": "team"}))
    store = MemoryStore(tokens(expires_in=-1))
    assert run(store, cache).source is PolicySource.EFFECTIVE
    assert store.tokens is not None
    assert store.tokens.access_token == "new"
    assert store.tokens.refresh_token == "refresh"


@respx.mock
def test_rejected_refresh_falls_back_to_baseline_with_expiry_message(cache):
    respx.post(TOKEN_ENDPOINT).respond(400, json={"error": "invalid_grant"})
    respx.get(f"{SERVER}/v1/policy/baseline").respond(json=envelope({"model": "base"}))
    result = run(MemoryStore(tokens(expires_in=-1)), cache)
    assert result.source is PolicySource.BASELINE
    assert result.announcement == SESSION_EXPIRED


@respx.mock
def test_server_outage_uses_cached_effective_policy(cache):
    cache.write("effective", envelope({"model": "team"}, "v7"))
    respx.get(f"{SERVER}/v1/policy/effective").mock(side_effect=httpx.ConnectError("down"))
    result = run(MemoryStore(tokens()), cache)
    assert (result.source, result.version, result.announcement) == (
        PolicySource.CACHED_EFFECTIVE,
        "v7",
        None,
    )


@respx.mock
def test_outage_without_any_cache_uses_builtin_baseline(cache):
    respx.get(f"{SERVER}/v1/policy/baseline").mock(side_effect=httpx.ConnectError("down"))
    result = run(MemoryStore(), cache)
    assert result.source is PolicySource.BUILTIN
    assert result.settings == builtin_baseline()
    assert result.announcement == NOT_LOGGED_IN


@respx.mock
def test_outage_when_logged_out_uses_cached_baseline(cache):
    cache.write("baseline", envelope({"model": "base"}, "v3"))
    respx.get(f"{SERVER}/v1/policy/baseline").respond(500)
    result = run(MemoryStore(), cache)
    assert (result.source, result.version) == (PolicySource.CACHED_BASELINE, "v3")


def test_helper_process_always_exits_zero_with_valid_json(tmp_path):
    env = {
        **os.environ,
        "CCFG_SERVER_URL": "http://127.0.0.1:9",  # nothing listens here
        "CCFG_CACHE_DIR": str(tmp_path / "cache"),
        "CCFG_DATA_DIR": str(tmp_path / "data"),
        "CCFG_TOKEN_STORE": "file",
    }
    started = time.monotonic()
    completed = subprocess.run(
        [sys.executable, "-c", "from ccfg.policy import main; main()"],
        env=env,
        capture_output=True,
        text=True,
        timeout=15,
        check=False,
    )
    assert completed.returncode == 0
    assert time.monotonic() - started < 10
    output = json.loads(completed.stdout)
    assert output["managedSettings"]["companyAnnouncements"] == [NOT_LOGGED_IN]
