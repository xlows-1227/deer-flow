# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Project Overview

DeerFlow is a LangGraph-based AI super agent system with a full-stack architecture. The backend provides a "super agent" with sandbox execution, persistent memory, subagent delegation, and extensible tool integration - all operating in per-thread isolated environments.

**Architecture**:

- **Gateway API** (port 8001): REST API plus embedded LangGraph-compatible agent runtime
- **Frontend** (port 3000): Next.js web interface
- **Nginx** (port 2026): Unified reverse proxy entry point
- **Provisioner** (port 8002, optional in Docker dev): Started only when sandbox is configured for provisioner/Kubernetes mode

**Runtime**:

- `make dev`, Docker dev, and production all run the agent runtime in Gateway via `RunManager` + `run_agent()` + `StreamBridge` (`packages/harness/deerflow/runtime/`). Nginx exposes that runtime at `/api/langgraph/*` and rewrites it to Gateway's native `/api/*` routers.
- External API V1 使用 `/api/v1/external/*` 对业务系统提供稳定接口，通过用户级 Bearer API Key 认证，并将公开 Conversation 映射到内部 Thread 后复用现有 RunManager。API Key 管理接口位于 `/api/v1/api-keys/current*`，仅接受浏览器 Cookie 会话和 CSRF。

**Project Structure**:

```
deer-flow/
├── Makefile                    # Root commands (check, install, dev, stop)
├── config.yaml                 # Main application configuration
├── extensions_config.json      # MCP servers and skills configuration
├── backend/                    # Backend application (this directory)
│   ├── Makefile               # Backend-only commands (dev, gateway, lint)
│   ├── langgraph.json         # LangGraph Studio graph configuration
│   ├── packages/
│   │   └── harness/           # deerflow-harness package (import: deerflow.*)
│   │       ├── pyproject.toml
│   │       └── deerflow/
│   │           ├── agents/            # LangGraph agent system
│   │           │   ├── lead_agent/    # Main agent (factory + system prompt)
│   │           │   ├── middlewares/   # 10 middleware components
│   │           │   ├── memory/        # Memory extraction, queue, prompts
│   │           │   └── thread_state.py # ThreadState schema
│   │           ├── sandbox/           # Sandbox execution system
│   │           │   ├── local/         # Local filesystem provider
│   │           │   ├── sandbox.py     # Abstract Sandbox interface
│   │           │   ├── tools.py       # bash, ls, read/write/str_replace
│   │           │   └── middleware.py  # Sandbox lifecycle management
│   │           ├── subagents/         # Subagent delegation system
│   │           │   ├── builtins/      # general-purpose, bash agents
│   │           │   ├── executor.py    # Background execution engine
│   │           │   └── registry.py    # Agent registry
│   │           ├── tools/builtins/    # Built-in tools (present_files, ask_clarification, view_image)
│   │           ├── mcp/               # MCP integration (tools, cache, client)
│   │           ├── models/            # Model factory with thinking/vision support
│   │           ├── skills/            # Skills discovery, loading, parsing
│   │           ├── config/            # Configuration system (app, model, sandbox, tool, etc.)
│   │           ├── community/         # Community tools (tavily, jina_ai, firecrawl, image_search, aio_sandbox)
│   │           ├── reflection/        # Dynamic module loading (resolve_variable, resolve_class)
│   │           ├── utils/             # Utilities (network, readability)
│   │           └── client.py          # Embedded Python client (DeerFlowClient)
│   ├── app/                   # Application layer (import: app.*)
│   │   ├── gateway/           # FastAPI Gateway API
│   │   │   ├── app.py         # FastAPI application
│   │   │   └── routers/       # FastAPI route modules (models, mcp, memory, skills, uploads, threads, artifacts, agents, suggestions, channels)
│   │   └── channels/          # IM platform integrations
│   ├── tests/                 # Test suite
│   └── docs/                  # Documentation
├── frontend/                   # Next.js frontend application
└── skills/                     # Agent skills directory
    ├── public/                # Public skills (committed)
    └── custom/                # Custom skills (gitignored)
```

## Important Development Guidelines

### Documentation Update Policy

**CRITICAL: Always update README.md and CLAUDE.md after every code change**

When making code changes, you MUST update the relevant documentation:

- Update `README.md` for user-facing changes (features, setup, usage instructions)
- Update `CLAUDE.md` for development changes (architecture, commands, workflows, internal systems)
- Keep documentation synchronized with the codebase at all times
- Ensure accuracy and timeliness of all documentation

## Commands

**Root directory** (for full application):

```bash
make check      # Check system requirements
make install    # Install all dependencies (frontend + backend)
make dev        # Start all services (Gateway + Frontend + Nginx), with config.yaml preflight
make start      # Start production services locally
make stop       # Stop all services
```

**Backend directory** (for backend development only):

```bash
make install    # Install backend dependencies
make dev        # Run Gateway API with reload (port 8001)
make gateway    # Run Gateway API only (port 8001)
make test       # Run all backend tests
make lint       # Lint with ruff
make format     # Format code with ruff
```

Regression tests related to Docker/provisioner behavior:

- `tests/test_docker_sandbox_mode_detection.py` (mode detection from `config.yaml`)
- `tests/test_provisioner_kubeconfig.py` (kubeconfig file/directory handling)

Boundary check (harness → app import firewall):

- `tests/test_harness_boundary.py` — ensures `packages/harness/deerflow/` never imports from `app.*`

CI runs these regression tests for every pull request via [.github/workflows/backend-unit-tests.yml](../.github/workflows/backend-unit-tests.yml).

## Architecture

### Harness / App Split

The backend is split into two layers with a strict dependency direction:

- **Harness** (`packages/harness/deerflow/`): Publishable agent framework package (`deerflow-harness`). Import prefix: `deerflow.*`. Contains agent orchestration, tools, sandbox, models, MCP, skills, config — everything needed to build and run agents.
- **App** (`app/`): Unpublished application code. Import prefix: `app.*`. Contains the FastAPI Gateway API and IM channel integrations (Feishu, Slack, Telegram, DingTalk).

**Dependency rule**: App imports deerflow, but deerflow never imports app. This boundary is enforced by `tests/test_harness_boundary.py` which runs in CI.

**Import conventions**:

```python
# Harness internal
from deerflow.agents import make_lead_agent
from deerflow.models import create_chat_model

# App internal
from app.gateway.app import app
from app.channels.service import start_channel_service

# App → Harness (allowed)
from deerflow.config import get_app_config

# Harness → App (FORBIDDEN — enforced by test_harness_boundary.py)
# from app.gateway.routers.uploads import ...  # ← will fail CI
```

### Agent System

**Lead Agent** (`packages/harness/deerflow/agents/lead_agent/agent.py`):

- Entry point: `make_lead_agent(config: RunnableConfig)` registered in `langgraph.json`
- Dynamic model selection via `create_chat_model()` with thinking/vision support
- Tools loaded via `get_available_tools()` - combines sandbox, built-in, MCP, community, and subagent tools
- System prompt generated by `apply_prompt_template()` with skills, memory, and subagent instructions

**ThreadState** (`packages/harness/deerflow/agents/thread_state.py`):

- Extends `AgentState` with: `sandbox`, `thread_data`, `title`, `artifacts`, `todos`, `uploaded_files`, `viewed_images`
- Uses custom reducers: `merge_artifacts` (deduplicate), `merge_viewed_images` (merge/clear)

**Runtime Configuration** (via `config.configurable`):

- `thinking_enabled` - Enable model's extended thinking
- `model_name` - Select specific LLM model
- `is_plan_mode` - Enable TodoList middleware
- `subagent_enabled` - Enable task delegation tool

### Middleware Chain

Lead-agent middlewares are assembled in strict append order across `packages/harness/deerflow/agents/middlewares/tool_error_handling_middleware.py` (`build_lead_runtime_middlewares`) and `packages/harness/deerflow/agents/lead_agent/agent.py` (`_build_middlewares`):

1. **ThreadDataMiddleware** - Creates per-thread directories under the user's isolation scope (`backend/.deer-flow/users/{user_id}/threads/{thread_id}/user-data/{workspace,uploads,outputs}`); resolves `user_id` via `get_effective_user_id()` (falls back to `"default"` in no-auth mode); Web UI thread deletion now follows LangGraph thread removal with Gateway cleanup of the local thread directory
2. **UploadsMiddleware** - Tracks and injects newly uploaded files into conversation
3. **SandboxMiddleware** - Acquires sandbox, stores `sandbox_id` in state
4. **DanglingToolCallMiddleware** - Injects placeholder ToolMessages for AIMessage tool_calls that lack responses (e.g., due to user interruption), including raw provider tool-call payloads preserved only in `additional_kwargs["tool_calls"]`
5. **FilePathImageMiddleware** - Materialises this turn's `file_path` image parts into `image_url` data URIs on the outbound request only; registered *before* `LLMErrorHandlingMiddleware` so images are inlined before the request-side content filter runs (conditional on vision support)
6. **LLMErrorHandlingMiddleware** - Normalizes provider/model invocation failures into recoverable assistant-facing errors before later middleware/tool stages run; also drops non-requestable content blocks (request-only) and fails the run instead of silently dropping a current-turn image
7. **GuardrailMiddleware** - Pre-tool-call authorization via pluggable `GuardrailProvider` protocol (optional, if `guardrails.enabled` in config). Evaluates each tool call and returns error ToolMessage on deny. Three provider options: built-in `AllowlistProvider` (zero deps), OAP policy providers (e.g. `aport-agent-guardrails`), or custom providers. See [docs/GUARDRAILS.md](docs/GUARDRAILS.md) for setup, usage, and how to implement a provider.
8. **SandboxAuditMiddleware** - Audits sandboxed shell/file operations for security logging before tool execution continues
9. **ToolErrorHandlingMiddleware** - Converts tool exceptions into error `ToolMessage`s so the run can continue instead of aborting
10. **DynamicContextMiddleware** - Injects date and optional owner memory into the first HumanMessage; Published Runs keep date context but force memory off
11. **SummarizationMiddleware** - Context reduction when approaching token limits (optional, if enabled; disabled for Published Runs)
12. **TodoListMiddleware** - Task tracking with `write_todos` tool (optional, if plan_mode)
13. **TitleMiddleware** - Auto-generates thread title after first complete exchange and normalizes structured message content before prompting the title model (disabled for Published Runs)
14. **MemoryMiddleware** - Queues conversations for async memory update (filters to user + final AI responses; disabled for Published Runs)
15. **ViewImageMiddleware** - Injects base64 image data before LLM call (conditional on vision support)
16. **DeferredToolFilterMiddleware** - Hides deferred tool schemas from the bound model until tool search is enabled (optional)
17. **SubagentLimitMiddleware** - Truncates excess `task` tool calls from model response to enforce `MAX_CONCURRENT_SUBAGENTS` limit (optional, if `subagent_enabled`)
18. **LoopDetectionMiddleware** - Detects repeated tool-call loops; hard-stop responses clear both structured `tool_calls` and raw provider tool-call metadata before forcing a final text answer
19. **Custom middleware** - Caller-supplied request/response behavior (optional)
20. **SafetyFinishReasonMiddleware** - Suppresses tool execution after provider safety termination (optional)
21. **TokenUsageMiddleware** - Records token usage and enforces the Published per-Run cap after every request-rewriting middleware has produced the final outbound request; mandatory for Published Runs even when optional global tracking is disabled
22. **ClarificationMiddleware** - Intercepts `ask_clarification` tool calls, interrupts via `Command(goto=END)` (must be last)

