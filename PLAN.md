# Claude Cloud Config: Architecture & MVP Plan

> Central configuration, policy enforcement, and self-service for Claude Code (and other MCP-capable clients) across the company, running behind our LiteLLM proxy.

---

## 1. Guiding principles

1. **Thin, static client; dynamic server.** Each workstation gets a small configuration once, through the tooling we already use for device management (MDM). That configuration points at company endpoints and rarely changes. Everything users and admins change in the web UI (models, MCP servers, skills, credentials, memory, budgets) takes effect **on the server side**, so nothing has to be pushed to machines again.
2. **Enforce where it can't be bypassed.** Settings on a developer's laptop are only advisory if the developer has admin rights. Real enforcement happens at the **LiteLLM proxy** (models, budgets, keys), the **MCP gateway** (which tools each person can reach), and the **network** (outbound traffic only through the proxy). Claude Code's managed settings are an extra layer for user experience and guardrails, not the security boundary.
3. **Buy/reuse before build.** We use LiteLLM, its MCP gateway, Keycloak, Postgres, OpenBao/Vault, mem0, the official Claude Code settings JSON Schema, and react-jsonschema-form. Our own code is mostly glue: the policy-merge engine, per-OS file rendering, and the user interface.
4. **No per-feature downloads on the client.** Skills, MCP servers and memory are served remotely over MCP (Streamable HTTP). The only thing installed on the client is a single helper binary (`ccfg`), installed once through MDM, that handles authentication and syncs settings.
5. **One identity everywhere.** Logging in through company SSO produces (a) a LiteLLM virtual key scoped to the user and their teams, and (b) the identity the MCP gateway uses to inject that user's stored credentials.

---

## 2. High-level architecture

```mermaid
flowchart LR
  subgraph Client["Workstation (Linux / Windows / WSL)"]
    CC[Claude Code CLI / Desktop Code tab / Agent SDK apps e.g. t3]
    MS[(managed-settings.json<br/>managed-mcp.json<br/>managed CLAUDE.md)]
    CCFG[ccfg helper<br/>apiKeyHelper + sync]
    CC --- MS
    CC -- apiKeyHelper --> CCFG
  end

  subgraph Platform["Company platform (k8s)"]
    KC[Keycloak<br/>OIDC broker]
    API[Config API<br/>FastAPI]
    UI[Web UI<br/>React + Vite]
    LLM[LiteLLM Proxy<br/>models, keys, teams, budgets]
    GW[MCP Gateway<br/>LiteLLM MCP / ContextForge]
    SK[Skills MCP server<br/>FastMCP]
    MEM[Memory MCP<br/>mem0 + pgvector]
    PG[(Postgres)]
    VA[(OpenBao / Vault)]
    OT[OTel collector]
  end

  IdP[(Corporate IdP<br/>Entra ID / Okta / AD)]

  CCFG -- OIDC device flow --> KC --> IdP
  CCFG -- token exchange, settings pull --> API
  CC -- /v1/messages --> LLM
  CC -- MCP over HTTP --> GW
  GW --> SK & MEM & EXT[3rd-party MCPs<br/>GitHub, Jira, Confluence…]
  GW -- per-user creds --> VA
  UI --> API
  API --> PG & VA & LLM & GW
  CC -- telemetry --> OT
  MDM[MDM: Intune / GPO / Ansible] -- renders from API --> MS
```

### Components

