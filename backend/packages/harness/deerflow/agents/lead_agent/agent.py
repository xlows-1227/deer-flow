"""Lead agent factory."""

# INVARIANT: tracing callback placement
# ======================================
#
# Tracing callbacks (Langfuse, LangSmith) are attached at the **graph
# invocation root** in :func:`_make_lead_agent` (see the
# ``build_tracing_callbacks()`` block that appends to ``config["callbacks"]``).
# Every ``create_chat_model(...)`` call inside this module — and inside any
# middleware reachable from this graph (e.g. ``TitleMiddleware``) — MUST pass
# ``attach_tracing=False``.
#
# Forgetting that flag emits duplicate spans (one rooted at the graph, one at
# the model) AND prevents the Langfuse handler's ``propagate_attributes``
# path from firing, so ``session_id`` / ``user_id`` never reach the trace.
# The four current sites are: bootstrap agent, default agent, summarization
# middleware, and the async path inside ``TitleMiddleware``. Any new in-graph
# ``create_chat_model`` call must add to this list and pass the flag.

import hashlib
import json
import logging
import os
from collections import OrderedDict
from collections.abc import Callable, Hashable, Sequence
from pathlib import Path
from threading import RLock
from typing import Any

from langchain.agents import AgentState, create_agent
from langchain.agents.middleware import AgentMiddleware
from langchain_core.runnables import RunnableConfig
from langgraph.runtime import Runtime  # noqa: F401  (used inside middleware class)

from deerflow.agents.lead_agent.prompt import apply_prompt_template
from deerflow.agents.memory.summarization_hook import memory_flush_hook
from deerflow.agents.middlewares.clarification_middleware import ClarificationMiddleware
from deerflow.agents.middlewares.loop_detection_middleware import LoopDetectionMiddleware
from deerflow.agents.middlewares.memory_middleware import MemoryMiddleware
from deerflow.agents.middlewares.request_budget_middleware import RequestBudgetMiddleware
from deerflow.agents.middlewares.safety_finish_reason_middleware import SafetyFinishReasonMiddleware
from deerflow.agents.middlewares.subagent_limit_middleware import SubagentLimitMiddleware
from deerflow.agents.middlewares.summarization_middleware import BeforeSummarizationHook, DeerFlowSummarizationMiddleware
from deerflow.agents.middlewares.title_middleware import TitleMiddleware
from deerflow.agents.middlewares.todo_middleware import TodoMiddleware
from deerflow.agents.middlewares.token_usage_middleware import TokenUsageMiddleware
from deerflow.agents.middlewares.tool_call_text_parser_middleware import (
    ToolCallTextParserMiddleware,
)
from deerflow.agents.middlewares.tool_error_handling_middleware import build_lead_runtime_middlewares
from deerflow.agents.middlewares.view_image_middleware import ViewImageMiddleware
from deerflow.agents.thread_state import ThreadState
from deerflow.config.agents_config import (
    SOUL_FILENAME,
    load_agent_config,
    resolve_agent_dir,
    validate_agent_name,
)
from deerflow.config.app_config import AppConfig, get_app_config
from deerflow.config.paths import get_paths
from deerflow.models import create_chat_model
from deerflow.skills.tool_policy import filter_tools_by_skill_allowed_tools, resolve_base_allowed_tools
from deerflow.skills.types import Skill
from deerflow.tracing import build_tracing_callbacks

logger = logging.getLogger(__name__)


def _read_agent_graph_cache_max_size() -> int:
    raw = os.environ.get("DEERFLOW_AGENT_GRAPH_CACHE_SIZE", "16")
    try:
        return max(0, int(raw))
    except ValueError:
        logger.warning("Invalid DEERFLOW_AGENT_GRAPH_CACHE_SIZE=%r; using 16", raw)
        return 16


_AGENT_GRAPH_CACHE_MAX_SIZE = _read_agent_graph_cache_max_size()
_AGENT_GRAPH_CACHE: OrderedDict[Hashable, object] = OrderedDict()
_AGENT_GRAPH_CACHE_LOCK = RLock()


def clear_agent_graph_cache() -> None:
    """Clear the in-process compiled agent graph cache."""
    with _AGENT_GRAPH_CACHE_LOCK:
        _AGENT_GRAPH_CACHE.clear()


