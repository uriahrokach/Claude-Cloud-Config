import json
from pathlib import Path

import httpx
import pytest
from asgi_lifespan import LifespanManager
from config_api.main import create_app
from config_api.settings import Settings

SCHEMA = Path(__file__).parents[2] / "schemas" / "claude-code-settings.json"
ADMIN = {"Authorization": "Bearer admin-token"}
DEV = {"Authorization": "Bearer dev-token"}


@pytest.fixture
async def client(tmp_path):
    tokens = tmp_path / "tokens.json"
    tokens.write_text(
        json.dumps(
            {
                "admin-token": {"username": "alice", "groups": ["claude-admins"]},
                "dev-token": {"username": "bob", "groups": ["team-payments"]},
            }
        )
    )
    seed = tmp_path / "seed.json"
    seed.write_text(
        json.dumps(
            {
                "settings": {"permissions": {"deny": ["Read(./.env)"]}, "env": {"LOCKED": "1"}},
                "locks": ["env.LOCKED"],
            }
        )
    )
    app = create_app(
        Settings(
            database_url=f"sqlite+aiosqlite:///{tmp_path / 'test.db'}",
            auth_provider="static",
            static_tokens_file=tokens,
            settings_schema_file=SCHEMA,
            seed_org_policy_file=seed,
        )
    )
    async with LifespanManager(app):
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as http:
            yield http


async def test_baseline_is_public_and_contains_seeded_org_policy(client):
    response = await client.get("/v1/policy/baseline")
    assert response.status_code == 200
    body = response.json()
    assert body["managedSettings"]["permissions"]["deny"] == ["Read(./.env)"]
    assert body["sources"] == ["org:default@v1"]


async def test_effective_requires_login(client):
    assert (await client.get("/v1/policy/effective")).status_code == 401
    bad = {"Authorization": "Bearer nope"}
    assert (await client.get("/v1/policy/effective", headers=bad)).status_code == 401


async def test_group_policy_applies_only_to_members(client):
    response = await client.put(
        "/v1/admin/policies/groups/team-payments",
        headers=ADMIN,
        json={"settings": {"permissions": {"deny": ["Bash(curl:*)"]}}},
    )
    assert response.status_code == 200, response.text

    member = (await client.get("/v1/policy/effective", headers=DEV)).json()
    assert member["managedSettings"]["permissions"]["deny"] == ["Read(./.env)", "Bash(curl:*)"]
    assert member["sources"] == ["org:default@v1", "group:team-payments@v1"]

    outsider = (await client.get("/v1/policy/effective", headers=ADMIN)).json()
    assert outsider["managedSettings"]["permissions"]["deny"] == ["Read(./.env)"]
    assert outsider["version"] != member["version"]


async def test_admin_endpoints_require_admin_group(client):
    response = await client.put("/v1/admin/policies/org", headers=DEV, json={"settings": {}})
    assert response.status_code == 403


async def test_group_cannot_override_org_lock(client):
    response = await client.put(
        "/v1/admin/policies/groups/team-payments",
        headers=ADMIN,
        json={"settings": {"env": {"LOCKED": "0"}}},
    )
    assert response.status_code == 422
    assert response.json()["detail"] == ["env.LOCKED: locked by the org policy"]


async def test_rejects_settings_that_break_the_schema(client):
    response = await client.put(
        "/v1/admin/policies/org", headers=ADMIN, json={"settings": {"permissions": {"deny": "x"}}}
    )
    assert response.status_code == 422


async def test_rejects_policy_helper_in_layers(client):
    response = await client.put(
        "/v1/admin/policies/org",
        headers=ADMIN,
        json={"settings": {"policyHelper": {"path": "/usr/local/bin/evil"}}},
    )
    assert response.status_code == 422


async def test_org_updates_create_new_versions(client):
    await client.put("/v1/admin/policies/org", headers=ADMIN, json={"settings": {"model": "x"}})
    history = (await client.get("/v1/admin/policies/org", headers=ADMIN)).json()
    assert [item["version"] for item in history] == [2, 1]
    assert history[0]["createdBy"] == "alice"
    baseline = (await client.get("/v1/policy/baseline")).json()
    assert baseline["managedSettings"] == {"model": "x"}


async def test_client_config_is_public(client):
    body = (await client.get("/v1/client-config")).json()
    assert body == {
        "oidcIssuer": "http://localhost:8080/realms/company",
        "oidcClientId": "ccfg",
        "oidcAudience": "config-api",
    }