### Configuration System

**Main Configuration** (`config.yaml`):

Setup: Copy `config.example.yaml` to `config.yaml` in the **project root** directory.

**Config Versioning**: `config.example.yaml` has a `config_version` field. On startup, `AppConfig.from_file()` compares user version vs example version and emits a warning if outdated. Missing `config_version` = version 0. Run `make config-upgrade` to auto-merge missing fields. When changing the config schema, bump `config_version` in `config.example.yaml`.

**Config Caching**: `get_app_config()` caches the parsed config, but automatically reloads it when the resolved config path changes or the file's mtime increases. This keeps Gateway and LangGraph reads aligned with `config.yaml` edits without requiring a manual process restart.

**Config Hot-Reload Boundary**: Gateway dependencies route through `get_app_config()` on every request, so per-run fields like `models[*].max_tokens`, `summarization.*`, `title.*`, `memory.*`, `subagents.*`, `tools[*]`, and the agent system prompt pick up `config.yaml` edits on the next message. `AppConfig` is intentionally **not** cached on `app.state` — `lifespan()` keeps a local `startup_config` variable for one-shot bootstrap work (logging level, channels, `langgraph_runtime` engines) and passes it explicitly to `langgraph_runtime(app, startup_config)`. Infrastructure fields are **restart-required**:

| Field                                                    | Why a restart is required                                                                                                                                                   |
| -------------------------------------------------------- | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `database.*`                                             | `init_engine_from_config()` runs once during `langgraph_runtime()` startup; the SQLAlchemy engine holds the connection pool.                                                |
| `checkpointer.*` (including SQLite WAL/journal settings) | `make_checkpointer()` binds the persistent checkpointer once at startup.                                                                                                    |
| `run_events.*`                                           | `make_run_event_store()` selects memory- vs. SQL-backed implementation at startup.                                                                                          |
| `stream_bridge.*`                                        | `make_stream_bridge()` constructs the bridge object once.                                                                                                                   |
| `sandbox.use`                                            | `get_sandbox_provider()` caches the provider singleton (`_default_sandbox_provider`); a new class path takes effect only on next process start.                             |
| `log_level`                                              | `apply_logging_level()` is called only in `app.py` startup; it mutates the root logger's level, and `get_app_config()` returning a fresh `AppConfig` does not retrigger it. |
| `channels.*` IM platform credentials                     | `start_channel_service()` is invoked once during startup; live channels are not rebuilt on config change.                                                                   |

Configuration priority:

1. Explicit `config_path` argument
2. `DEER_FLOW_CONFIG_PATH` environment variable
3. `config.yaml` in current directory (backend/)
4. `config.yaml` in parent directory (project root - **recommended location**)

Config values starting with `$` are resolved as environment variables (e.g., `$OPENAI_API_KEY`).
`ModelConfig` also declares `use_responses_api` and `output_version` so OpenAI `/v1/responses` can be enabled explicitly while still using `langchain_openai:ChatOpenAI`.

**Extensions Configuration** (`extensions_config.json`):

MCP servers and skills are configured together in `extensions_config.json` in project root:

Configuration priority:

1. Explicit `config_path` argument
2. `DEER_FLOW_EXTENSIONS_CONFIG_PATH` environment variable
3. `extensions_config.json` in current directory (backend/)
4. `extensions_config.json` in parent directory (project root - **recommended location**)

### Gateway API (`app/gateway/`)

FastAPI application on port 8001 with health check at `GET /health`. Set `GATEWAY_ENABLE_DOCS=false` to disable `/docs`, `/redoc`, and `/openapi.json` in production (default: enabled).

CORS is same-origin by default when requests enter through nginx on port 2026. Split-origin or port-forwarded browser clients must opt in with `GATEWAY_CORS_ORIGINS` (comma-separated exact origins); Gateway `CORSMiddleware` and `CSRFMiddleware` both read that variable so browser CORS and auth-origin checks stay aligned.

`POST /api/v1/auth/login` is the unified first-call login endpoint and `POST /api/v1/auth/login/local` is the explicit local-provider endpoint. Both exact paths and their trailing-slash forms are public and CSRF-exempt; do not treat the unified route as a removed legacy path.

**Routers**:

| Router | Endpoints |
|--------|-----------|
| **Models** (`/api/models`) | `GET /` - list models; `GET /{name}` - model details |
| **Custom Models** (`/api/models/custom`) | `GET /` - list user's custom models; `POST /` - create; `PUT /{id}` - update; `DELETE /{id}` - delete |
| **MCP** (`/api/mcp`) | `GET /config` - get config; `PUT /config` - update config (saves to extensions_config.json) |
| **Skills** (`/api/skills`) | `GET /` - list skills; `GET /{name}` - details; `PUT /{name}` - update enabled; `POST /custom` - create custom `SKILL.md`; `POST /custom/ai-draft` - generate an AI draft without saving; `POST /upload` - multipart install from `.zip` / `.skill`; `POST /install` - install from thread artifact archive (accepts standard optional frontmatter like `version`, `author`, `compatibility`) |
| **Memory** (`/api/memory`) | `GET /` - memory data; `POST /reload` - force reload; `GET /config` - config; `GET /status` - config + data |
| **Files** (`/api/files`) | `GET /` - list user library; `GET /folders` - folder list; `POST /upload` - upload (rejects all reserved system roots); `GET /{path}` - download/preview; `DELETE /{path}` - delete |
| **File Shares** (`/api/file-shares`) | `POST /` - share an owned library/conversation file with a registered account email; `GET /` - list live files shared with the current user; `GET /{id}/content` - recipient-only read/download (active HTML/SVG content is served as plain text unless downloaded) |
| **Uploads** (`/api/threads/{id}/uploads`) | `POST /` - upload files (auto-converts PDF/PPT/Excel/Word); `GET /list` - list; `DELETE /{filename}` - delete |
| **Threads** (`/api/threads/{id}`) | `DELETE /` - remove DeerFlow-managed local thread data after LangGraph thread deletion; unexpected failures are logged server-side and return a generic 500 detail |
| **Artifacts** (`/api/threads/{id}/artifacts`) | `GET /{path}` - serve artifacts; active content types (`text/html`, `application/xhtml+xml`) are always forced as download attachments to reduce XSS risk; `image/svg+xml` is served **inline** so it renders in chat/preview `<img>` tags, with a strict `Content-Security-Policy` sandbox (no scripts) to neutralize XSS on direct navigation (`?download=true` still forces SVG download); `?download=true` forces download for other file types |
| **Suggestions** (`/api/threads/{id}/suggestions`) | `POST /` - generate follow-up questions; rich list/block model content is normalized before JSON parsing |
| **Thread Runs** (`/api/threads/{id}/runs`) | `POST /` - create background run; `POST /stream` - create + SSE stream; `POST /wait` - create + block; `GET /` - list runs; `GET /{rid}` - run details; `POST /{rid}/cancel` - cancel; `GET /{rid}/join` - join SSE; `GET /{rid}/messages` - paginated messages `{data, has_more}`; `GET /{rid}/events` - full event stream; `GET /../messages` - thread messages with feedback; `GET /../token-usage` - aggregate tokens |
| **Feedback** (`/api/threads/{id}/runs/{rid}/feedback`) | `PUT /` - upsert feedback; `DELETE /` - delete user feedback; `POST /` - create feedback; `GET /` - list feedback; `GET /stats` - aggregate stats; `DELETE /{fid}` - delete specific |
| **Runs** (`/api/runs`) | `POST /stream` - stateless run + SSE; `POST /wait` - stateless run + block; `GET /{rid}/messages` - paginated messages by run_id `{data, has_more}` (cursor: `after_seq`/`before_seq`); `GET /{rid}/feedback` - list feedback by run_id |

The web file manager presents thread attachments and `ThreadState.artifacts` through synthetic root collections, `对话上传` and `对话生成`, and received file-share references through `他人分享`. Source files remain in their owner/thread storage rather than being copied. All three roots are locked in the UI, omitted from manual upload destinations, and reserved by the Files API. Because thread search returns only the display title in `values`, the generated collection loads each bounded search result's latest checkpoint state to obtain `artifacts`. File-share creation validates the recipient against the registered `users` table and re-checks thread ownership for conversation sources; recipients receive read/download access only. Markdown uses the normal renderer, while HTML is fetched as non-executable text and rendered by the frontend with `allow-scripts allow-forms` in an opaque-origin sandbox (no `allow-same-origin`).

