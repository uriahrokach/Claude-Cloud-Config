# Claude Cloud Config

[![CI](https://github.com/uriahrokach/Claude-Cloud-Config/actions/workflows/ci.yml/badge.svg)](https://github.com/uriahrokach/Claude-Cloud-Config/actions/workflows/ci.yml)

Gives every Claude Code installation in the company the same default configuration. Users don't
log in or run anything, and **their own configuration always wins over the defaults**.

## How it works

```
defaults/settings.json ┐
defaults/CLAUDE.md     ┴─▶ server ──▶ ccfg-policy ──▶ Claude Code
                                          ▲
                        ~/.claude/settings.json (what the user set is left out)
```

1. The server (`backend/`) publishes the two files in `defaults/` at `GET /v1/defaults`.
2. Claude Code runs the helper (`ccfg/`) when it starts and every 5 minutes after that.
3. The helper downloads the defaults, removes everything the user has set, and passes on the rest.

If the server can't be reached, the helper uses its last download. Claude Code always starts.

## How the user wins

| Kind of configuration | What happens |
|---|---|
| A setting in `~/.claude/settings.json` | Replaces the default for that key. `env`, `permissions` and other objects are compared key by key. |
| Deny rules (`permissions.deny`) | The user's rules are added to the default ones. `[]` turns the default ones off. |
| Any other list | The user's list replaces the default list. |
| The user's `CLAUDE.md` | Loads after the company one, which tells Claude to follow the user's when they conflict. |

Two places the helper can't respect, because it only reads the user's settings file:

- **Project settings.** Claude Code doesn't tell the helper which project it is in, so a default
  beats the same key in a project's `.claude/settings.json` or `settings.local.json`. Lists are
  combined.
- **Variables exported in a shell.** A default in `env` beats them. Users should set the variable
  under `env` in `~/.claude/settings.json` instead.

Avoid defaults that projects need to change.

## Change the defaults

Edit the files in `defaults/`, get the change reviewed, and redeploy the server. It refuses to
start if `settings.json` doesn't match the Claude Code settings schema in `schemas/`.

Prefer `CLAUDE.md` for guidance. Use `settings.json` for what has to be a setting. Leave out
settings a user can't turn back on, such as `permissions.disableBypassPermissionsMode`: those
are restrictions, not defaults.

## Develop

```bash
uv sync --all-packages
```

```bash
uv run pytest && uv run ruff check . && uv run ruff format --check . && uv run ty check
```

```bash
docker compose -f deploy/compose.yaml up -d --build
```

```bash
CCFG_SERVER_URL=http://localhost:8000 uv run ccfg-policy
```

To install it on workstations, see [deploy/client/README.md](deploy/client/README.md).

## Stashed: login and per-group policies

The earlier design had company login (OIDC), per-group policies, locks and an admin API. It is
kept on the `stash/auth-and-groups` branch, together with the full `PLAN.md`.