| Component | Choice | Why |
|---|---|---|
| Identity broker | **Keycloak** (or authentik/Dex) | Connects to any upstream IdP (Entra, Okta, LDAP, SAML), so changing auth provider is configuration, not code. Issues OIDC tokens with `groups` claims. |
| LLM gateway | **LiteLLM** (already deployed) | Virtual keys, teams, budgets, model aliases and routing to other providers. |
| MCP gateway | **LiteLLM MCP gateway** first; **IBM ContextForge** as the fallback | A single `/mcp` endpoint with per-key/team access. Wraps stdio servers as HTTP on the server side. |
| Config API | **FastAPI** (Python, uv, ruff, ty) | The policy engine, renderers, catalog, credential broker and audit log. |
| Web UI | **React + TypeScript + Vite**, react-jsonschema-form, TanStack Query, react-oidc-context, shadcn/ui | Settings forms are generated from the official JSON Schema, so we don't hand-build forms for each setting. |
| Database | **PostgreSQL 16 + pgvector** | LiteLLM already uses Postgres; JSONB fits layered settings well; pgvector supports memory. One database engine to operate. |
| Secrets | **OpenBao/Vault** (fallback: Postgres with envelope encryption through KMS) | Per-user OAuth tokens and API keys for MCP servers. |
| Memory | **mem0 (OpenMemory) MCP**, self-hosted on pgvector | An existing, MCP-native memory layer scoped by user, team and project. |
| Distribution | Existing **MDM**: Intune/GPO on Windows; Ansible/Puppet/Salt on Linux | Writes system files (admin-only paths) and installs `ccfg`. |
| Observability | Claude Code's built-in OpenTelemetry → company collector | Usage, cost and audit data, with no extra tooling. |

---

## 3. Claude Code configuration surfaces we rely on

> **Verify against the Claude Code version you pin**; these paths and keys reflect current documentation.

| Surface | Linux / WSL | Windows | Purpose |
|---|---|---|---|
| Managed settings | `/etc/claude-code/managed-settings.json` | `C:\Program Files\ClaudeCode\managed-settings.json` | Highest precedence. Users can't override it. |
| Managed MCP | `/etc/claude-code/managed-mcp.json` | `C:\Program Files\ClaudeCode\managed-mcp.json` | When present, takes exclusive control of MCP servers. |
| Managed memory | `/etc/claude-code/CLAUDE.md` | `C:\Program Files\ClaudeCode\CLAUDE.md` | Org-wide instructions loaded in every session. |
| User settings | `~/.claude/settings.json` | `%USERPROFILE%\.claude\settings.json` | The user's preference layer. `ccfg` manages only the keys it owns. |

Precedence: **managed > CLI flags > project local > project shared > user**.

Key settings we use:

- `env.ANTHROPIC_BASE_URL`: the LiteLLM URL. `ANTHROPIC_DEFAULT_{OPUS,SONNET,HAIKU}_MODEL` are set to **LiteLLM aliases** (e.g. `company-strong`, `company-fast`), so we can point clients at other models by changing LiteLLM config, never the client.
- `apiKeyHelper`: `ccfg token`, which returns a short-lived, per-user LiteLLM virtual key. `CLAUDE_CODE_API_KEY_HELPER_TTL_MS` controls how often it is refreshed.
- `permissions.deny`, `permissions.disableBypassPermissionsMode`, `allowManagedPermissionRulesOnly`, `allowManagedHooksOnly`: guardrails.
- `allowedMcpServers` / `deniedMcpServers` (or `managed-mcp.json`): restrict MCP servers to the gateway plus an allowlist.
- `strictKnownMarketplaces`, `extraKnownMarketplaces`, `enabledPlugins`: control plugin marketplaces (used only as an escape hatch, see §6.3).
- `CLAUDE_CODE_ENABLE_TELEMETRY`, `OTEL_*`, `otelHeadersHelper`: telemetry sent to our collector.
- `CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC=1`: no direct calls to Anthropic.

Anthropic's own "server-managed settings" in the claude.ai admin console need claude.ai authentication, so they **don't apply** behind LiteLLM. That gap is what this project fills.

### Client coverage

| Client | How it's covered |
|---|---|
| Claude Code CLI (Linux, Windows, WSL) | Fully: managed files, `apiKeyHelper`, gateway MCP. |
| Claude Desktop Code tab | Runs Claude Code underneath, so it reads the same managed files. |
| Agent SDK apps and third-party wrappers (t3 and similar) | Managed policy settings are always loaded. Model, MCP and memory controls apply because they live on the server. |
| Any other MCP-capable client (IDEs, Desktop chat, Cursor…) | Gets the same gateway, skills and memory by pointing at `https://mcp.company/mcp` with its key. Only the Claude Code-specific settings don't apply. |
| **WSL** | WSL is its own Linux system. MDM must also provision files *inside* each WSL distro (Intune script → `wsl -d <distro> -u root …`, or a `/etc/wsl.conf` boot command that pulls from the API). |