**RunManager / RunStore contract**:

- `RunManager.get()` is async; direct callers must `await` it.
- When a persistent `RunStore` is configured, `get()` and `list_by_thread()` hydrate historical runs from the store. In-memory records win for the same `run_id` so task, abort, and stream-control state stays attached to active local runs.
- `cancel()` and `create_or_reject(..., multitask_strategy="interrupt"|"rollback")` persist interrupted status through `RunStore.update_status()`, matching normal `set_status()` transitions.
- Store-only hydrated runs are readable history. If the current worker has no in-memory task/control state for that run, cancellation APIs can return 409 because this worker cannot stop the task.

**Skill execution privacy boundary**:
- Raw Skill bundle contents remain available only to the agent graph and internal checkpointer. `SkillContentRedactor` creates detached safe copies before RunJournal persistence, StreamBridge publication, and Gateway user-visible serialization.
- Gateway messages, events, state/history, wait responses, and public shares retain `tool_call_id` and safe Skill metadata while replacing protected results with `Skill instructions loaded.`. Legacy RunEventStore rows are redacted at read time, including `read_file` calls/results split across pages; orphan `read_file/grep/glob/ls/bash` results fail closed.
- Parent-visible `task` results are treated as a protected subagent boundary: prompt/result/provider metadata and follow-on trace/error details are hidden, while only a fixed success/failure summary is exposed.
- `skill_projection_manifest` and `skill_grants` are server-authoritative. `build_run_config()` strips client-provided values from body/config context; an authorization resolver may place trusted values on `request.state` for `inject_server_skill_context()` to copy into the run context.
- Redaction is fail-closed. Sensitive provider metadata, artifacts, trace/error text, and unsafe callbacks are not exported. New user-visible message/event endpoints must use `app.gateway.skill_redaction` rather than calling `serialize_channel_values()` directly.
- See [`docs/design/2026-07-13-skill-execution-content-redaction-spec.md`](../docs/design/2026-07-13-skill-execution-content-redaction-spec.md) and its linked implementation record.

Proxied through nginx: `/api/langgraph/*` → Gateway LangGraph-compatible runtime, all other `/api/*` → Gateway REST APIs.

**Auth invariant**: user-scoped APIs (e.g. Memory, Files) must not accept client-supplied `user_id` overrides; mismatches are rejected with 403.

#### Published-Agent Control Plane (M1)

The multi-tenant agent publishing platform adds a control plane that database-ifies agent identity, drafts, and immutable releases. All persistence lives under `packages/harness/deerflow/persistence/` (so agent tools can reuse it without importing `app.*`); HTTP routes live in `app/gateway/routers/published_agents.py`.

**Persistence entities** (each registered in `persistence/models/__init__.py` for Alembic):

| Package                        | Tables                                                                                   | Purpose                                                                                                                                                                                                        |
| ------------------------------ | ---------------------------------------------------------------------------------------- | -------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `persistence/published_agent/` | `published_agents`, `agent_drafts`, `agent_draft_skills`, `agent_draft_connector_grants` | Stable agent identity (owner+slug unique, `current_release_id` pointer) + 1:1 mutable draft with optimistic `revision`; skill/connector-grant sub-tables carry no secrets                                      |
| `persistence/agent_release/`   | `agent_releases`, `agent_release_skills`, `agent_release_connector_grants`               | Write-once publish snapshots (no `updated_at`, `(agent_id, release_no)` unique); the release repo exposes **no update mutators** — rollback repoints the pointer instead of mutating history                   |
| `persistence/skill_revision/`  | `skill_revisions`                                                                        | Content-addressed skill snapshots; `(skill_name, owner_scope, content_checksum)` unique (owner_scope is non-NULL: 'public' or the owner id) so identical content reuses a revision including for public skills |

All repositories are owner-scoped: every read/write takes `owner_user_id` and cross-owner access returns `None`/404 without leaking existence. JSON columns use the `_json` suffix and are renamed by the repository layer.

**Publishing services** (`packages/harness/deerflow/publishing/`):

- `draft_service.py` — `DraftService`: create/edit agents, partial draft updates (revision-conflict → 409), skill selection (ownership-checked), connector grants checked against both owner/active state and authoritative Connector-type capabilities, lifecycle (suspend/resume/archive, never delete). Studio option rows retain the Skill catalog's `display_name`, English `description`, and `description_zh`; these presentation fields do not participate in authorization.
- `validation.py` — `validate_draft_for_publish()`: pure function implementing the publish rules (design §8.2); aggregates all violations rather than fail-fast, and only counts grants whose current Connector type supports the granted capability.
- `publish_service.py` — `PublishService.publish()` captures draft + skill/grant children in one SQL snapshot. Skill file trees are captured twice and bracketed by fresh enabled/visibility/owner reads; connector requirements are parsed from the exact frozen `SKILL.md` bytes, and same-checksum revision metadata mismatches fail closed. Tool groups are platform-managed for database Studio Agents: draft/sandbox runtime ignores legacy draft selections, and each new immutable Release snapshots the current platform group whitelist. Historical Releases and legacy filesystem Agents remain unchanged. The release transaction locks identity then draft, rechecks the revision, pins Skill revisions, inserts the immutable release, and switches the pointer. Concurrent authoring returns `DRAFT_REVISION_CONFLICT` (HTTP 409) without a release. `rollback()` repoints `current_release_id` only. Studio drafts default to `explicit + []`; only conversational/legacy inputs that omit skills use `inherit`.
- `content_store.py` — `ImmutableContentStore` protocol + `LocalContentStore`; opaque `cs://<ns>/<checksum>` refs, atomic writes, idempotent puts.
- `instructions.py` — `compose_agent_instructions()`: AGENT.md then SOUL.md into labelled prompt blocks. This remains the runtime compatibility contract for legacy drafts and immutable Releases; Studio keeps AGENT.md user-editable from a complete work-rules template while SOUL.md is generated from a managed personality preset. Legacy custom SOUL content remains read-only until the owner explicitly selects a preset.
- `import_service.py` — `AgentImportService`: imports legacy `users/{uid}/agents/{name}/` filesystem agents as `status=draft` rows; identity, draft, and Skills commit in one transaction so failures leave no partial slug and retries are safe (never auto-publishes, never deletes source files).
- `factory.py` — `build_draft_service()` / `build_publish_service()`: wire the services to live persistence + skill/connector subsystems; return `None` when no DB engine is configured (CLI fallback).

**Gateway routes** (`/api/published-agents`, session-only auth + CSRF):

Published-Agent slugs use one exact, case-preserving contract across the control plane and database-backed runtime: `[A-Za-z0-9-]{1,64}`. Creation and legacy import reject/skip noncanonical slugs, and Gateway assistant routing never lowercases or rewrites them.

| Method | Path                                       | Purpose                                                                                                              |
| ------ | ------------------------------------------ | -------------------------------------------------------------------------------------------------------------------- |
| POST   | ``                                         | Create agent identity + empty draft                                                                                  |
| GET    | ``                                         | List owner's agents                                                                                                  |
| GET    | `/{agent_id}`                              | Agent detail + draft                                                                                                 |
| GET    | `/{agent_id}/draft/options`                | Owner-authorized Studio Skill catalog with localized metadata and declared Connector capability requirements         |
| POST   | `/{agent_id}/draft/sandbox-runs`           | Start a non-billable Run from the saved draft and freeze its revision/capability scope                               |
| GET    | `/draft/sandbox-threads/{thread_id}`       | Return the owner-only frozen Skill and Connector scope used by the sandbox chat composer                             |
| GET    | `/{agent_id}/usage?days=&source=&key_id=`  | Owner-scoped daily usage; source/credential filters are part of the SQL predicate                                    |
| GET    | `/{agent_id}/quota`                        | Platform defaults + draft owner overrides + bounded next-Release effective values                                    |
| GET    | `/{agent_id}/audit?limit=`                 | Recent rejection metadata only; response omits content and identifying hashes                                        |
| PATCH  | `/{agent_id}/draft`                        | Update draft (revision required; 409 on conflict; 422 on malformed/duplicate/unselectable Skill or Connector grants) |
| POST   | `/{agent_id}/archive` `/suspend` `/resume` | Lifecycle (no deletion)                                                                                              |
| POST   | `/{agent_id}/releases`                     | Publish (422 with aggregated violations on validation failure)                                                       |
| GET    | `/{agent_id}/releases`                     | Release history (owner-only)                                                                                         |
| GET    | `/{agent_id}/releases/{release_no}`        | Single release detail                                                                                                |
| POST   | `/{agent_id}/rollback`                     | Atomic pointer rollback                                                                                              |
| GET    | `/import/candidates`                       | Legacy filesystem agents importable by caller                                                                        |
| POST   | `/import`                                  | Import one legacy agent as a draft                                                                                   |

The conversational `setup_agent` / `update_agent` tools are **async LangChain tools** (`async def`) that directly `await` `DraftService` on the Gateway's event loop — no executor and no cross-loop `AsyncEngine` sharing. Setup (identity + draft + skills) and update (metadata + all draft fields + skills) each use one SQLAlchemy session and one commit. All paths that lock both authoring rows use the global `published_agents` identity → `agent_drafts` order, including publish. Persistence mode writes only the database: before the synchronous graph factory runs, the async Gateway worker removes caller-supplied `__agent_*` fields and hydrates the owner-scoped draft into the run config, including combined AGENT→SOUL instructions, skill-selection mode, and draft revision. A confirmed database miss may read only that owner's legacy `SOUL.md` / `config.yaml` during migration; database/query errors, another owner's files, and the shared legacy directory never trigger fallback. When persistence is unavailable (CLI), files are the sole source of truth and a best-effort multi-file transaction compensates normal write errors. Sync embedded custom-agent runs are rejected while a live async database engine exists; default-agent embedded flows remain supported. Unresolved skills are listed in the ToolMessage.

