# Claude Cloud Config

[![CI](https://github.com/uriahrokach/Claude-Cloud-Config/actions/workflows/ci.yml/badge.svg)](https://github.com/uriahrokach/Claude-Cloud-Config/actions/workflows/ci.yml)

Central configuration for Claude Code across the company. Full design: [PLAN.md](PLAN.md).
See it run: [85-second demo](docs/mvp1-demo.mp4).

**MVP 1** delivers company policy to every Claude Code installation through Claude Code's
built-in `policyHelper`:

- **config-api** (`backend/`): FastAPI service that stores versioned org and group policy
  layers and computes each user's effective managed settings.
- **ccfg** (`ccfg/`): client helper. `ccfg login` signs in with the company IdP (OIDC device
  flow); `ccfg-policy` is the `policyHelper` that Claude Code runs.
- **deploy/**: local stack (Postgres, Keycloak, config-api) and the client bootstrap files.

API keys for the LLM proxy are out of scope here; a separate service will handle them.

## How a machine gets its policy

```
Claude Code ──runs──▶ ccfg-policy ──▶ GET /v1/policy/effective   (logged in)
                                  └─▶ GET /v1/policy/baseline    (logged out, + "run ccfg login" message)
                     fallbacks: cached effective → cached baseline → built-in baseline
                     always exits 0, so Claude Code always starts
```

## Develop

```bash
uv sync --all-packages
```

```bash
uv run pytest && uv run ruff check . && uv run ruff format --check . && uv run ty check
```

## Run locally

```bash
docker compose -f deploy/compose.yaml up -d --build
```

Keycloak runs on http://localhost:8080 (dev users `alice`/`alice`, an admin, and `bob`/`bob`, in
`team-payments`). The API runs on http://localhost:8000; interactive docs at `/docs`.

```bash
export CCFG_SERVER_URL=http://localhost:8000 && uv run ccfg login
```

```bash
uv run ccfg policy
```

With the stack running, this checks it end to end (CI runs the same script):

```bash
uv run python deploy/smoke_test.py
```

## Manage policy (admins)

Policies are JSON documents validated against the official Claude Code settings schema
(`schemas/claude-code-settings.json`). Every `PUT` creates a new version.

| Endpoint | Purpose |
|---|---|
| `GET /v1/policy/baseline` | Org policy, public |
| `GET /v1/policy/effective` | Org + caller's groups (bearer token) |
| `PUT /v1/admin/policies/org` | New org version: `{"settings": {...}, "locks": ["env.X"]}` |
| `PUT /v1/admin/policies/groups/{group}` | New group version: `{"settings": {...}, "priority": 0}` |
| `GET /v1/admin/policies` | Latest version of every layer |

Merge rules: objects merge key by key, lists are combined without duplicates, later scalars
win, and a path locked by the org cannot be changed by a group (the API rejects it with 422).

## Install on workstations

See [deploy/client/README.md](deploy/client/README.md).