def _fingerprint_value(value: Any) -> str:
    if hasattr(value, "model_dump"):
        value = value.model_dump(mode="json")
    payload = json.dumps(value, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _path_signature(path: Path) -> tuple[str, int | None, int | None]:
    try:
        stat = path.stat()
    except OSError:
        return (str(path), None, None)
    return (str(path), stat.st_mtime_ns, stat.st_size)


def _agent_files_signature(agent_name: str | None, *, user_id: str) -> tuple[object, ...]:
    if agent_name:
        agent_dir = resolve_agent_dir(agent_name, user_id=user_id)
        config_signature: object = _path_signature(agent_dir / "config.yaml")
    else:
        agent_dir = get_paths().base_dir
        config_signature = None

    return (
        user_id,
        config_signature,
        _path_signature(agent_dir / SOUL_FILENAME),
    )


def _skills_cache_signature(skills: Sequence[Skill]) -> tuple[tuple[object, ...], ...]:
    return tuple(
        (
            skill.name,
            skill.description,
            str(skill.category),
            skill.skill_path,
            tuple(skill.allowed_tools or ()),
            bool(skill.enabled),
            _path_signature(skill.skill_file),
        )
        for skill in sorted(skills, key=lambda item: item.name)
    )


def _tool_cache_signature(tools: Sequence[Any]) -> tuple[tuple[object, ...], ...]:
    signature: list[tuple[object, ...]] = []
    for tool in tools:
        if isinstance(tool, dict):
            name = tool.get("name") or tool.get("type")
            description = tool.get("description")
            module = None
            qualname = None
        else:
            name = getattr(tool, "name", None) or getattr(tool, "__name__", None) or tool.__class__.__name__
            description = getattr(tool, "description", None)
            module = getattr(tool, "__module__", tool.__class__.__module__)
            qualname = getattr(tool, "__qualname__", tool.__class__.__qualname__)
        signature.append((name, description, module, qualname))
    return tuple(signature)


def _agent_graph_cache_key_label(key: Hashable) -> str:
    return hashlib.sha256(repr(key).encode("utf-8")).hexdigest()[:12]


def _get_cached_agent_graph(key: Hashable, build: Callable[[], object]) -> object:
    if _AGENT_GRAPH_CACHE_MAX_SIZE <= 0:
        return build()

    label = _agent_graph_cache_key_label(key)
    with _AGENT_GRAPH_CACHE_LOCK:
        cached = _AGENT_GRAPH_CACHE.get(key)
        if cached is not None:
            _AGENT_GRAPH_CACHE.move_to_end(key)
            logger.info("Agent graph cache hit: %s", label)
            return cached

        logger.info("Agent graph cache miss: %s", label)
        graph = build()
        _AGENT_GRAPH_CACHE[key] = graph
        _AGENT_GRAPH_CACHE.move_to_end(key)

        while len(_AGENT_GRAPH_CACHE) > _AGENT_GRAPH_CACHE_MAX_SIZE:
            evicted_key, _ = _AGENT_GRAPH_CACHE.popitem(last=False)
            logger.debug("Agent graph cache evicted: %s", _agent_graph_cache_key_label(evicted_key))

        return graph


def _get_runtime_config(config: RunnableConfig) -> dict:
    """Merge legacy configurable options with LangGraph runtime context."""
    cfg = dict(config.get("configurable", {}) or {})
    context = config.get("context", {}) or {}
    if isinstance(context, dict):
        cfg.update(context)
    return cfg


def _resolve_model_name(requested_model_name: str | None = None, *, app_config: AppConfig | None = None) -> str:
    """Resolve a runtime model name safely, falling back to default if invalid. Returns None if no models are configured."""
    app_config = app_config or get_app_config()
    default_model_name = app_config.models[0].name if app_config.models else None
    if default_model_name is None:
        raise ValueError("No chat models are configured. Please configure at least one model in config.yaml.")

    if requested_model_name and app_config.get_model_config(requested_model_name):
        return requested_model_name

    if requested_model_name and requested_model_name != default_model_name:
        logger.warning(f"Model '{requested_model_name}' not found in config; fallback to default model '{default_model_name}'.")
    return default_model_name


def _create_summarization_middleware(*, app_config: AppConfig | None = None, memory_enabled: bool | None = None, model_name: str | None = None) -> DeerFlowSummarizationMiddleware | None:
    """Create and configure the summarization middleware from config."""
    resolved_app_config = app_config or get_app_config()
    config = resolved_app_config.summarization

    if not config.enabled:
        return None

    # Prepare trigger parameter
    trigger = None
    if config.trigger is not None:
        if isinstance(config.trigger, list):
            trigger = [t.to_tuple() for t in config.trigger]
        else:
            trigger = config.trigger.to_tuple()

    # Prepare keep parameter
    keep = config.keep.to_tuple()

    # Prepare model parameter.
    # Bind "middleware:summarize" tag so RunJournal identifies these LLM calls
    # as middleware rather than lead_agent (SummarizationMiddleware is a
    # LangChain built-in, so we tag the model at creation time).
    # attach_tracing=False because the graph-level RunnableConfig (set in
    # ``_make_lead_agent``) already carries tracing callbacks; binding them
    # again at the model level would emit duplicate spans and break
    # ``session_id`` / ``user_id`` propagation.
    #
    # Summarization follows the model the user selected for this thread (the
    # resolved runtime ``model_name``); the configured summarization model is
    # only a fallback for callers that do not have a thread selection.
    effective_model_name = model_name or config.model_name
    if effective_model_name:
        model = create_chat_model(name=effective_model_name, thinking_enabled=False, app_config=resolved_app_config, attach_tracing=False)
    else:
        model = create_chat_model(thinking_enabled=False, app_config=resolved_app_config, attach_tracing=False)
    model = model.with_config(tags=["middleware:summarize"])

    # Prepare kwargs
    kwargs = {
        "model": model,
        "trigger": trigger,
        "keep": keep,
    }

    if config.trim_tokens_to_summarize is not None:
        kwargs["trim_tokens_to_summarize"] = config.trim_tokens_to_summarize

    if config.summary_prompt is not None:
        kwargs["summary_prompt"] = config.summary_prompt

    hooks: list[BeforeSummarizationHook] = []
    if resolved_app_config.memory.enabled if memory_enabled is None else memory_enabled:
        hooks.append(memory_flush_hook)

    # The logic below relies on two assumptions holding true: this factory is
    # the sole entry point for DeerFlowSummarizationMiddleware, and the runtime
    # config is not expected to change after startup.
    skills_container_path = resolved_app_config.skills.container_path or "/mnt/skills"

    return DeerFlowSummarizationMiddleware(
        **kwargs,
        skills_container_path=skills_container_path,
        skill_file_read_tool_names=config.skill_file_read_tool_names,
        before_summarization=hooks,
        preserve_recent_skill_count=config.preserve_recent_skill_count,
        preserve_recent_skill_tokens=config.preserve_recent_skill_tokens,
        preserve_recent_skill_tokens_per_skill=config.preserve_recent_skill_tokens_per_skill,
    )


def _create_todo_list_middleware(is_plan_mode: bool) -> TodoMiddleware | None:
    """Create and configure the TodoList middleware.

    Args:
        is_plan_mode: Whether to enable plan mode with TodoList middleware.

    Returns:
        TodoMiddleware instance if plan mode is enabled, None otherwise.
    """
    if not is_plan_mode:
        return None

    # Custom prompts matching DeerFlow's style
    system_prompt = """
<todo_list_system>
You have access to the `write_todos` tool to help you manage and track complex multi-step objectives.

**CRITICAL RULES:**
- Mark todos as completed IMMEDIATELY after finishing each step - do NOT batch completions
- Keep EXACTLY ONE task as `in_progress` at any time (unless tasks can run in parallel)
- Update the todo list in REAL-TIME as you work - this gives users visibility into your progress
- DO NOT use this tool for simple tasks (< 3 steps) - just complete them directly

**When to Use:**
This tool is designed for complex objectives that require systematic tracking:
- Complex multi-step tasks requiring 3+ distinct steps
- Non-trivial tasks needing careful planning and execution
- User explicitly requests a todo list
- User provides multiple tasks (numbered or comma-separated list)
- The plan may need revisions based on intermediate results

**When NOT to Use:**
- Single, straightforward tasks
- Trivial tasks (< 3 steps)
- Purely conversational or informational requests
- Simple tool calls where the approach is obvious

**Best Practices:**
- Break down complex tasks into smaller, actionable steps
- Use clear, descriptive task names
- Remove tasks that become irrelevant
- Add new tasks discovered during implementation
- Don't be afraid to revise the todo list as you learn more

**Task Management:**
Writing todos takes time and tokens - use it when helpful for managing complex problems, not for simple requests.
</todo_list_system>
"""

    tool_description = """Use this tool to create and manage a structured task list for complex work sessions.

**IMPORTANT: Only use this tool for complex tasks (3+ steps). For simple requests, just do the work directly.**

## When to Use

Use this tool in these scenarios:
1. **Complex multi-step tasks**: When a task requires 3 or more distinct steps or actions
2. **Non-trivial tasks**: Tasks requiring careful planning or multiple operations
3. **User explicitly requests todo list**: When the user directly asks you to track tasks
4. **Multiple tasks**: When users provide a list of things to be done
5. **Dynamic planning**: When the plan may need updates based on intermediate results

## When NOT to Use

Skip this tool when:
1. The task is straightforward and takes less than 3 steps
2. The task is trivial and tracking provides no benefit
3. The task is purely conversational or informational
4. It's clear what needs to be done and you can just do it

## How to Use

1. **Starting a task**: Mark it as `in_progress` BEFORE beginning work
2. **Completing a task**: Mark it as `completed` IMMEDIATELY after finishing
3. **Updating the list**: Add new tasks, remove irrelevant ones, or update descriptions as needed
4. **Multiple updates**: You can make several updates at once (e.g., complete one task and start the next)

## Task States

- `pending`: Task not yet started
- `in_progress`: Currently working on (can have multiple if tasks run in parallel)
- `completed`: Task finished successfully

## Task Completion Requirements

**CRITICAL: Only mark a task as completed when you have FULLY accomplished it.**

Never mark a task as completed if:
- There are unresolved issues or errors
- Work is partial or incomplete
- You encountered blockers preventing completion
- You couldn't find necessary resources or dependencies
- Quality standards haven't been met

If blocked, keep the task as `in_progress` and create a new task describing what needs to be resolved.

## Best Practices

- Create specific, actionable items
- Break complex tasks into smaller, manageable steps
- Use clear, descriptive task names
- Update task status in real-time as you work
- Mark tasks complete IMMEDIATELY after finishing (don't batch completions)
- Remove tasks that are no longer relevant
- **IMPORTANT**: When you write the todo list, mark your first task(s) as `in_progress` immediately
- **IMPORTANT**: Unless all tasks are completed, always have at least one task `in_progress` to show progress

Being proactive with task management demonstrates thoroughness and ensures all requirements are completed successfully.

**Remember**: If you only need a few tool calls to complete a task and it's clear what to do, it's better to just do the task directly and NOT use this tool at all.
"""

    return TodoMiddleware(system_prompt=system_prompt, tool_description=tool_description)


# ThreadDataMiddleware must be before SandboxMiddleware to ensure thread_id is available
# UploadsMiddleware should be after ThreadDataMiddleware to access thread_id
# DanglingToolCallMiddleware patches missing ToolMessages before model sees the history
# SummarizationMiddleware should be early to reduce context before other processing
# TodoListMiddleware should be before ClarificationMiddleware to allow todo management
# TitleMiddleware generates title after first exchange
# MemoryMiddleware queues conversation for memory update (after TitleMiddleware)
# ViewImageMiddleware should be before ClarificationMiddleware to inject image details before LLM
# ToolErrorHandlingMiddleware should be before ClarificationMiddleware to convert tool exceptions to ToolMessages
# ClarificationMiddleware should be last to intercept clarification requests after model calls
def _build_middlewares(
    config: RunnableConfig,
    model_name: str | None,
    agent_name: str | None = None,
    custom_middlewares: list[AgentMiddleware] | None = None,
    *,
    app_config: AppConfig | None = None,
):
    """Build middleware chain based on runtime configuration.

    Args:
        config: Runtime configuration containing configurable options like is_plan_mode.
        agent_name: If provided, MemoryMiddleware will use per-agent memory storage.
        custom_middlewares: Optional list of custom middlewares to inject into the chain.

    Returns:
        List of middleware instances.
    """
    resolved_app_config = app_config or get_app_config()
    # Vision capability is resolved before building the runtime chain: the
    # image materialiser must sit *outside* LLMErrorHandlingMiddleware, which
    # otherwise drops ``file_path`` blocks before they become `data:` URIs.
    model_config = resolved_app_config.get_model_config(model_name) if model_name else None
    supports_vision = bool(getattr(model_config, "supports_vision", False)) if model_config is not None else False
    middlewares = build_lead_runtime_middlewares(
        app_config=resolved_app_config,
        lazy_init=True,
        include_file_path_images=supports_vision,
    )

    # Multimodal normalization MUST be the very first middleware to run before
    # any token-usage / tool-filtering middleware inspects messages, because
    # providers such as Kimi/Moonshot reject multimodal human messages that
    # contain an empty `{"type": "text", "text": ""}` block (even when a valid
    # image_url block follows it).  Normalizer lives in the runtime worker
    # module — see docstring there for full behaviour.
    #
    # The middleware is defined inline here to avoid a circular runtime import.
    class _MultimodalNormalizerMiddleware(AgentMiddleware[AgentState]):  # type: ignore[valid-type, misc]
        async def abefore_model(self, state: AgentState, runtime: Runtime) -> dict | None:  # type: ignore[override]
            import logging as _logging

            from deerflow.runtime.runs.worker import (
                _normalize_human_multimodal_content_for_provider,
            )

            _log = _logging.getLogger(__name__)
            messages = state.get("messages")
            if not isinstance(messages, (list, tuple)) or not messages:
                return None
            normalized = [
                _normalize_human_multimodal_content_for_provider(m) for m in messages
            ]
            changed = not all(
                a is b for a, b in zip(normalized, messages, strict=False)
            )
            if changed:
                # NOTE: we intentionally DO NOT return {"messages": normalized}.
                # The multimodal normalisation (incl. default-text injection
                # for media-only messages) is applied at the model wrapper
                # layer (see deerflow.models.factory) which creates fresh
                # copies via model_copy() and never mutates the checkpoint
                # state.  Returning the normalised list here would persist
                # the injected default prompts into the conversation
                # history, making them visible to the user in the UI.
                #
                # HOWEVER — the model wrapper layer's monkey-patching can
                # silently fail on some Pydantic v2 models.  As a safety
                # net, we ALSO inject default text here for media-only
                # messages.  We use model_copy() to avoid mutating the
                # checkpoint state — the injected text only lives for this
                # single model call.
                if changed:
                    _log.info(
                        "Multimodal normaliser injected default text at %s points for model call",
                        sum(1 for m in normalized if getattr(m, "__deerflow_normalized__", False)),
                    )
                    return {"messages": normalized}
                return None

            return None

    middlewares.insert(0, _MultimodalNormalizerMiddleware())

    # Always inject current date (and optionally memory) as <system-reminder> into the
    # first HumanMessage to keep the system prompt fully static for prefix-cache reuse.
    from deerflow.agents.middlewares.dynamic_context_middleware import DynamicContextMiddleware
    from deerflow.publishing.context import PublishedAgentContext

    cfg = _get_runtime_config(config)
    published_context = cfg.get("published_agent_context")
    is_published = isinstance(published_context, PublishedAgentContext)
    if is_published:
        middlewares.append(DynamicContextMiddleware(agent_name=agent_name, app_config=resolved_app_config, include_memory=False))
    else:
        middlewares.append(DynamicContextMiddleware(agent_name=agent_name, app_config=resolved_app_config))

    # Published Runs cannot invoke auxiliary/global models: the immutable
    # Release model and one Run token budget govern every model call.
    if not is_published:
        summarization_middleware = _create_summarization_middleware(app_config=resolved_app_config, model_name=model_name)
        if summarization_middleware is not None:
            middlewares.append(summarization_middleware)

    # Add TodoList middleware if plan mode is enabled
    is_plan_mode = False if is_published else cfg.get("is_plan_mode", False)
    todo_list_middleware = _create_todo_list_middleware(is_plan_mode)
    if todo_list_middleware is not None:
        middlewares.append(todo_list_middleware)

    token_usage_middleware = None
    if resolved_app_config.token_usage.enabled or is_published:
        max_tokens_per_run = int(published_context.effective_quota.max_tokens_per_run) if is_published else None
        token_usage_middleware = TokenUsageMiddleware(
            max_tokens_per_run=max_tokens_per_run,
            heuristic_scale=resolved_app_config.token_usage.heuristic_scale,
        )

    # Title generation is another model call and therefore disabled for
    # published Runs; public Conversation titles remain caller metadata.
    if not is_published:
        middlewares.append(TitleMiddleware(app_config=resolved_app_config))

    # Add MemoryMiddleware (after TitleMiddleware)
    if not is_published:
        middlewares.append(MemoryMiddleware(agent_name=agent_name, memory_config=resolved_app_config.memory))

    # Add ViewImageMiddleware only if the current model supports vision.
    # ``supports_vision`` is resolved at the top of this function so that
    # FilePathImageMiddleware can be registered ahead of the request-side
    # content filter (see build_lead_runtime_middlewares).
    if supports_vision:
        middlewares.append(ViewImageMiddleware())

    # Never let images silently reach a model without vision: either the model
    # really sees them, or the request carries an explicit capability notice.
    from deerflow.agents.middlewares.vision_capability_middleware import VisionCapabilityMiddleware

    middlewares.append(VisionCapabilityMiddleware(model_name=model_name, supports_vision=supports_vision))

    # Add DeferredToolFilterMiddleware to hide deferred tool schemas from model binding
    if resolved_app_config.tool_search.enabled:
        from deerflow.agents.middlewares.deferred_tool_filter_middleware import DeferredToolFilterMiddleware

        middlewares.append(DeferredToolFilterMiddleware())

    # Add SubagentLimitMiddleware to truncate excess parallel task calls
    subagent_enabled = False if is_published else cfg.get("subagent_enabled", False)
    if subagent_enabled:
        max_concurrent_subagents = cfg.get("max_concurrent_subagents", 3)
        middlewares.append(SubagentLimitMiddleware(max_concurrent=max_concurrent_subagents))

    # LoopDetectionMiddleware — detect and break repetitive tool call loops
    loop_detection_config = resolved_app_config.loop_detection
    if loop_detection_config.enabled:
        middlewares.append(LoopDetectionMiddleware.from_config(loop_detection_config))

    # Inject custom middlewares before ClarificationMiddleware
    if custom_middlewares:
        middlewares.extend(custom_middlewares)

    # SafetyFinishReasonMiddleware — suppress tool execution when the provider
    # safety-terminated the response. Registered after custom middlewares so
    # that LangChain's reverse-order after_model dispatch runs Safety first;
    # cleared tool_calls then flow through Loop/Subagent accounting without
    # firing extra alarms. See safety_finish_reason_middleware.py docstring.
    safety_config = resolved_app_config.safety_finish_reason
    if safety_config.enabled:
        middlewares.append(SafetyFinishReasonMiddleware.from_config(safety_config))

    # RequestBudgetMiddleware — replace the longest tool results with a head +
    # tail preview when the outbound request would exceed the provider limit.
    # Registered just before token accounting so both see the final request.
    request_budget_config = resolved_app_config.request_budget
    if request_budget_config.enabled:
        middlewares.append(RequestBudgetMiddleware.from_config(request_budget_config))

    # Keep token accounting/capping inside every request-rewriting middleware
    # (loop warnings, images, deferred tools, and custom middleware) so the
    # provider cap is derived from the final outbound request.
    if token_usage_middleware is not None:
        middlewares.append(token_usage_middleware)

    # ToolCallTextParserMiddleware — converts text-embedded tool calls (e.g.
    # from YUMC models) to standard tool_calls so downstream middlewares can
    # intercept them. Placed before ClarificationMiddleware so that
    # ask_clarification text calls are converted before clarification
    # interception.
    middlewares.append(ToolCallTextParserMiddleware())

    # ClarificationMiddleware should always be last
    middlewares.append(ClarificationMiddleware())

    return middlewares


def _available_skill_names(agent_config, is_bootstrap: bool) -> set[str] | None:
    if is_bootstrap:
        return {"bootstrap"}
    if agent_config and agent_config.skills is not None:
        return set(agent_config.skills)
    return None


def _resolve_available_skill_names(
    agent_config,
    is_bootstrap: bool,
    forced_skill: str | None,
    *,
    app_config: AppConfig,
    external_allowed_skills: list[str] | None = None,
    skill_grants: object = None,
) -> set[str] | None:
    """Resolve the skill names this run may use.

    The usable set is the caller's own enabled custom skills + enabled public
    skills ∪ the custom skills shared *to* the caller (``skill_grants``).
    ``skill_grants`` is a server-only snapshot injected by the Gateway; a
    client can never supply it.
    """
    from deerflow.skills.grants import parse_skill_grants

    grants = parse_skill_grants(skill_grants)
    available = _available_skill_names(agent_config, is_bootstrap)
    if external_allowed_skills is not None:
        external_allowed = set(external_allowed_skills)
        available = external_allowed if available is None else available & external_allowed
    if not forced_skill:
        return available
    if available is not None and forced_skill not in available:
        raise ValueError(f"Forced skill {forced_skill!r} is not allowed by the selected agent")
    enabled_names = {skill.name for skill in _load_enabled_skills_for_tool_policy(None, app_config=app_config, skill_grants=grants)}
    if forced_skill not in enabled_names:
        raise ValueError(_describe_unusable_forced_skill(forced_skill, app_config=app_config, grants=grants))
    return {forced_skill}


def _describe_unusable_forced_skill(forced_skill: str, *, app_config: AppConfig, grants: tuple[object, ...] = ()) -> str:
    """Explain why a forced skill is unusable (not found / no permission / disabled).

    The message is actionable and keeps the ``Forced skill ...`` prefix so the
    worker's friendly-error mapping (``_friendly_error_message``) can translate
    it for every path that bypasses the Gateway's 422 pre-check (scheduled
    tasks, IM channels, resumable runs).
    """
    from deerflow.runtime.user_context import get_effective_user_id
    from deerflow.skills.grants import SkillGrant, parse_skill_grants
    from deerflow.skills.storage import get_or_new_skill_storage
    from deerflow.skills.types import SKILL_MD_FILE

    granted_by_name = {grant.skill_name: grant for grant in parse_skill_grants(grants)}
    try:
        storage = get_or_new_skill_storage(app_config=app_config)
        skill_dir = storage.get_custom_skill_dir(forced_skill)
        if (skill_dir / SKILL_MD_FILE).exists():
            owner_user_id: str | None = None
            try:
                owner_user_id = storage.get_custom_skill_owner(forced_skill)
            except Exception:  # noqa: BLE001 - owner metadata is best effort
                logger.warning("Failed to read owner metadata for skill %s", forced_skill, exc_info=True)
            current_user_id = get_effective_user_id()
            grant: SkillGrant | None = granted_by_name.get(forced_skill)
            if owner_user_id and owner_user_id.lower() != current_user_id.lower() and grant is None:
                return (
                    f"Forced skill {forced_skill!r} is not available: it belongs to another user and has not been shared with you. "
                    "Ask the owner to share it, then retry."
                )
            return f"Forced skill {forced_skill!r} is not enabled. Enable it on the Skills page, then retry."
        elif storage.public_skill_exists(forced_skill):
            return f"Forced skill {forced_skill!r} is not enabled. Ask an administrator to enable it, then retry."
    except Exception:  # noqa: BLE001 - the diagnostic path must never mask the rejection
        logger.warning("Failed to classify unusable forced skill %s", forced_skill, exc_info=True)
    return f"Forced skill {forced_skill!r} is not available: it was not found. Check the name or create/install the skill, then retry."


def _load_enabled_skills_for_tool_policy(
    available_skills: set[str] | None,
    *,
    app_config: AppConfig,
    skill_grants: object = None,
) -> list[Skill]:
    try:
        from deerflow.agents.lead_agent.prompt import get_enabled_skills_for_config

        skills = get_enabled_skills_for_config(app_config, grants=skill_grants)
    except Exception:
        logger.exception("Failed to load skills for allowed-tools policy")
        raise

    if available_skills is None:
        return skills
    return [skill for skill in skills if skill.name in available_skills]


def make_lead_agent(config: RunnableConfig):
    """LangGraph graph factory; keep the signature compatible with LangGraph Server."""
    runtime_config = _get_runtime_config(config)
    runtime_app_config = runtime_config.get("app_config")
    return _make_lead_agent(config, app_config=runtime_app_config or get_app_config())


def _make_lead_agent(config: RunnableConfig, *, app_config: AppConfig):
    # Lazy import to avoid circular dependency
    from deerflow.tools import get_available_tools
    from deerflow.tools.builtins import setup_agent, update_agent

    cfg = _get_runtime_config(config)
    resolved_app_config = app_config

    from deerflow.publishing.context import PublishedAgentContext

    raw_published_context = cfg.get("published_agent_context")
    if raw_published_context is not None and not isinstance(raw_published_context, PublishedAgentContext):
        raise ValueError("published_agent_context must be a trusted PublishedAgentContext")
    published_context: PublishedAgentContext | None = raw_published_context
    is_published = published_context is not None

    thinking_enabled = False if is_published else cfg.get("thinking_enabled", True)
    reasoning_effort = cfg.get("reasoning_effort", None)
    requested_model_name: str | None = published_context.model_name if published_context is not None else (cfg.get("model_name") or cfg.get("model"))
    is_plan_mode = False if is_published else cfg.get("is_plan_mode", False)
    subagent_enabled = False if is_published else cfg.get("subagent_enabled", False)
    max_concurrent_subagents = cfg.get("max_concurrent_subagents", 3)
    is_bootstrap = False if is_published else cfg.get("is_bootstrap", False)
    agent_name = None if is_published else validate_agent_name(cfg.get("agent_name"))
    runtime_cache_key = cfg.get("__agent_graph_runtime_key")

    from deerflow.publishing.runtime_loader import (
        resolve_runtime_agent_config,
        resolve_runtime_agent_instructions,
    )

    if is_published:
        agent_config = None
    elif cfg.get("__agent_config_source") in {"database", "filesystem"}:
        agent_config = resolve_runtime_agent_config(
            cfg,
            agent_name=agent_name,
            is_bootstrap=is_bootstrap,
        )
    else:
        agent_config = load_agent_config(agent_name) if not is_bootstrap else None
    agent_instructions = published_context.instructions if published_context is not None else resolve_runtime_agent_instructions(cfg)
    forced_skill = cfg.get("skill_name")
    from deerflow.agents.lead_agent.prompt import _enabled_skills_state_fingerprint
    from deerflow.skills.grants import parse_skill_grants, skill_grants_signature

    # Server-injected snapshot of custom skills shared to the caller.  It is
    # part of the graph cache key because it changes the system prompt.
    skill_grants = () if is_published else parse_skill_grants(cfg.get("skill_grants"))
    available_skills = (
        set()
        if is_published
        else _resolve_available_skill_names(
            agent_config,
            is_bootstrap,
            forced_skill,
            app_config=resolved_app_config,
            external_allowed_skills=cfg.get("external_allowed_skills"),
            skill_grants=skill_grants,
        )
    )
    # Custom agent model from agent config (if any), or None to let _resolve_model_name pick the default
    agent_model_name = agent_config.model if agent_config and agent_config.model else None

    # Final model name resolution: request → agent config → global default, with fallback for unknown names
    if published_context is not None:
        if resolved_app_config.get_model_config(published_context.model_name) is None:
            raise ValueError(f"Published Agent model is unavailable: {published_context.model_name}")
        model_name = published_context.model_name
    else:
        model_name = _resolve_model_name(requested_model_name or agent_model_name, app_config=resolved_app_config)

    model_config = resolved_app_config.get_model_config(model_name)

    if model_config is None:
        raise ValueError("No chat model could be resolved. Please configure at least one model in config.yaml or provide a valid 'model_name'/'model' in the request.")
    if thinking_enabled and not model_config.supports_thinking:
        logger.warning(f"Thinking mode is enabled but model '{model_name}' does not support it; fallback to non-thinking mode.")
        thinking_enabled = False

    logger.info(
        "Create Agent(%s) -> thinking_enabled: %s, reasoning_effort: %s, model_name: %s, is_plan_mode: %s, subagent_enabled: %s, max_concurrent_subagents: %s",
        agent_name or "default",
        thinking_enabled,
        reasoning_effort,
        model_name,
        is_plan_mode,
        subagent_enabled,
        max_concurrent_subagents,
    )

    # Inject run metadata for LangSmith trace tagging
    if "metadata" not in config:
        config["metadata"] = {}

    config["metadata"].update(
        {
            "agent_name": agent_name or "default",
            "model_name": model_name or "default",
            "thinking_enabled": thinking_enabled,
            "reasoning_effort": reasoning_effort,
            "is_plan_mode": is_plan_mode,
            "subagent_enabled": subagent_enabled,
            "tool_groups": agent_config.tool_groups if agent_config else None,
            "available_skills": sorted(available_skills) if available_skills is not None else None,
            "published_agent_id": published_context.agent_id if published_context is not None else None,
            "published_release_id": published_context.release_id if published_context is not None else None,
        }
    )

    # Inject tracing callbacks at the graph invocation root so a single LangGraph
    # run produces one trace with all node / LLM / tool calls as child spans,
    # AND so the Langfuse handler sees ``on_chain_start(parent_run_id=None)`` and
    # actually propagates ``langfuse_session_id`` / ``langfuse_user_id`` from
    # ``config["metadata"]`` onto the trace. Without root-level attachment the
    # model is a nested observation and the handler strips ``langfuse_*`` keys.
    tracing_callbacks = build_tracing_callbacks()
    if tracing_callbacks:
        existing = config.get("callbacks") or []
        if not isinstance(existing, list):
            existing = list(existing)
        config["callbacks"] = [*existing, *tracing_callbacks]

    # ``allowed-tools`` only restricts the skill explicitly selected for this
    # turn. Without a selected skill the whitelist must not affect the chat.
    skills_for_tool_policy = (
        _load_enabled_skills_for_tool_policy(available_skills, app_config=resolved_app_config, skill_grants=skill_grants)
        if not is_published and forced_skill
        else []
    )
    skills_signature = _skills_cache_signature(skills_for_tool_policy)
    base_allowed_tools = resolve_base_allowed_tools(resolved_app_config)

    try:
        from deerflow.runtime.user_context import get_effective_user_id

        effective_user_id = get_effective_user_id()
    except Exception:
        effective_user_id = "default"

    base_cache_key = (
        "lead_agent",
        _fingerprint_value(resolved_app_config),
        _fingerprint_value(agent_config) if agent_config is not None else None,
        (
            "database",
            cfg.get("__agent_draft_revision"),
        )
        if cfg.get("__agent_config_source") == "database"
        else _agent_files_signature(agent_name, user_id=effective_user_id),
        agent_name or "default",
        model_name,
        bool(thinking_enabled),
        reasoning_effort,
        bool(is_plan_mode),
        bool(subagent_enabled),
        max_concurrent_subagents,
        bool(is_bootstrap),
        ("published", published_context.release_id, published_context.allowed_tool_names) if published_context is not None else None,
        tuple(agent_config.tool_groups or ()) if agent_config else None,
        tuple(sorted(available_skills)) if available_skills is not None else None,
        skill_grants_signature(skill_grants),
        _enabled_skills_state_fingerprint(),
        bool(getattr(model_config, "supports_vision", False)),
        skills_signature,
        tuple(sorted(base_allowed_tools)),
        runtime_cache_key,
        id(create_agent),
        id(create_chat_model),
        id(_build_middlewares),
        id(apply_prompt_template),
        id(get_available_tools),
        id(filter_tools_by_skill_allowed_tools),
    )

    if is_bootstrap:
        # Special bootstrap agent with minimal prompt for initial custom agent creation flow
        tools = get_available_tools(model_name=model_name, subagent_enabled=subagent_enabled, app_config=resolved_app_config) + [setup_agent]
        filtered_tools = filter_tools_by_skill_allowed_tools(tools, skills_for_tool_policy, base_allowed_tools=base_allowed_tools)
        cache_key = (
            *base_cache_key,
            _tool_cache_signature(filtered_tools),
        )
        return _get_cached_agent_graph(
            cache_key,
            lambda: create_agent(
                model=create_chat_model(name=model_name, thinking_enabled=thinking_enabled, reasoning_effort=reasoning_effort, app_config=resolved_app_config, attach_tracing=False),
                tools=filtered_tools,
                middleware=_build_middlewares(config, model_name=model_name, app_config=resolved_app_config),
                system_prompt=apply_prompt_template(
                    subagent_enabled=subagent_enabled,
                    max_concurrent_subagents=max_concurrent_subagents,
                    available_skills=set(["bootstrap"]),
                    app_config=resolved_app_config,
                    agent_instructions=agent_instructions,
                ),
                state_schema=ThreadState,
            ),
        )

    # Custom agents can update their own SOUL.md / config via update_agent.
    # The default agent (no agent_name) does not see this tool.
    extra_tools = [update_agent] if agent_name and not is_published else []
    # Default lead agent (unchanged behavior)
    if published_context is not None:
        tools = get_available_tools(
            model_name=model_name,
            groups=None,
            subagent_enabled=False,
            app_config=resolved_app_config,
            published_context=published_context,
        )
    else:
        tools = get_available_tools(
            model_name=model_name,
            groups=agent_config.tool_groups if agent_config else None,
            subagent_enabled=subagent_enabled,
            app_config=resolved_app_config,
        )
    filtered_tools = filter_tools_by_skill_allowed_tools(tools + extra_tools, skills_for_tool_policy, base_allowed_tools=base_allowed_tools)
    cache_key = (
        *base_cache_key,
        _tool_cache_signature(filtered_tools),
    )
    return _get_cached_agent_graph(
        cache_key,
        lambda: create_agent(
            model=create_chat_model(name=model_name, thinking_enabled=thinking_enabled, reasoning_effort=reasoning_effort, app_config=resolved_app_config, attach_tracing=False),
            tools=filtered_tools,
            middleware=_build_middlewares(config, model_name=model_name, agent_name=agent_name, app_config=resolved_app_config),
            system_prompt=apply_prompt_template(
                subagent_enabled=subagent_enabled,
                max_concurrent_subagents=max_concurrent_subagents,
                agent_name=agent_name,
                available_skills=available_skills,
                app_config=resolved_app_config,
                agent_instructions=agent_instructions,
                published=is_published,
                skill_grants=skill_grants,
            ),
            state_schema=ThreadState,
        ),
    )