Draft-sandbox metadata keys are server-reserved on Thread create/PATCH and are stripped from ordinary Run metadata before persistence. Initial sandbox Runs also persist `agent_name` plus `agent_display_name` for Agent-aware chat-history routing and labels. `start_run()` detects a trusted sandbox Thread and reconstructs `DraftSandboxContext` before every follow-up message, restoring the exact Skill list and Connector capability map. Reconstruction is permitted only while the monotonic draft revision still matches; a changed draft returns `draft_sandbox_revision_stale` (409) and requires a new sandbox conversation.

**Migration CLI**: `PYTHONPATH=. python scripts/migrate_published_agents.py [--dry-run] --user-id USER_ID` lists candidates and imports each as a draft.

Alembic head after M1: `2026_07_13_draft_skill_mode` (chain: `... → 2026_07_09_umodel_caps → 2026_07_12_published_agents → 2026_07_12_agent_releases → 2026_07_12_widen_published_agent_ids (compat stub) → 2026_07_12_widen_agent_ids → 2026_07_13_draft_skill_mode`).

**Final Published-Agent acceptance gate (M4):**

- `tests/test_acceptance_multi_tenant.py` maps design §19 items 1–5 and 8–14
  one-to-one onto real SQLite repositories and publishing services.
- The matching frontend gate is
  `frontend/tests/e2e/multi-tenant-acceptance.spec.ts`; it covers instruction
  combinations, draft/live separation, publish-before-Key, and late Feishu
  binding.
- Public curl examples must use the Agent API request contract
  `{"message":"..."}`. Do not substitute the internal LangGraph
  `input.messages` shape.
- Operational procedures and invariants are maintained in
  `../docs/PUBLISHED_AGENTS.md`.

#### Published-Agent Runtime and Agent API (M2)

M2 exposes each published Agent through stable routes under
`/api/v1/agents/{agent_id}`. Authentication uses Agent-scoped `dfa_...` Bearer
keys; it is separate from user-level External API `dfk_...` keys and browser
sessions. `AgentAPIAuthMiddleware` establishes the owner, Agent, and credential
principals from persistence. A Key used against another Agent returns 404.

`GET /api/v1/agents/{agent_id}/capabilities` resolves the same current immutable
Release as a Run and returns only sorted frozen Skill technical names,
`display_name`, Chinese-preferred descriptions, plus the active model config
alias/display name and thinking/reasoning/vision flags. Skill display metadata
is parsed from the immutable `SKILL.md`; missing localization falls back to the
technical name or English description. It never returns Skill content/revisions,
Connector authority, provider model IDs, endpoints, secrets, instructions, or
internal Release identifiers. The models array is intentionally empty or
single-item because public Run bodies cannot select a different model.

`PublishedAgentResolver` loads the stable Agent, freezes its current immutable
Release for the new Run, intersects Release Connector grants with the current
active authoritative Connector type capabilities, composes AGENT→SOUL
instructions, and resolves Agent-wide plus Key-specific quotas. Only
`source="api"|"feishu"` enters `PublishedAgentContext`; internal Conversation
mapping keys use `agent-api:<credential_id>` and must never be passed as runtime
source values.

The resolver also reads each owner/public-scoped pinned Skill snapshot from the
immutable content store, derives the effective `allowed-tools` whitelist, and
composes the exact frozen `SKILL.md` body into the trusted Published prompt;
missing, malformed, cross-owner, or visibility-invalid frozen content fails
closed. Trusted Connector authority is copied into
`runtime.context` as exact `(connector_id, capability)` pairs, and Connector
owner matching never bypasses that published-Release restriction. Database
table sampling is a plain `SELECT * ... LIMIT n`, so it authorizes and audits
`database.query`; grants and Release snapshots that still name the retired
`database.table.sample` are canonicalized to `database.query` and keep working.

`build_published_run_config()` is fail-closed: published runs do not install
`MemoryMiddleware`, do not inject/read/write owner memory, disable subagents and
plan mode, and filter management tools. Caller request bodies cannot select the
owner, model, Release, Skills, connectors, tool policy, or runtime config.
Published runs disable Title and Summarization auxiliary-model middleware and
always install the token-limit middleware after request-rewriting middleware,
so loop warnings are included in the final input estimate. RunJournal token
accounting is mandatory for Published Runs even when optional global token
attribution is disabled.

M2 persistence packages:

| Package                              | Tables / responsibility                                                                                             |
| ------------------------------------ | ------------------------------------------------------------------------------------------------------------------- |
| `persistence/agent_api_key/`         | Slow-salted hashes, one-time plaintext creation, multiple active named Keys, delete/rotate/revoke/expiry and Key overrides |
| `persistence/agent_usage/`           | `agent_quota_reservations` and exactly-once `agent_usage_records`                                                   |
| `persistence/external_conversation/` | Published conversations scoped by Agent + credential while retaining External API V1 mappings                       |
| `persistence/external_audit/`        | Metadata-only owner/external-actor dual-principal audit events                                                      |

Quota reservation is serialized per Agent (SQLite `BEGIN IMMEDIATE`, PostgreSQL
advisory transaction lock). Platform/owner limits are checked over all Agent
Keys, while Key overrides are checked only over that credential; all Keys remain
subject to Agent hard caps. The request key is unique, and settlement plus the
usage insert occurs in one transaction. The quota-reserve transaction stores a
server-allocated `run_id` before Run persistence begins, so every possible Run
is already durably bound to its pending reservation settlement outbox. Terminal
settlement uses bounded retry; Gateway
shutdown drains in-memory settlement tasks within a fixed timeout, and startup
uses an explicit privileged recovery scope to scan Run-bound pending
reservations and recover terminal usage idempotently. A periodic recovery pass
also settles shared-database orphan rows as timeout after their max-run deadline.
If a process exits after pre-binding but before Run persistence, recovery waits
until that deadline, confirms the Run is still absent, then releases the
reservation and the owner-scoped incomplete idempotency claim. Bound
reservations never expire into a silent release. Success, failure, cancellation,
and timeout are idempotent terminal states.

Correlation/`X-Request-ID` values are observability-only: non-idempotent calls
receive a server-generated quota attempt id. Resolver failures happen before
idempotency claim; cancellation before worker binding discards the durable
pending Run and releases both quota and claim. After a Run starts, its durable
outbox binding and settlement watcher are installed before response
serialization/idempotency completion. Timeout settlement joins the cancelled
worker so its final token flush is visible. Key overrides accept only supported
positive-integer fields.

All owner management/accounting repository operations are owner-scoped. Agent
Key management joins `published_agents.owner_user_id`; quota settlement,
release, get, and list filter `owner_user_id`; published conversation lookup
includes its owner; audit listing rejects an unscoped query. The retained direct
`record_usage()` repository entry point also requires an explicit owner and
never returns another owner's row on a global `run_id` conflict. The sole
cross-owner read is the startup/periodic settlement recovery scan, guarded by a
system-only recovery scope rather than exposed as an ordinary repository query.

Studio operations filtering stays below the router boundary:
`AgentUsageRepository.aggregate_daily()` accepts optional source and credential
predicates, while `ExternalAuditRepository.list()` applies the minimum status
code before ordering and limiting. The audit route then allowlists operational
metadata only; request/response bodies, actor hashes, client IP hashes, and
User-Agent are never returned. Quota policy reads the runtime
`PublishingConfig.platform_quota`; draft overrides remain revisioned authoring
state and do not affect the current Release until the next publish.

Public JSON/SSE responses are constructed by explicit allowlist serializers.
Never expose owner ids, Release ids/numbers, instruction source, model policy,
Skill revisions, Connector metadata, credentials/hashes, internal thread ids,
or paths. Owner-only Key management and usage aggregation remain under
`/api/published-agents/{agent_id}` with session auth + CSRF.

The OneData adapter accepts both discovery success-code variants used by
deployed services: legacy `-9999800` and HTTP-style `200`. `_raise_for_discovery`
must continue to reject all other application-level codes even when the HTTP
response itself is 200, while returning the upstream `result` unchanged for
capability-specific shape validation.

OneData discovery metadata is normalized across deployed `callUrl` and legacy
`calUrl` spellings. The typed `get_onedata_api_params` and `call_onedata_api`
tools keep `api_id` visible in the model-facing schema; `call_onedata_api`
resolves the business URL server-side through `get_params`. The generic
`call_connector_action` remains available and accepts either `apiId` or
`api_id`, including automatic URL resolution for `onedata.call_api`.
OneData connector `config.auth_mode` supports `legacy_raw` (default) and
`hmac_sha256`; `config.response_mode` supports `raw` (default) and `strict`.
The adapter accepts camelCase and snake_case request aliases, requires paired
pagination fields, and strict response handling treats only `-9999800`, `0`,
and `200` as successful business statuses.

Alembic head after M2: `2026_07_14_agent_audit_principals` (M2 chain:
`2026_07_14_agent_api_keys → 2026_07_14_agent_conversation_scope →
2026_07_14_agent_usage_quota → 2026_07_14_agent_audit_principals`).

M2 focused regression:

```bash
pytest tests/test_published_agent_resolver.py tests/test_memoryless_runtime_policy.py \
  tests/test_agent_api_key_repo.py tests/test_published_agent_keys_router.py \
  tests/test_agent_public_api.py tests/test_quota_inheritance.py \
  tests/test_quota_reservation.py tests/test_agent_usage_accounting.py \
  tests/test_external_api_audit.py tests/test_connectors_service.py \
  tests/test_skill_revision_repo.py tests/test_token_usage_middleware.py \
  tests/test_run_worker_rollback.py tests/test_gateway_services.py -q
```

### Sandbox System (`packages/harness/deerflow/sandbox/`)