---

## 4. Policy model (MVP 1 & 4)

### 4.1 Layers

```
Org (baseline, owned by platform team)
 └── Group (team / department, from IdP group claims, can be nested)
      └── User (personal preferences)
```

Each layer is a stored **policy document**:

```jsonc
{
  "settings": { /* subset of Claude Code settings schema */ },
  "locks":    ["permissions.deny", "env.ANTHROPIC_BASE_URL"],  // lower layers can't change these
  "server":   {                                                // things enforced server-side
    "models": ["company-strong", "company-fast"],
    "budget": { "max_usd_month": 300 },
    "mcp_servers": ["github", "jira"],
    "skills": ["code-review-std", "terraform-guidelines"],
    "memory": { "enabled": true, "scopes": ["user", "team"] }
  }
}
```

### 4.2 Merge rules (pure function, unit-tested heavily)

| Kind of key | Rule |
|---|---|
| Key locked by a higher layer | The higher layer always wins; lower edits are rejected with a validation error in the UI. |
| `permissions.deny`, `deniedMcpServers` | **Union** (restrictions accumulate). |
| `permissions.allow`, `allowedMcpServers`, `models`, `mcp_servers`, `skills` | A lower layer can only pick from **within** what the layer above allows (intersection with the parent's allowlist). |
| Scalars (`model`, `outputStyle`, …) | The most specific layer wins. |
| Numeric limits (budget, max tokens) | The **minimum** across layers wins. |
| User belongs to several groups | Security keys: the most restrictive wins. Preferences: groups have an explicit `priority`, with ties broken by name, so the result is always the same. |

The result is an **effective policy** for each (user, device), with a record of which layer set each key. The UI shows this as "Why is this set?"

### 4.3 Where each part of the effective policy lands

| Part | Destination | Enforced? |
|---|---|---|
| Models, budgets, rate limits | LiteLLM team and key config (via its admin API) | **Hard** |
| MCP servers, skills, memory access | MCP gateway per-key/team access control | **Hard** |
| Permission rules, hooks, env, telemetry | `managed-settings.json` (org + group layers) | Soft (local admin can bypass) |
| Org instructions | Managed `CLAUDE.md` | Soft |
| User preferences | `~/.claude/settings.json`, only the keys `ccfg` owns | Advisory |

### 4.4 Getting the policy onto machines: `policyHelper` (implemented in MVP 1)

Claude Code's built-in `policyHelper` setting runs an executable that prints the managed settings. We use it instead of scheduled file pushes:

- **A bootstrap file that never changes.** The internal APT package (and the Windows package) writes only `{"policyHelper": {"path": ".../ccfg-policy", "refreshIntervalMs": 300000}}` to the managed-settings location, plus `/etc/ccfg/config.toml` with the server URL. The package depends on `ccfg`, so the helper is always installed before the file that points to it. Claude Code refuses to start if the path is missing.
- **Computed for each user.** `ccfg-policy` calls `GET /v1/policy/effective` with the logged-in user's token. Team policy follows the person, not the device.
- **Never fails.** A failing helper stops Claude Code from starting, so `ccfg-policy` always exits 0 within 7s and falls back in this order: effective → cached effective → public baseline (`GET /v1/policy/baseline`) → cached baseline → baseline built into the binary.
- **Logged-out users** get the org baseline plus a `companyAnnouncements` entry: *"You are not logged in - please run `ccfg login` to receive your custom configuration."* An expired login gets a matching message.
- **The login message is shown twice.** Claude Code can fold startup announcements under "N more notices hidden". So the logged-out policy also adds a managed `SessionStart` hook (`ccfg hook session-start`) that returns the message as `systemMessage`. That shows it as a visible line in the session. The hook only reads the local record of the last policy run, so it is instant and works offline. Logged-in policies carry neither the announcement nor the hook.
- **Refresh:** Claude Code reruns the helper every `refreshIntervalMs`. Running sessions get the new policy without a restart; announcements show at session start.
- The helper's output *replaces* the file's contents for the session, so the baseline must contain the whole org security floor.
- Anthropic's console-managed settings can't be used: they are skipped with a non-default `ANTHROPIC_BASE_URL` and need a claude.ai login.

---

## 5. Authentication (basic, but pluggable)

> **Decision (MVP 1):** *configuration identity* and *LLM API keys* are two separate services. MVP 1 ships only the config service: `ccfg login` (OIDC device flow) identifies the user for policy. Issuing LiteLLM keys (`apiKeyHelper`), and personal-key handling, are deferred to a separate key service designed later. The flow below describes that later service.

```mermaid
sequenceDiagram
  participant U as Developer
  participant C as ccfg (apiKeyHelper)
  participant K as Keycloak
  participant A as Config API
  participant L as LiteLLM
  C->>C: cached refresh token in OS keyring?
  alt no / expired
    C->>K: OIDC device authorization
    C->>U: "Open https://sso/device, code ABCD-EFGH"
    U->>K: login (corporate IdP, MFA)
    K-->>C: id/access/refresh tokens
  end
  C->>A: POST /v1/auth/exchange (Bearer access token)
  A->>L: /key/generate (user_id, team_ids, models, ttl=12h) or reuse
  A-->>C: LiteLLM virtual key
  C-->>U: (stdout) key → Claude Code
```

- **Customizable by design:**
  - Keycloak federates whatever upstream IdP we use (OIDC, SAML, LDAP, Kerberos/SPNEGO).
  - The backend depends only on an `IdentityProvider` protocol (`verify(token) -> Principal`). The default implementation is generic OIDC/JWKS. Others, such as a static-token provider for CI or a trusted-header provider for an existing auth proxy, are added by configuration (`AUTH_PROVIDER=oidc|header|static`).
  - Group membership comes from token claims, with SCIM sync as an option.
- **Web UI:** the standard OIDC authorization-code + PKCE flow, using `react-oidc-context`.
- **Client:** `ccfg` stores the refresh token with the `keyring` library (Windows Credential Manager, or libsecret/KWallet on Linux, with an encrypted-file fallback for headless WSL and servers).
- **Logging in is what triggers credential injection (MVP 3).** The virtual key's metadata carries `user_id` and team IDs. The MCP gateway resolves that identity on every call and injects the user's stored downstream credentials. The client never sees them.
- **Non-interactive use (CI, bots):** service accounts get team-scoped LiteLLM keys issued through the UI, with audit logging.

---

## 6. Web UI for self-service (MVP 2 & 3)

### 6.1 Personas & pages

| Page | Who | What |
|---|---|---|
| **Get started** | Everyone | A one-liner per OS to install `ccfg` if MDM hasn't (`winget install company.ccfg`, `apt install ccfg`), then `ccfg login`. A status check shows whether the device is configured. |
| **My Claude** | Developer | A guided wizard, not raw JSON: pick a *profile* ("Cautious / Balanced / Power user", which map to permission presets), a default model (from the allowed aliases), output style, status line, and notifications. An "Advanced" tab shows the full schema-driven form, with locked fields greyed out and a tooltip naming the layer that locked them. |
| **Tools (MCP)** | Developer | A catalog of approved MCP servers, each with a **Connect** button that runs that service's OAuth flow (GitHub, Atlassian, GitLab…) or asks for a PAT. The token is stored in Vault and enabled for the user at the gateway. Users can also **register a personal remote MCP server** (URL + auth), subject to group policy. |
| **Skills** | Developer | Browse, enable or disable org and team skills. Upload a personal skill (`SKILL.md` + files, or a git URL). Shows a preview of what Claude will see. |
| **Memory** | Developer | View, search and delete stored memories (a GDPR-style "forget me"). Toggle memory scopes. |
| **Team admin** | Group owners | Edit the group's policy layer: settings, allowed models and budget within the org ceiling, team MCP servers, team skills, team `CLAUDE.md` snippet. Every change is a diff with an optional approval step (four-eyes) for sensitive keys. |
| **Org admin** | Platform team | Org baseline, locks, catalogs, LiteLLM model aliases, audit log, device compliance (rendered policy version per device). |

### 6.2 Implementation notes

- **Forms from schemas:** we load the official Claude Code settings JSON Schema (SchemaStore `claude-code-settings.json`), vendored and pinned per Claude Code version. The same schema validates on the backend (`jsonschema`) and generates forms on the frontend (`@rjsf/core`). When Claude Code adds a setting, we bump the schema and need no UI code.
- **Presets** are just stored policy fragments, so they need no special code.
- **Every write goes through the policy engine.** The API returns the new effective policy along with any violations, so the UI can show "this is what will apply".
- **Audit:** an append-only `audit_event` table records who changed what, the before/after diff, and the reason.

### 6.3 Skills: served from the server, not downloaded

Claude Code's native skills live in local folders. To keep with "no client downloads", the plan is:

1. **Skills MCP server** (FastMCP, behind the gateway). For the calling user's effective skill set, it exposes:
   - **MCP prompts:** one per skill, which appear as slash commands (`/mcp__skills__terraform-guidelines`).
   - **Tool `load_skill(name)`:** its description lists the available skills and their "when to use" frontmatter, so Claude can pull a skill in on its own (similar to native progressive disclosure).
   - **Resources:** the skill's supporting files (templates, reference docs, scripts as text).
2. **Source of truth:** org and team skills live in git repositories (reviewed through PRs, with CODEOWNERS per team). A webhook syncs them into Postgres as `skill_version` rows. Personal skills are uploaded through the UI. Every skill is versioned and can be rolled back.
3. **Skills whose scripts must run** are better exposed as **MCP tools that run in a sandbox on the server**. If a script really has to run locally, the skill returns it as content and Claude writes and runs it under the normal permission prompts.
4. **Escape hatch:** for things that truly need local plugin features (hooks, local agents), use an internal **plugin marketplace** git repo pinned through `extraKnownMarketplaces` + `strictKnownMarketplaces` + `enabledPlugins` in managed settings. Claude Code fetches and updates these itself, so we write no download code, but this is a deliberate exception.

### 6.4 MCP servers and credential injection

- **One entry on the client:** `managed-mcp.json` contains only `company` → `https://mcp.company/mcp`, with header `Authorization: Bearer ${ANTHROPIC_AUTH_TOKEN}` (or a `headersHelper` that calls `ccfg token`). This never changes.
- **Per-user tools:** the gateway exposes only the servers in the user's effective policy, namespaced as `github__*`, `jira__*` and so on. Enabling a server in the UI updates the gateway's access lists through its API, and the change appears in the user's next session.
- **stdio-only MCP servers** (npm/pip packages) run **on the server**, wrapped as Streamable HTTP (LiteLLM, ContextForge, or `mcp-proxy`/`supergateway` sidecars). Shared servers use one deployment. Servers that need per-user state are launched per user on demand, with Vault-injected env.
- **Credential injection:** on each tool call, gateway → our credential broker (`GET /internal/credentials/{user}/{server}`, mTLS) → Vault → header or env injected → downstream call. OAuth refresh happens in the broker.
- **Spike in phase 1:** confirm that the LiteLLM MCP gateway's per-user header and auth hooks cover this. If they don't, switch the gateway to ContextForge, which has per-user auth, virtual servers and a plugin system. The client config stays the same either way.

---

## 7. Custom memory (MVP 5)

- **Engine:** self-hosted **mem0 / OpenMemory MCP** on Postgres + pgvector (the same cluster), with embeddings served through **LiteLLM**, so the memory feature also follows model policy.
- **Scopes:** `user`, `team` (group), `project` (git remote URL hash). The gateway injects `user_id` and teams from the key, so a user can't read another user's memories by changing a parameter.
- **How Claude uses it:**
  1. The memory server is exposed through the gateway (`memory__search`, `memory__add`, `memory__delete`).
  2. The managed `CLAUDE.md` tells Claude when to search and save memory. This works on every client without hooks.
  3. Optional, for Claude Code: managed **hooks**. On `SessionStart`, `ccfg memory recall --project <cwd>` prints relevant memories as additional context. On `PreCompact`/`Stop`, `ccfg memory capture` sends the summary to mem0 for extraction. These run on the client but only call the server; there is no local state.
- **Governance:** the UI can browse, edit and delete memories. There is a retention policy per scope and a secret scanner (e.g. `detect-secrets`) applied before storing. Team memory requires opt-in at the group policy level.
- **Swappable:** memory sits behind the MCP interface, so it can be replaced with Zep/Graphiti, Letta or Basic Memory later without any client changes.

---

## 8. Backend design

### 8.1 Layout (uv workspace)

```
claude-cloud-config/
├── backend/                     # FastAPI service
│   ├── pyproject.toml           # uv, ruff, ty, pytest config
│   └── src/ccc/
│       ├── main.py              # app factory, router wiring only
│       ├── settings.py          # pydantic-settings (12-factor config)
│       ├── domain/              # pure logic, no I/O
│       │   ├── policy.py        # PolicyLayer, EffectivePolicy, merge()
│       │   ├── locks.py
│       │   └── render/          # linux.py, windows.py → file contents
│       ├── ports/               # Protocols: IdentityProvider, SecretStore,
│       │                        # LlmGateway, McpGateway, SkillRepo
│       ├── adapters/            # oidc.py, vault.py, litellm.py, mcp_gateway.py, git_skills.py
│       ├── api/                 # routers: me, groups, org, render, auth, catalog, internal
│       ├── db/                  # SQLAlchemy 2 models + Alembic migrations
│       └── services/            # orchestration: apply_policy(), connect_mcp()
├── skills-mcp/                  # FastMCP server serving skills
├── ccfg/                        # client helper (Python → PyInstaller single binary per OS)
├── frontend/                    # React + TS + Vite
├── deploy/
│   ├── compose.yaml             # local dev: postgres, keycloak, litellm, openbao, mem0
│   └── helm/
└── schemas/claude-code-settings.<version>.json
```

### 8.2 Principles applied

- **Hexagonal / ports & adapters.** `domain/` is pure and fully unit-tested (with hypothesis property tests for merge invariants, e.g. "a lower layer can never widen an allowlist"). Vault, LiteLLM and the gateway are swappable adapters behind `typing.Protocol`.
- **Zen of Python:** explicit over implicit (locks are listed, never inferred); flat over nested (one merge function and a rules table, rather than class hierarchies); errors never pass silently (policy violations are typed exceptions turned into 422 responses with field paths).
- **Typing:** Pydantic v2 models at the boundaries, `ty` in CI with strict settings, `ruff` (format + lint, rule sets `E,F,I,B,UP,S,SIM,RUF`).
- **Idempotent reconcilers:** pushing policy to LiteLLM and the gateway is a background reconciler that converges desired state to actual state (it can be re-run safely and is triggered after commit; for MVP a Postgres-backed queue such as `procrastinate` is enough).
- **Async throughout:** `asyncpg`, `httpx`, structured logging (`structlog`), OpenTelemetry instrumentation.

### 8.3 Core tables

`org`, `group(id, name, idp_group, priority, parent_id)`, `membership`, `policy_layer(scope_type, scope_id, version, settings jsonb, locks text[], server jsonb, created_by)`, `preset`, `skill`, `skill_version`, `mcp_server(catalog entry, transport, auth_type)`, `user_connection(user, mcp_server, vault_path, status)`, `device(id, os, primary_user, last_render_etag, last_seen)`, `audit_event`.

### 8.4 Key API endpoints

```
POST /v1/auth/exchange                 OIDC token → LiteLLM virtual key
GET  /v1/me/effective                  effective policy + provenance
PUT  /v1/me/policy                     user layer
GET|PUT /v1/groups/{id}/policy         group layer (group owners)
GET|PUT /v1/org/policy                 org layer (platform admins)
GET  /v1/render/{artifact}?os=…        managed-settings | managed-mcp | claude-md | user-settings
GET  /v1/catalog/mcp, /v1/catalog/skills
POST /v1/me/connections/{server}       start OAuth / store PAT
GET  /internal/credentials/{user}/{server}   (gateway only, mTLS)
```

### 8.5 `ccfg` client helper (the only thing installed on the client)

| Command | Purpose |
|---|---|
| `ccfg login` / `logout` | OIDC device flow; tokens stored in the OS keyring |
| `ccfg token` | `apiKeyHelper`: prints the virtual key, refreshing silently |
| `ccfg sync` | Pulls the *user* layer and merges only the keys it owns into `~/.claude/settings.json`. Records hashes so local edits are never overwritten without asking. |
| `ccfg doctor` | Checks managed files, policy version, connectivity to LiteLLM and the gateway, and the WSL setup |
| `ccfg memory recall/capture` | Optional memory hooks |

It is built with PyInstaller (or Nuitka) in CI for `linux-x64`, `linux-arm64` and `windows-x64`, signed, and published to the internal winget/apt/rpm repositories. It uses `platformdirs` for paths and `keyring` for secrets, so no OS-specific branches are needed in the logic.

---

## 9. MVP roadmap

| Phase | Scope | Deliverable / exit criteria |
|---|---|---|
| **0. Foundations** (1–2 wk) | Repo, CI (ruff, ty, pytest, vitest, eslint), compose stack, Keycloak realm, pinned Claude Code version and schema | `docker compose up` brings up the whole platform locally |
| **MVP 1: Global enforcement** ✅ built | Config API (org + group layers, locks, schema validation, versioned history), Keycloak OIDC, `ccfg login/logout/status/policy`, `ccfg-policy` as `policyHelper`, bootstrap files for APT/Windows | Every machine receives the org baseline, logged in or not; logged-in users receive their team policy; outages never block Claude Code. *Deferred:* LiteLLM key service, egress rule |
| **MVP 2: Self-service UI** (3 wk) | Web UI with OIDC, "My Claude" wizard + schema form, presets, effective-policy view, `ccfg sync`, audit log | A developer with no Claude Code knowledge gets set up in under 5 minutes |
| **MVP 3: Skills & MCP** (3–4 wk) | Gateway spike → decision, catalog, OAuth connect flows, Vault broker, skills MCP server + git sync, personal skills | A user enables GitHub + a team skill in the UI and uses both in their next session, with no client changes |
| **MVP 4: Group policy** (2 wk) | Group-owner role (MVP 1 already has admin-managed group layers, locks and merge rules), allowlist narrowing, priorities UI, group-owner role, approval flow, reconciler to LiteLLM teams and gateway | A team owner restricts models, sets a budget and adds a team MCP server, all within org limits |
| **MVP 5: Memory** (2 wk) | mem0 deployment, scoping via gateway, managed `CLAUDE.md` guidance, optional hooks, memory UI | Claude recalls user- and project-scoped facts across sessions; users can view and delete them |

MVP 4's merge engine is designed in MVP 1 (the data model is layered from the start) but only exposed to teams in MVP 4.

---

## 10. Risks & open questions

| Risk / question | Mitigation |
|---|---|
| Local admins can edit managed files | Treat them as UX only. Hard limits live in LiteLLM, the gateway and network egress. MDM drift reports show the rendered etag per device. |
| Claude Code settings keys change between versions | Pin the version through MDM, pin the schema, and run a CI contract test that renders policies and validates them against the schema. |
| MCP-served skills approximate native skills (progressive disclosure, bundled scripts) | Server-side sandboxed tools for scripts; the plugin marketplace as a deliberate exception. Revisit if Claude Code adds remote skill sources. |
| LiteLLM MCP gateway may not support per-user credential injection | Time-boxed spike in MVP 3; ContextForge fallback behind the same URL. |
| Shared or multi-user Linux hosts | Render only the org layer to managed files; group and user layers still apply on the server through the key. |
| WSL provisioning is easy to miss | `ccfg doctor` detects it; the Intune script lists distros; the Get Started page has WSL instructions. |
| Memory may store secrets or PII | Secret scanning before writes, retention per scope, deletion by the user, team memory only by opt-in. |
| Which LiteLLM features are enterprise-licensed (e.g. JWT auth, some team controls) | Design uses OSS features (virtual keys via the admin API). Confirm against our LiteLLM license tier in phase 0. |