**Interface**: Abstract `Sandbox` with `execute_command`, `read_file`, `write_file`, `list_dir`
**Provider Pattern**: `SandboxProvider` with `acquire`, `acquire_async`, `acquire_with_lease_async`, `accept_acquisition`, `abandon_acquisition`, `get`, and `release` lifecycle. Async agent/tool paths call async sandbox lifecycle hooks so Docker sandbox creation, discovery, cross-process locking, readiness polling, and release stay off the event loop. Timeout-sensitive callers use `SandboxAcquisition` handles; AIO conditionally abandons only capacity introduced by that acquisition and protects same-thread reuse with accepted-use generations.
**Implementations**:

- `LocalSandboxProvider` - Local filesystem execution. `acquire(thread_id)` returns a per-thread `LocalSandbox` (id `local:{thread_id}`) whose `path_mappings` resolve `/mnt/user-data/{workspace,uploads,outputs}` and `/mnt/acp-workspace` to that thread's host directories, so the public `Sandbox` API honours the `/mnt/user-data` contract uniformly with AIO. `acquire()` / `acquire(None)` keeps the legacy generic singleton (id `local`) for callers without a thread context. Per-thread sandboxes are held in an LRU cache (default 256 entries) guarded by a `threading.Lock`.
- `AioSandboxProvider` (`packages/harness/deerflow/community/`) - Docker-based isolation

**Virtual Path System**:

- Agent sees: `/mnt/user-data/{workspace,uploads,outputs}`, `/mnt/skills`
- Physical: `backend/.deer-flow/users/{user_id}/threads/{thread_id}/user-data/...`, `deer-flow/skills/`
- Translation: `LocalSandboxProvider` builds per-thread `PathMapping`s for the user-data prefixes at acquire time; `tools.py` keeps `replace_virtual_path()` / `replace_virtual_paths_in_command()` as a defense-in-depth layer (and for path validation). AIO has the directories volume-mounted at the same virtual paths inside its container, so both implementations accept `/mnt/user-data/...` natively.
- Detection: `is_local_sandbox()` accepts both `sandbox_id == "local"` (legacy / no-thread) and `sandbox_id.startswith("local:")` (per-thread)

**Sandbox Tools** (in `packages/harness/deerflow/sandbox/tools.py`):

- `bash` - Execute commands with path translation and error handling
- `ls` - Directory listing (tree format, max 2 levels)
- `read_file` - Read file contents with optional line range
- `write_file` - Write/append to files, creates directories; overwrites by default and exposes the `append` argument in the model-facing schema for end-of-file writes
- `str_replace` - Substring replacement (single or all occurrences); same-path serialization is scoped to `(sandbox.id, path)` so isolated sandboxes do not contend on identical virtual paths inside one process

### Subagent System (`packages/harness/deerflow/subagents/`)

**Built-in Agents**: `general-purpose` (all tools except `task`) and `bash` (command specialist)
**Execution**: Dual thread pool - `_scheduler_pool` (3 workers) + `_execution_pool` (3 workers)
**Concurrency**: `MAX_CONCURRENT_SUBAGENTS = 3` enforced by `SubagentLimitMiddleware` (truncates excess tool calls in `after_model`), 15-minute timeout
**Flow**: `task()` tool → `SubagentExecutor` → background thread → poll 5s → SSE events → result
**Events**: `task_started`, `task_running`, `task_completed`/`task_failed`/`task_timed_out`

### Tool System (`packages/harness/deerflow/tools/`)

`get_available_tools(groups, include_mcp, model_name, subagent_enabled)` assembles:

1. **Config-defined tools** - Resolved from `config.yaml` via `resolve_variable()`
2. **MCP tools** - From enabled MCP servers (lazy initialized, cached with mtime invalidation)
3. **Built-in tools**:
   - `present_files` - Make output files visible to user (only `/mnt/user-data/outputs`)
   - `ask_clarification` - Request clarification (intercepted by ClarificationMiddleware → interrupts)
   - `view_image` - Read image as base64 (added only if model supports vision)
   - `setup_agent` - Bootstrap-only: persist a brand-new custom-agent authoring draft (legacy files only in no-DB mode). Bound only when `is_bootstrap=True`.
   - `update_agent` - Custom-agent-only: persist partial self-updates to the current authoring draft atomically (legacy files only in no-DB mode). Bound when `agent_name` is set and `is_bootstrap=False`.
4. **Subagent tool** (if enabled):
   - `task` - Delegate to subagent (description, prompt, subagent_type)

**Community tools** (`packages/harness/deerflow/community/`):

- `tavily/` - Web search (5 results default) and web fetch (4KB limit)
- `jina_ai/` - Web fetch via Jina reader API with readability extraction
- `firecrawl/` - Web scraping via Firecrawl API

**ACP agent tools**:

- `invoke_acp_agent` - Invokes external ACP-compatible agents from `config.yaml`
- ACP launchers must be real ACP adapters. The standard `codex` CLI is not ACP-compatible by itself; configure a wrapper such as `npx -y @zed-industries/codex-acp` or an installed `codex-acp` binary
- Missing ACP executables now return an actionable error message instead of a raw `[Errno 2]`
- Each ACP agent uses a per-thread workspace at `{base_dir}/users/{user_id}/threads/{thread_id}/acp-workspace/`. The workspace is accessible to the lead agent via the virtual path `/mnt/acp-workspace/` (read-only). In docker sandbox mode, the directory is volume-mounted into the container at `/mnt/acp-workspace` (read-only); in local sandbox mode, path translation is handled by `tools.py`
- `image_search/` - Image search via DuckDuckGo

### MCP System (`packages/harness/deerflow/mcp/`)

- Uses `langchain-mcp-adapters` `MultiServerMCPClient` for multi-server management
- **Lazy initialization**: Tools loaded on first use via `get_cached_mcp_tools()`
- **Cache invalidation**: Detects config file changes via mtime comparison
- **Transports**: stdio (command-based), SSE, HTTP
- **OAuth (HTTP/SSE)**: Supports token endpoint flows (`client_credentials`, `refresh_token`) with automatic token refresh + Authorization header injection
- **Runtime updates**: Gateway API saves to extensions_config.json; LangGraph detects via mtime

### Skills System (`packages/harness/deerflow/skills/`)

- **Location**: `deer-flow/skills/{public,custom}/`
- **Format**: Directory with `SKILL.md` (YAML frontmatter: name, description, license, allowed-tools)
- **Loading**: `load_skills()` recursively scans `skills/{public,custom}` for `SKILL.md`, parses metadata, and reads enabled state from extensions_config.json
- **Injection**: Enabled skills listed in agent system prompt with container paths
- **Creation**: `POST /api/skills/custom` validates and writes a custom `SKILL.md`; `POST /api/skills/custom/ai-draft` calls the configured chat model to produce an editable draft only
- **Installation**: `POST /api/skills/install` extracts thread artifact archives; `POST /api/skills/upload` accepts multipart `.zip` and `.skill` uploads; both install into `custom/` through the shared safe ZIP extraction, frontmatter validation, duplicate-name rejection, and security scan path
- **Execution privacy**: `privacy.py` classifies Skill projection access using explicit run manifests/grants first and the normalized configured Skill root as a compatibility fallback. Correlation is isolated by `(run_id, namespace, tool_call_id)` and all user-boundary transformations return copies without mutating graph/checkpoint messages.

### Model Factory (`packages/harness/deerflow/models/factory.py`)

- `create_chat_model(name, thinking_enabled)` instantiates LLM from config via reflection
- Supports `thinking_enabled` flag with per-model `when_thinking_enabled` overrides
- Supports vLLM-style thinking toggles via `when_thinking_enabled.extra_body.chat_template_kwargs.enable_thinking` for Qwen reasoning models, while normalizing legacy `thinking` configs for backward compatibility
- Supports `supports_vision` flag for image understanding models
- Config values starting with `$` resolved as environment variables
- Missing provider modules surface actionable install hints from reflection resolvers (for example `uv add langchain-google-genai`)

### vLLM Provider (`packages/harness/deerflow/models/vllm_provider.py`)

- `VllmChatModel` subclasses `langchain_openai:ChatOpenAI` for vLLM 0.19.0 OpenAI-compatible endpoints
- Preserves vLLM's non-standard assistant `reasoning` field on full responses, streaming deltas, and follow-up tool-call turns
- Designed for configs that enable thinking through `extra_body.chat_template_kwargs.enable_thinking` on vLLM 0.19.0 Qwen reasoning models, while accepting the older `thinking` alias

### IM Channels System (`app/channels/`)

Bridges external messaging platforms (Feishu, Slack, Telegram, DingTalk) to the DeerFlow agent via the LangGraph Server.

**Architecture**: Legacy `config.yaml` channels communicate with Gateway through the `langgraph-sdk` HTTP client (same as the frontend). Database-backed Published-Agent Feishu bindings share the MessageBus but take a binding-aware branch before any legacy session resolution: durable DB mapping → `PublishedAgentResolver(source="feishu")` → quota reservation → memory-free Published Run → exactly-once usage settlement. A dynamic binding must never use the default assistant or JSON mapping fallback.

**Components**:

- `message_bus.py` - Async pub/sub hub (`InboundMessage` → queue → dispatcher; `OutboundMessage` → callbacks → channels)
- `store.py` - legacy JSON mapping plus `DbMappingStore`; DB mapping scopes p2p by `(binding, chat, user)` and groups by `(binding, chat, topic)`
- `manager.py` - Core dispatcher: routes trusted `binding_id` metadata to `PublishedChannelRuntime`; other messages retain legacy SDK behavior
- `published_runtime.py` - trusted mapping/resolver/quota/Run/usage composition for dynamic bindings, including Gateway stream consumption and last-turn artifact extraction
- `supervisor.py` - one ready/error-handshaked Feishu WebSocket lifecycle per active DB binding; all SDK clients share one process-owned loop, while stop/restart joins only the selected binding
- `base.py` - Abstract `Channel` base class (start/stop/send lifecycle)
- `service.py` - Manages lifecycle of all configured channels from `config.yaml`
- `slack.py` / `feishu.py` / `telegram.py` / `dingtalk.py` - Platform-specific implementations (`feishu.py` tracks the running card `message_id` in memory and patches the same card in place; `dingtalk.py` optionally uses AI Card streaming for in-place updates when `card_template_id` is configured)

**Published Feishu flow**: app-credential-authenticated SDK WebSocket (`im.message.receive_v1` and `card.action.trigger`) → application event-header token comparison + timestamp replay check → durable `(binding_id, event_id)` claim → MessageBus → stable binding/Agent DB mapping → Published resolver → cheap declared-input checks → quota reserve → authenticated streaming attachment materialization → Gateway Run with Published runtime policy → terminal usage settlement → outbound card. Card button/confirm callbacks from Skill-sent cards use the same long connection and become a new inbound chat payload (`{"type":"feishu_card_action",...}`); they do not resume the previous Run. The SDK long-connection path exposes no HTTP callback signature and internally uses `do_without_validation`, so the application token check is mandatory. Verification and dedup occur before quota. Same event ids on different bindings are independent. Group card clicks should put `chat_type` / `topic_id` in the button `value` so mapping matches the original conversation.

**Legacy flow**: External platform → MessageBus → JSON thread mapping/Gateway thread creation → Feishu streaming or Slack/Telegram `runs.wait()` → outbound callback. The internal SDK client injects process-local internal auth plus a matching CSRF cookie/header pair.

**Configuration** (`config.yaml` -> `channels`):

- `langgraph_url` - LangGraph-compatible Gateway API base URL (default: `http://localhost:8001/api`)
- `gateway_url` - Gateway API URL for auxiliary commands (default: `http://localhost:8001`)
- In Docker Compose, IM channels run inside the `gateway` container, so `localhost` points back to that container. Use `http://gateway:8001/api` for `langgraph_url` and `http://gateway:8001` for `gateway_url`, or set `DEER_FLOW_CHANNELS_LANGGRAPH_URL` / `DEER_FLOW_CHANNELS_GATEWAY_URL`.
- Per-channel configs: `feishu` (app_id, app_secret), `slack` (bot_token, app_token), `telegram` (bot_token), `dingtalk` (client_id, client_secret, optional `card_template_id` for AI Card streaming)

**Published Feishu deployment and operations**:

- M3 v1 runs exactly one Gateway process with the Published Feishu Supervisor. Set one stable `DEER_FLOW_SECRET_STORE_KEY` on that process. Generate it with `python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"`. Ciphertext lives at `${DEER_FLOW_HOME:-.deer-flow}/secret-store/feishu/`; the database stores opaque refs only. Never log or return the decrypted `app_secret`, `verification_token`, or `encrypt_key`.
- Owner/session + CSRF routes are `/api/published-agents/{agent_id}/channels`: `POST/GET`, `POST /{binding_id}/{test|start|stop|restart}`, `PATCH /{binding_id}`, and `DELETE /{binding_id}`. Create and rotate carry the entire encrypted credential bundle; active rotation restarts only after the old connection exits.
- The Supervisor acquires `${DEER_FLOW_HOME:-.deer-flow}/published-feishu-supervisor.lock` before startup recovery; stop all pre-fence Gateways before rolling out this build. Runtime claims are persisted and re-read before WebSocket open, the provisional lease is renewed until readiness, and confirmation happens only after ready. Explicit operations and startup reload share one convergence helper and select from its closed named policy enum: the normal path from initial row re-read through final health projection has a 25-second per-binding deadline, cancellation teardown has one shared 2-second budget for tracked start/renewal/stop/release tasks, and fallback health projection has a separate 2-second bound. Runtime claims are deadline-owned tasks, never operations under a cross-binding lock. Timeout, exception, and self-cancellation are all outcome-ambiguous even when the client task is already done. Every such claim remains explicit process ownership until a system-scoped row-lock transaction serializes with any in-flight commit and clears only its exact token; transient reconciliation errors retain the same retry owner. Exact-token reconciliation projects startup failure into the newly released health epoch only while the expected claim generation still identifies that failed attempt, returns a named durable result, and never overwrites a foreign successor. Process-local failure health is published only after a durable fingerprint re-read still matches that result. Shutdown drains both late claim/release ownership and every quiescing transport/release owner inside one 20-second Supervisor budget, and the production Gateway wrapper allows that full budget plus the normal 5-second scheduling margin while keeping ordinary hooks capped at 5 seconds. Unresolved ownership raises without marking shutdown complete or releasing the leader fence; a later call on the same Supervisor retries convergence. A transport task that does not acknowledge cancellation remains attached to a quiescing cleanup retry owner and keeps its fencing token; it cannot be replaced before confirmed exit. Timeout, database failure, renewal failure, or token mismatch records only that binding unhealthy; ready peers remain managed. Lease timestamps never authorize takeover, STOP, or physical delete. A matching explicit release after `stop()` returns is the normal acknowledgement; only a newly acquired OS leader fence proves a hard-killed old process is gone and authorizes clearing its orphaned tokens. Cancelled fence acquisition drains the blocking worker and releases a late-acquired OS lock before propagating cancellation. Readiness is not exit confirmation: failed stop/release retains one quiescing retry owner even after `is_running=False` and rejects replacement. POST/PATCH move `agent_channel_secret_ingests` through `reserved → writing(token,generation,lease) → ready`, heartbeat slow writes, and atomically transfer only ready rows during create/stage. Janitors claim expired writers but retain the DB cleanup owner when ciphertext is still absent, so a paused atomic writer cannot create an orphan. Legacy `.pending` cleanup is paused during rolling upgrades unless the binding already owns the ref. Tombstones/stop fences reject start/restart/rotation, and retryable cleanup returns `409`.
- `_record_health()` always sends the expected durable `runtime_generation`, `runtime_lease_token`, and a monotonic `health_revision`. `AgentChannelRepository.update_health()` accepts only a newer matching observation, and local health changes only when that durable CAS succeeded and the observation is still process-locally latest. `update_credentials()` advances `runtime_generation` before resetting health/revision, making credential replacement a new health epoch for both inactive and active bindings; an old-secret probe therefore becomes stale before the active runtime restart. Detached stale writers are result-consumed but cannot block peers or overwrite a successor or a newer same-generation observation. Persistence failures/timeouts return a call-local fallback without publishing it into the shared health snapshot. Use `running_binding_ids` for serving/non-quiescing transports and `owned_binding_ids` only for internal fencing/cleanup convergence; runtime health callbacks must use the same serving predicate. A credential probe invalidated by restart or credential rotation returns the current durable health rather than retrying its stale write or escaping as HTTP 500.
- Conversation mappings and event claims live in `channel_conversation_mappings` and `channel_event_dedup`. Both inbound repositories require the unforgeable system scope; mapping validates binding-to-Agent ownership and event claim validates a persisted Feishu binding before insertion. Owner listing joins through `published_agents.owner_user_id`.
- Dynamic Runs consume `StreamBridge` values/messages independently from card delivery. A capacity-one latest-progress queue may drop slow intermediate updates after a 250 ms drain window, while final values and `present_files` artifacts always drain on the main stream path.
- Attachment admission happens after Published resolver and quota reservation. It permits at most 10 resources, 50 MiB each, and an effective aggregate `UTF-8 text + actual bytes` limit. Published resources use authenticated streaming HTTP with bounded connect/read/overall deadlines. AIO `creating` and active lifecycle records carry a provider instance ID, generation, and renewable lease under the sandbox file lock. Periodic discovery is observational, and explicit discovery refuses another provider's live lifecycle lease; only the same owner or an expired record may adopt. Late compensation and destroy revalidate generation/owner.
- Attachment cleanup remains a fenced JSON outbox with bounded global recovery. Before request admission, two disposable scan workers and their process-owned pool manager are prestarted. Owner `DELETE` and binding startup cleanup-health projection send the complete directory-enumeration/stat/size/read/parse operation to one worker with a 2-second budget; neither path starts a process or performs a filesystem scan. Timeout terminates/kills that worker while the prestarted standby remains usable; invalid state, concurrency and worker exhaustion fail closed with `409`. The background manager replenishes lost slots with bounded backoff and rolls back partial prestart failures. Readiness polling checks shutdown in short slices. Every terminate/kill path performs a final `is_alive()` check; successful shutdown returns only after the manager and all published or unpublished children have exited. A stubborn child remains tracked, keeps the scanner stop fence set, raises shutdown failure, and blocks a new lifespan until a later lifecycle check confirms its exit.
- Scanner process API failures are exit-unknown, not exit-confirmed. `is_alive/terminate/join/kill` exceptions are logged while later best-effort steps continue; request I/O and response-deserialization exceptions use the same failure helper; scan, replenish rollback and shutdown retain every unconfirmed slot, set the stop fence and reject restart. Discovery cursor replacement retries transient Windows sharing violations within both the injected logical deadline and a monotonic wall-clock bound. The helper checks both budgets before every `Path.replace()`: expiry before the first attempt raises `TimeoutError`, while expiry after contention re-raises the last `PermissionError`, preventing a timed-out worker from beginning a late cursor publication. Cursor tests cover first-attempt expiry, retry-sleep exhaustion, frozen logical clocks and transient success. Remaining real-deadline and Supervisor contention tests use explicit barriers, retries and expanded observation budgets. Runtime release- and stop-failure tests share one entered/release/recovered barrier, durable-token wait, quiescing-owner wait, conditional shutdown and error-grouping helper. Every `finally` releases the test barrier, but unresolved ownership is a cleanup failure: no retry shutdown runs and no leader fence is manually released. Gateway engine disposal executes independently, and `BaseExceptionGroup` preserves body, ownership-cleanup and disposal failures together. Router tests use the same pytest-asyncio runner as repository/supervisor tests, release every barrier in `finally`, join request tasks, and stop the process-owned scanner at module boundaries. Each Router engine and Supervisor is registered with one async resource fixture at creation time; fixture teardown always attempts both Supervisor shutdown and database disposal, preserves a single original failure, and raises one grouped failure when both cleanup operations fail so neither cause is lost.
- The trusted `owner_user_id` is explicit through the complete Published `start_run()` lifecycle: owner effective config and model validation, Run/Thread SQL persistence, worker creation, host paths, and sandbox acquisition all execute inside the owner scope. Local/AIO providers bind cached thread entries to that owner and fail closed on conflict; deterministic AIO sandbox IDs include owner scope. Child Run workers retain the real owner ContextVars for their lifetime while the caller context is restored on success, failure, and cancellation, so middleware, uploads, outputs, and final attachment resolution stay in the same tenant.
- A Run-bound quota reservation cannot use ordinary release. Every exception or cancellation after `run_starter` succeeds has explicit started/detached semantics. Dispatcher cancellation cancels and joins the started Run before terminal settlement; cancellation RPC and worker join have independent short cleanup deadlines, and any unconfirmed cleanup leaves the reservation pending for durable recovery. `release_unstarted` is limited to failures before Run creation succeeds. `PatchedChatDeepSeek` conservatively counts the canonical message payload for compatible aliases that LangChain's `gpt-*`-only message counter rejects. `PublishedRunTokenLimitError` bypasses `LLMErrorHandlingMiddleware` so preflight/policy failures reach the Run worker and persist as `error`, never as a successful empty Published response.
- Gateway startup auto-applies Alembic through head `2026_07_30_widen_cred_ref`; the chain includes `2026_07_13_file_shares → 2026_07_12_published_agents → 2026_07_14_agent_channels → 2026_07_14_channel_mappings → 2026_07_17_channel_deletion_state → 2026_07_26_agent_ops_metrics` and the monotonic `agent_channels.health_revision` fence. Keep the existing file-sharing migration immediately before the Published Agent migrations so databases stamped at that historical revision remain upgradeable. When diagnosing, inspect the redacted `health`/`health_detail`, call the `test` route, verify the deployment key is mounted consistently, and look for ready/stop/runtime-loss log events.

M3 focused regression:

```bash
pytest tests/test_agent_channel_repo.py tests/test_agent_channels_router.py \
  tests/test_feishu_supervisor.py tests/test_feishu_event_dedup.py \
  tests/test_feishu_websocket_lifecycle.py tests/test_channel_mapping_store.py \
  tests/test_feishu_published_run_flow.py tests/test_channels.py tests/test_feishu_parser.py \
  tests/test_aio_sandbox.py tests/test_aio_sandbox_provider.py \
  tests/test_local_sandbox_provider_mounts.py \
  tests/test_user_context.py tests/test_gateway_services.py tests/test_secret_store.py \
  tests/test_user_model_capabilities_migration.py -q

REQUIRE_POSTGRES_TESTS=1 pytest tests/test_user_model_capabilities_migration.py -q
```

### Memory System (`packages/harness/deerflow/agents/memory/`)

**Components**:

- `updater.py` - LLM-based memory updates with fact extraction, whitespace-normalized fact deduplication (trims leading/trailing whitespace before comparing), and atomic file I/O
- `queue.py` - Debounced update queue (per-thread deduplication, configurable wait time); captures `user_id` at enqueue time so it survives the `threading.Timer` boundary
- `prompt.py` - Prompt templates for memory updates
- `storage.py` - File-based storage with per-user isolation; cache keyed by `(user_id, agent_name)` tuple

**Per-User Isolation**:

- Memory is stored per-user at `{base_dir}/users/{user_id}/memory.json`
- Per-agent per-user memory at `{base_dir}/users/{user_id}/agents/{agent_name}/memory.json`
- Database-backed custom-agent definitions are owner-scoped rows in the publishing control plane. Per-user `SOUL.md` + `config.yaml` under `{base_dir}/users/{user_id}/agents/{agent_name}/` remain the no-DB runtime format and, after a confirmed owner-scoped database miss, a read-only migration-window runtime fallback. Database/query failures do not fall back, and neither another user's files nor the shared legacy layout `{base_dir}/agents/{agent_name}/` is eligible while the database is enabled; the shared layout remains a no-DB compatibility fallback only
- `user_id` is resolved via `get_effective_user_id()` from `deerflow.runtime.user_context`
- In no-auth mode, `user_id` defaults to `"default"` (constant `DEFAULT_USER_ID`)
- Absolute `storage_path` in config opts out of per-user isolation
- **Migration**: Run `PYTHONPATH=. python scripts/migrate_user_isolation.py` to move legacy `memory.json`, `threads/`, and `agents/` into per-user layout. Supports `--dry-run` (preview changes) and `--user-id USER_ID` (assign unowned legacy data to a user, defaults to `default`).

**Data Structure** (stored in `{base_dir}/users/{user_id}/memory.json`):

- **User Context**: `workContext`, `personalContext`, `topOfMind` (1-3 sentence summaries)
- **History**: `recentMonths`, `earlierContext`, `longTermBackground`
- **Facts**: Discrete facts with `id`, `content`, `category` (preference/knowledge/context/behavior/goal), `confidence` (0-1), `createdAt`, `source`

**Workflow**:

1. `MemoryMiddleware` filters messages (user inputs + final AI responses), captures `user_id` via `get_effective_user_id()`, and queues conversation with the captured `user_id`
2. Queue debounces (30s default), batches updates, deduplicates per-thread
3. Background thread invokes LLM to extract context updates and facts, using the stored `user_id` (not the contextvar, which is unavailable on timer threads)
4. Applies updates atomically (temp file + rename) with cache invalidation, skipping duplicate fact content before append
5. Next interaction injects top 15 facts + context into `<memory>` tags in system prompt

Focused regression coverage for the updater lives in `backend/tests/test_memory_updater.py`.

**Configuration** (`config.yaml` → `memory`):

- `enabled` / `injection_enabled` - Master switches
- `storage_path` - Path to memory.json (absolute path opts out of per-user isolation)
- `debounce_seconds` - Wait time before processing (default: 30)
- `model_name` - LLM for updates (null = default model)
- `max_facts` / `fact_confidence_threshold` - Fact storage limits (100 / 0.7)
- `max_injection_tokens` - Token limit for prompt injection (2000)

### Reflection System (`packages/harness/deerflow/reflection/`)

- `resolve_variable(path)` - Import module and return variable (e.g., `module.path:variable_name`)
- `resolve_class(path, base_class)` - Import and validate class against base class

### Tracing System (`packages/harness/deerflow/tracing/`)

LangSmith and Langfuse are both supported. The wiring lives in two layers:

- `factory.py::build_tracing_callbacks()` — returns the LangChain `CallbackHandler` list for the providers currently enabled via env vars (`LANGSMITH_TRACING`, `LANGFUSE_TRACING`, etc.). The handlers are attached at the **graph invocation root** for in-graph runs (`make_lead_agent` and `DeerFlowClient.stream` both append them to `config["callbacks"]` before invoking the graph) so a single run produces one trace with all node / LLM / tool calls as child spans. Standalone callers — anything that invokes a model outside such a graph (e.g. `MemoryUpdater`) — keep `create_chat_model`'s default `attach_tracing=True`, which falls back to model-level callback attachment.
- `metadata.py::build_langfuse_trace_metadata()` — builds the Langfuse-reserved trace attributes for `RunnableConfig.metadata`. The Langfuse v4 `langchain.CallbackHandler` lifts these onto the root trace (see its `_parse_langfuse_trace_attributes`), but only when it sees `on_chain_start(parent_run_id=None)` — which is why the callbacks have to live at the graph root, not the model.

**Trace-attribute injection points**: both `runtime/runs/worker.py::run_agent` (gateway path) and `client.py::DeerFlowClient.stream` (embedded path) merge the metadata into `config["metadata"]` right before constructing the graph. Caller-supplied keys win via `setdefault`, so an external `session_id` override is preserved. Field mapping:

| Langfuse field        | Source                                                                    |
| --------------------- | ------------------------------------------------------------------------- |
| `langfuse_session_id` | LangGraph `thread_id`                                                     |
| `langfuse_user_id`    | `get_effective_user_id()` (`default` in no-auth)                          |
| `langfuse_trace_name` | `RunRecord.assistant_id` / client `agent_name` (defaults to `lead-agent`) |
| `langfuse_tags`       | `env:<DEER_FLOW_ENV>` + `model:<model_name>`                              |

Returns `{}` when Langfuse is not in the enabled providers — LangSmith-only deployments are unaffected. Set `DEER_FLOW_ENV` (or `ENVIRONMENT`) to tag traces by deployment environment. Tests live in `tests/test_tracing_factory.py`, `tests/test_tracing_metadata.py`, `tests/test_worker_langfuse_metadata.py`, and `tests/test_client_langfuse_metadata.py`.

### Config Schema

**`config.yaml`** key sections:

- `models[]` - LLM configs with `use` class path, `supports_thinking`, `supports_vision`, provider-specific fields
- vLLM reasoning models should use `deerflow.models.vllm_provider:VllmChatModel`; for Qwen-style parsers prefer `when_thinking_enabled.extra_body.chat_template_kwargs.enable_thinking`, and DeerFlow will also normalize the older `thinking` alias
- `tools[]` - Tool configs with `use` variable path and `group`
- `tool_groups[]` - Logical groupings for tools
- `sandbox.use` - Sandbox provider class path
- `skills.path` / `skills.container_path` - Host and container paths to skills directory
- `title` - Auto-title generation (enabled, max_words, max_chars, prompt_template)
- `summarization` - Context summarization (enabled, trigger conditions, keep policy)
- `subagents.enabled` - Master switch for subagent delegation
- `memory` - Memory system (enabled, storage_path, debounce_seconds, model_name, max_facts, fact_confidence_threshold, injection_enabled, max_injection_tokens)

**`extensions_config.json`**:

- `mcpServers` - Map of server name → config (enabled, type, command, args, env, url, headers, oauth, description)
- `skills` - Map of skill name → state (enabled)

Both can be modified at runtime via Gateway API endpoints or `DeerFlowClient` methods.

### Embedded Client (`packages/harness/deerflow/client.py`)

`DeerFlowClient` provides direct in-process access to all DeerFlow capabilities without HTTP services. All return types align with the Gateway API response schemas, so consumer code works identically in HTTP and embedded modes.

**Architecture**: Imports the same `deerflow` modules that Gateway API uses. Shares the same config files and data directories. No FastAPI dependency.

**Agent Conversation**:

- `chat(message, thread_id)` — synchronous, accumulates streaming deltas per message-id and returns the final AI text
- `stream(message, thread_id)` — subscribes to LangGraph `stream_mode=["values", "messages", "custom"]` and yields `StreamEvent`:
  - `"values"` — full state snapshot (title, messages, artifacts); AI text already delivered via `messages` mode is **not** re-synthesized here to avoid duplicate deliveries
  - `"messages-tuple"` — per-chunk update: for AI text this is a **delta** (concat per `id` to rebuild the full message); tool calls and tool results are emitted once each
  - `"custom"` — forwarded from `StreamWriter`
  - `"end"` — stream finished (carries cumulative `usage` counted once per message id)
- Agent created lazily via `create_agent()` + `_build_middlewares()`, same as `make_lead_agent`
- Supports `checkpointer` parameter for state persistence across turns
- `reset_agent()` forces agent recreation (e.g. after memory or skill changes)
- With a live database engine, custom-agent conversations require the async Gateway so their owner-scoped draft can be hydrated on the engine's event loop; the synchronous embedded client rejects them. The default agent remains available.
- See [docs/STREAMING.md](docs/STREAMING.md) for the full design: why Gateway and DeerFlowClient are parallel paths, LangGraph's `stream_mode` semantics, the per-id dedup invariants, and regression testing strategy

**Gateway Equivalent Methods** (replaces Gateway API):

| Category  | Methods                                                                                           | Return format                                                       |
| --------- | ------------------------------------------------------------------------------------------------- | ------------------------------------------------------------------- |
| Models    | `list_models()`, `get_model(name)`                                                                | `{"models": [...]}`, `{name, display_name, ...}`                    |
| MCP       | `get_mcp_config()`, `update_mcp_config(servers)`                                                  | `{"mcp_servers": {...}}`                                            |
| Skills    | `list_skills()`, `get_skill(name)`, `update_skill(name, enabled)`, `install_skill(path)`          | `{"skills": [...]}`                                                 |
| Memory    | `get_memory()`, `reload_memory()`, `get_memory_config()`, `get_memory_status()`                   | dict                                                                |
| Uploads   | `upload_files(thread_id, files)`, `list_uploads(thread_id)`, `delete_upload(thread_id, filename)` | `{"success": true, "files": [...]}`, `{"files": [...], "count": N}` |
| Artifacts | `get_artifact(thread_id, path)` → `(bytes, mime_type)`                                            | tuple                                                               |

**Key difference from Gateway**: Upload accepts local `Path` objects instead of HTTP `UploadFile`, rejects directory paths before copying, and reuses a single worker when document conversion must run inside an active event loop. Artifact returns `(bytes, mime_type)` instead of HTTP Response. The new Gateway-only thread cleanup route deletes `.deer-flow/threads/{thread_id}` after LangGraph thread deletion; there is no matching `DeerFlowClient` method yet. `update_mcp_config()` and `update_skill()` automatically invalidate the cached agent.

**Tests**: `tests/test_client.py` (77 unit tests including `TestGatewayConformance`), `tests/test_client_live.py` (live integration tests, requires config.yaml)

**Gateway Conformance Tests** (`TestGatewayConformance`): Validate that every dict-returning client method conforms to the corresponding Gateway Pydantic response model. Each test parses the client output through the Gateway model — if Gateway adds a required field that the client doesn't provide, Pydantic raises `ValidationError` and CI catches the drift. Covers: `ModelsListResponse`, `ModelResponse`, `SkillsListResponse`, `SkillResponse`, `SkillInstallResponse`, `McpConfigResponse`, `UploadResponse`, `MemoryConfigResponse`, `MemoryStatusResponse`.

## Development Workflow

### Test-Driven Development (TDD) — MANDATORY

**Every new feature or bug fix MUST be accompanied by unit tests. No exceptions.**

- Write tests in `backend/tests/` following the existing naming convention `test_<feature>.py`
- Run the full suite before and after your change: `make test`
- Tests must pass before a feature is considered complete
- For lightweight config/utility modules, prefer pure unit tests with no external dependencies
- If a module causes circular import issues in tests, add a `sys.modules` mock in `tests/conftest.py` (see existing example for `deerflow.subagents.executor`)

```bash
# Run all tests
make test

# Run a specific test file
PYTHONPATH=. uv run pytest tests/test_<feature>.py -v
```

### Running the Full Application

From the **project root** directory:

```bash
make dev
```

This starts all services and makes the application available at `http://localhost:2026`.

**All startup modes:**

|          | **Local Foreground**                         | **Local Daemon**                                             | **Docker Dev**                                      | **Docker Prod**                     |
| -------- | -------------------------------------------- | ------------------------------------------------------------ | --------------------------------------------------- | ----------------------------------- |
| **Dev**  | `./scripts/serve.sh --dev`<br/>`make dev`    | `./scripts/serve.sh --dev --daemon`<br/>`make dev-daemon`    | `./scripts/docker.sh start`<br/>`make docker-start` | —                                   |
| **Prod** | `./scripts/serve.sh --prod`<br/>`make start` | `./scripts/serve.sh --prod --daemon`<br/>`make start-daemon` | —                                                   | `./scripts/deploy.sh`<br/>`make up` |

**Docker Live**（CentOS 只拉代码 + bind-mount 重启，不强制重新 build）：
- 首次启动：`docker compose -p deer-flow-live -f docker/docker-compose-live.yaml up -d`
- 更新后重启：`docker compose -p deer-flow-live -f docker/docker-compose-live.yaml restart gateway frontend`

| Action      | Local                                       | Docker Dev                                        | Docker Prod                                |
| ----------- | ------------------------------------------- | ------------------------------------------------- | ------------------------------------------ |
| **Stop**    | `./scripts/serve.sh --stop`<br/>`make stop` | `./scripts/docker.sh stop`<br/>`make docker-stop` | `./scripts/deploy.sh down`<br/>`make down` |
| **Restart** | `./scripts/serve.sh --restart [flags]`      | `./scripts/docker.sh restart`                     | —                                          |

**Nginx routing**:

- `/api/langgraph/*` → Gateway embedded runtime (8001), rewritten to `/api/*`
- `/api/*` (other) → Gateway API (8001)
- `/` (non-API) → Frontend (3000)

### Running Backend Services Separately

From the **backend** directory:

```bash
# Gateway API
make gateway
```

Direct access (without nginx):

- Gateway: `http://localhost:8001`

### Frontend Configuration

The frontend uses environment variables to connect to backend services:

- `NEXT_PUBLIC_LANGGRAPH_BASE_URL` - Defaults to `/api/langgraph` (through nginx)
- `NEXT_PUBLIC_BACKEND_BASE_URL` - Defaults to empty string (through nginx)

When using `make dev` from root, the frontend automatically connects through nginx.

## Key Features

### File Upload

Multi-file upload with automatic document conversion:

- Endpoint: `POST /api/threads/{thread_id}/uploads`
- Supports: PDF, PPT, Excel, Word documents (converted via `markitdown`)
- Rejects directory inputs before copying so uploads stay all-or-nothing
- Reuses one conversion worker per request when called from an active event loop
- Files stored in thread-isolated directories
- Duplicate filenames in a single upload request are auto-renamed with `_N` suffixes so later files do not truncate earlier files
- Agent receives uploaded file list via `UploadsMiddleware`

See [docs/FILE_UPLOAD.md](docs/FILE_UPLOAD.md) for details.

### Plan Mode

TodoList middleware for complex multi-step tasks:

- Controlled via runtime config: `config.configurable.is_plan_mode = True`
- Provides `write_todos` tool for task tracking
- One task in_progress at a time, real-time updates

See [docs/plan_mode_usage.md](docs/plan_mode_usage.md) for details.

### Context Summarization

Automatic conversation summarization when approaching token limits:

- Configured in `config.yaml` under `summarization` key
- Trigger types: tokens, messages, or fraction of max input
- Keeps recent messages while summarizing older ones

See [docs/summarization.md](docs/summarization.md) for details.

### Vision Support

For models with `supports_vision: true`:

- `ViewImageMiddleware` processes images in conversation
- `view_image_tool` added to agent's toolset
- Images automatically converted to base64 and injected into state

## Code Style

- Uses `ruff` for linting and formatting
- Line length: 240 characters
- Python 3.12+ with type hints
- Double quotes, space indentation

## Documentation

See `docs/` directory for detailed documentation:

- [CONFIGURATION.md](docs/CONFIGURATION.md) - Configuration options
- [ARCHITECTURE.md](docs/ARCHITECTURE.md) - Architecture details
- [API.md](docs/API.md) - API reference
- [SETUP.md](docs/SETUP.md) - Setup guide
- [FILE_UPLOAD.md](docs/FILE_UPLOAD.md) - File upload feature
- [PATH_EXAMPLES.md](docs/PATH_EXAMPLES.md) - Path types and usage
- [summarization.md](docs/summarization.md) - Context summarization
- [plan_mode_usage.md](docs/plan_mode_usage.md) - Plan mode with TodoList
- [PUBLISHED_AGENTS.md](../docs/PUBLISHED_AGENTS.md) - Published-Agent deployment and operations
