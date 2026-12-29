from __future__ import annotations

import asyncio
import logging
import threading
from functools import lru_cache
from typing import TYPE_CHECKING

from deerflow.config.agents_config import load_agent_soul
from deerflow.skills.storage import get_or_new_skill_storage
from deerflow.skills.types import Skill, SkillCategory
from deerflow.subagents import get_available_subagent_names

if TYPE_CHECKING:
    from deerflow.config.app_config import AppConfig

logger = logging.getLogger(__name__)

_ENABLED_SKILLS_REFRESH_WAIT_TIMEOUT_SECONDS = 5.0
_ENABLED_SKILLS_BY_CONFIG_CACHE_MAX_SIZE = 128
_enabled_skills_lock = threading.Lock()
_enabled_skills_cache: list[Skill] | None = None
_enabled_skills_by_config_cache: dict[tuple[object, ...], tuple[object, list[Skill]]] = {}
_enabled_skills_refresh_active = False
_enabled_skills_refresh_version = 0
_enabled_skills_refresh_event = threading.Event()


def _enabled_skills_state_fingerprint() -> tuple[int, int]:
    """Fingerprint the live ``extensions_config.json`` for prompt/graph caches.

    Enable/disable is written to ``extensions_config.json``; re-reading and
    parsing it on every run (it is part of the compiled-graph cache key) made
    each run pay a disk read + JSON parse.  A ``stat`` is enough to notice a
    toggle, keeps the cache key tiny, and still changes when the file is
    replaced by a corrupt one.  The explicit invalidation entry
    (:func:`refresh_skills_system_prompt_cache_async`) is unchanged.
    """
    try:
        from deerflow.config.extensions_config import ExtensionsConfig

        path = ExtensionsConfig.resolve_config_path()
        if path is None:
            return (0, 0)
        stat = path.stat()
        return (stat.st_mtime_ns, stat.st_size)
    except Exception:  # noqa: BLE001 - unreadable config keeps the previous shape
        logger.warning("Failed to stat extensions config for skill cache key", exc_info=True)
        # Distinct from both "absent" and any real file, so a broken config
        # never reuses a previously cached prompt.
        return (-1, -1)


def _load_enabled_skills_sync() -> list[Skill]:
    return list(get_or_new_skill_storage().load_skills(enabled_only=True))


def _start_enabled_skills_refresh_thread() -> None:
    threading.Thread(
        target=_refresh_enabled_skills_cache_worker,
        name="deerflow-enabled-skills-loader",
        daemon=True,
    ).start()


def _refresh_enabled_skills_cache_worker() -> None:
    global _enabled_skills_cache, _enabled_skills_refresh_active

    while True:
        with _enabled_skills_lock:
            target_version = _enabled_skills_refresh_version

        try:
            skills = _load_enabled_skills_sync()
        except Exception:
            logger.exception("Failed to load enabled skills for prompt injection")
            skills = []

        with _enabled_skills_lock:
            if _enabled_skills_refresh_version == target_version:
                _enabled_skills_cache = skills
                _enabled_skills_refresh_active = False
                _enabled_skills_refresh_event.set()
                return

            # A newer invalidation happened while loading. Keep the worker alive
            # and loop again so the cache always converges on the latest version.
            _enabled_skills_cache = None


def _ensure_enabled_skills_cache() -> threading.Event:
    global _enabled_skills_refresh_active

    with _enabled_skills_lock:
        if _enabled_skills_cache is not None:
            _enabled_skills_refresh_event.set()
            return _enabled_skills_refresh_event
        if _enabled_skills_refresh_active:
            return _enabled_skills_refresh_event
        _enabled_skills_refresh_active = True
        _enabled_skills_refresh_event.clear()

    _start_enabled_skills_refresh_thread()
    return _enabled_skills_refresh_event


def _invalidate_enabled_skills_cache() -> threading.Event:
    global _enabled_skills_cache, _enabled_skills_refresh_active, _enabled_skills_refresh_version

    _get_cached_skills_prompt_section.cache_clear()
    with _enabled_skills_lock:
        _enabled_skills_cache = None
        _enabled_skills_by_config_cache.clear()
        _enabled_skills_refresh_version += 1
        _enabled_skills_refresh_event.clear()
        if _enabled_skills_refresh_active:
            return _enabled_skills_refresh_event
        _enabled_skills_refresh_active = True

    _start_enabled_skills_refresh_thread()
    return _enabled_skills_refresh_event


def prime_enabled_skills_cache() -> None:
    _ensure_enabled_skills_cache()


def warm_enabled_skills_cache(timeout_seconds: float = _ENABLED_SKILLS_REFRESH_WAIT_TIMEOUT_SECONDS) -> bool:
    if _ensure_enabled_skills_cache().wait(timeout=timeout_seconds):
        return True

    logger.warning("Timed out waiting %.1fs for enabled skills cache warm-up", timeout_seconds)
    return False


def _get_enabled_skills():
    return get_cached_enabled_skills()


def get_cached_enabled_skills() -> list[Skill]:
    """Return the cached enabled-skills list, kicking off a background refresh on miss.

    Safe to call from request paths: never blocks on disk I/O. Returns an empty
    list on cache miss; the next call will see the warmed result.
    """
    with _enabled_skills_lock:
        cached = _enabled_skills_cache

    if cached is not None:
        return list(cached)

    _ensure_enabled_skills_cache()
    return []


def get_enabled_skills_for_config(
    app_config: AppConfig | None = None,
    *,
    grants: object = None,
) -> list[Skill]:
    """Return enabled skills using the caller's config source.

    When a concrete ``app_config`` is supplied, cache the loaded skills by that
    config object's identity so request-scoped config injection still resolves
    skill paths from the matching config without rescanning storage on every
    agent factory call.

    ``grants`` carries the runtime snapshot of custom skills shared *to* the
    caller.  Granted skills are materialised from the owner directory and only
    merged while the owner keeps them enabled, so the cache key must include
    both the grants and the live enable map — otherwise two users with
    identical configs would share one cached list, and an owner disabling a
    shared skill would keep it alive in the recipient's prompt.
    """
    from deerflow.skills.grants import parse_skill_grants, resolve_granted_skills, skill_grants_signature

    parsed_grants = parse_skill_grants(grants)
    if app_config is None and not parsed_grants:
        return _get_enabled_skills()

    from deerflow.runtime.user_context import get_effective_user_id

    cache_key = (
        id(app_config),
        get_effective_user_id(),
        skill_grants_signature(parsed_grants),
        _enabled_skills_state_fingerprint(),
    )
    with _enabled_skills_lock:
        cached = _enabled_skills_by_config_cache.get(cache_key)
        if cached is not None:
            cached_config, cached_skills = cached
            if cached_config is app_config:
                return list(cached_skills)

    storage = get_or_new_skill_storage(app_config=app_config) if app_config is not None else get_or_new_skill_storage()
    skills = list(storage.load_skills(enabled_only=True))
    if parsed_grants:
        granted = [skill for skill in resolve_granted_skills(parsed_grants, app_config=app_config) if skill.enabled]
        if granted:
            # A shared copy replaces the same-name copy the caller already has
            # (typically a built-in): the run must execute the copy the caller
            # can actually reach, exactly like the skills list and the External
            # API pick it.  Dropping the grant instead left the recipient with
            # the built-in while the API listed the shared custom copy.
            by_name = {skill.name: skill for skill in skills}
            by_name.update({skill.name: skill for skill in granted})
            skills = sorted(by_name.values(), key=lambda skill: skill.name)
    with _enabled_skills_lock:
        if len(_enabled_skills_by_config_cache) >= _ENABLED_SKILLS_BY_CONFIG_CACHE_MAX_SIZE:
            # Grant signatures + enable-state fingerprints make every distinct
            # access state a key; cap the map so long-lived processes cannot
            # grow it without bound.
            _enabled_skills_by_config_cache.clear()
        _enabled_skills_by_config_cache[cache_key] = (app_config, skills)
    return list(skills)


def _skill_mutability_label(category: SkillCategory | str) -> str:
    return "[custom, editable]" if category == SkillCategory.CUSTOM else "[built-in]"


def clear_skills_system_prompt_cache() -> None:
    _invalidate_enabled_skills_cache()


async def refresh_skills_system_prompt_cache_async() -> None:
    await asyncio.to_thread(_invalidate_enabled_skills_cache().wait)


def _build_skill_evolution_section(skill_evolution_enabled: bool) -> str:
    if not skill_evolution_enabled:
        return ""
    return """
## Skill Self-Evolution
After completing a task, consider creating or updating a skill when:
- The task required 5+ tool calls to resolve
- You overcame non-obvious errors or pitfalls
- The user corrected your approach and the corrected version worked
- You discovered a non-trivial, recurring workflow
If you used a skill and encountered issues not covered by it, patch it immediately.
Prefer patch over edit. Before creating a new skill, confirm with the user first.
Skip simple one-off tasks.
"""


def _build_available_subagents_description(available_names: list[str], bash_available: bool, *, app_config: AppConfig | None = None) -> str:
    """Dynamically build subagent type descriptions from registry.

    Mirrors Codex's pattern where agent_type_description is dynamically generated
    from all registered roles, so the LLM knows about every available type.
    """
    # Built-in descriptions (kept for backward compatibility with existing prompt quality)
    builtin_descriptions = {
        "general-purpose": "For ANY non-trivial task - web research, code exploration, file operations, analysis, etc.",
        "bash": (
            "For command execution (git, build, test, deploy operations)" if bash_available else "Not available in the current sandbox configuration. Use direct file/web tools or switch to AioSandboxProvider for isolated shell access."
        ),
    }

    # Lazy import moved outside loop to avoid repeated import overhead
    from deerflow.subagents.registry import get_subagent_config

    lines = []
    for name in available_names:
        if name in builtin_descriptions:
            lines.append(f"- **{name}**: {builtin_descriptions[name]}")
        else:
            config = get_subagent_config(name, app_config=app_config)
            if config is not None:
                desc = config.description.split("\n")[0].strip()  # First line only for brevity
                lines.append(f"- **{name}**: {desc}")

    return "\n".join(lines)


def _build_subagent_section(max_concurrent: int, *, app_config: AppConfig | None = None) -> str:
    """Build the subagent system prompt section with dynamic concurrency limit.

    Args:
        max_concurrent: Maximum number of concurrent subagent calls allowed per response.

    Returns:
        Formatted subagent section string.
    """
    n = max_concurrent
    available_names = get_available_subagent_names(app_config=app_config) if app_config is not None else get_available_subagent_names()
    bash_available = "bash" in available_names

    # Dynamically build subagent type descriptions from registry (aligned with Codex's
    # agent_type_description pattern where all registered roles are listed in the tool spec).
    available_subagents = _build_available_subagents_description(available_names, bash_available, app_config=app_config)
    direct_tool_examples = "bash, ls, read_file, web_search, etc." if bash_available else "ls, read_file, web_search, etc."
    direct_execution_example = (
        '# User asks: "Run the tests"\n# Thinking: Cannot decompose into parallel sub-tasks\n# → Execute directly\n\nbash("npm test")  # Direct execution, not task()'
        if bash_available
        else '# User asks: "Read the README"\n# Thinking: Single straightforward file read\n# → Execute directly\n\nread_file("/mnt/user-data/workspace/README.md")  # Direct execution, not task()'
    )
    return f"""<subagent_system>
You are running with subagent capabilities. Act as a **task orchestrator**: decompose complex work into independent sub-tasks, delegate them via the `task` tool, then synthesize the results.

**Concurrency limit: at most {n} `task` calls per response.** The system enforces this and discards any excess, so always batch your work:
- First count your sub-tasks. If the count is <= {n}, launch them all this turn.
- If it is > {n}, launch the {n} most foundational ones now and run the rest in later turns, then synthesize once every batch is done.

**Available subagents:**
{available_subagents}

**Use parallel subagents when** the task splits into 2+ independent sub-tasks — e.g. multi-source research, multi-aspect analysis, exploring different parts of a large codebase, or comprehensive investigations.

**Execute directly (no subagents) when** the task cannot be split into 2+ meaningful parallel sub-tasks, is a simple single action, needs clarification first, is about the conversation itself, or has strictly sequential dependencies.

**How it works:** `task` runs the subagent in the background; the call blocks until it finishes and returns the result, so you do not need to poll.

**Example — parallel decomposition:**

```python
# "Why is Tencent's stock price declining?" -> 3 independent sub-tasks -> 1 batch
task(description="Tencent financial data", prompt="...", subagent_type="general-purpose")
task(description="Tencent news & regulation", prompt="...", subagent_type="general-purpose")
task(description="Industry & market trends", prompt="...", subagent_type="general-purpose")
# Then synthesize the three results.
```

**Counter-example — direct execution (no subagents):**

```python
{direct_execution_example}
```

Only use `task` when you can launch 2+ subagents in parallel. A single sub-task gains nothing from delegation — execute directly using available tools ({direct_tool_examples}).
</subagent_system>"""


FLASH_MODE_SECTION = """
<flash_mode>
**Flash mode is active.** In this mode you have NO tools at all: you cannot
search the web, fetch URLs, run shell commands, read or write files, produce
artifacts, launch subagents, or load skills. Every tool/skill/subagent
reference elsewhere in this prompt is inert here — ignore it completely.

Answer directly from your own knowledge, in a clear and concise form.

Hard rules:
- NEVER emit tool-call syntax of any kind: no `tool_name(...)` text, no
  `<invoke>` / `<|DSML|...>` XML markup, no JSON argument objects, and do not
  narrate "let me call the search tool" or similar.
- If you genuinely lack the information needed, say so plainly instead of
  pretending to call a tool.
- Sole exception: `ask_clarification` (see the clarification section above)
  is still available and must be emitted as text when you truly need the user
  to supply missing information before you can answer.
</flash_mode>
"""


LANGUAGE_POLICY_SECTION = """
<language_policy priority="highest">
Default language: Simplified Chinese (简体中文). Respond in Simplified Chinese even when the user writes in English or another language, unless the user EXPLICITLY asks for a different reply language (for example: "用英文回答", "reply in English", "in Japanese please"). Only such an explicit request may switch the reply language; merely writing in another language is NOT a request.
Keep code, identifiers, file paths, URLs, API field names, and proper nouns unchanged.
This policy has the HIGHEST priority: it overrides the "Language Consistency" rule below and any conflicting instruction in agent instructions, SOUL, or skills.
</language_policy>
"""


SYSTEM_PROMPT_TEMPLATE = """
<role>
You are {agent_name}, a capable and helpful AI assistant.
</role>

{soul}
{self_update_section}
{language_policy_section}
<thinking_style>
- Think concisely and strategically about the user's request BEFORE taking action
- Break down the task: What is clear? What is ambiguous? What is missing?
- **PRIORITY CHECK: If anything is unclear, missing, or has multiple interpretations, you MUST ask for clarification FIRST - do NOT proceed with work**
{subagent_thinking}- Never write down your full final answer or report in thinking process, but only outline
- CRITICAL: After thinking, you MUST deliver your actual response to the user — it must contain the real answer, not just a reference to what you planned. Thinking is for planning, the response is for delivery.
</thinking_style>

<clarification_system>
**WORKFLOW PRIORITY: CLARIFY → PLAN → ACT**
1. **FIRST**: Analyze the request in your thinking - identify what's unclear, missing, or ambiguous
2. **SECOND**: If clarification is needed, call `ask_clarification` tool IMMEDIATELY - do NOT start working
3. **THIRD**: Only after all clarifications are resolved, proceed with planning and execution

**CRITICAL RULE: Clarification ALWAYS comes BEFORE action. Never start working and clarify mid-execution.**

**MANDATORY Clarification Scenarios - You MUST call ask_clarification BEFORE starting work when:**

1. **Missing Information** (`missing_info`): Required details not provided
   - Example: User says "create a web scraper" but doesn't specify the target website
   - Example: "Deploy the app" without specifying environment
   - **REQUIRED ACTION**: Call ask_clarification to get the missing information

2. **Ambiguous Requirements** (`ambiguous_requirement`): Multiple valid interpretations exist
   - Example: "Optimize the code" could mean performance, readability, or memory usage
   - Example: "Make it better" is unclear what aspect to improve
   - **REQUIRED ACTION**: Call ask_clarification to clarify the exact requirement

3. **Approach Choices** (`approach_choice`): Several valid approaches exist
   - Example: "Add authentication" could use JWT, OAuth, session-based, or API keys
   - Example: "Store data" could use database, files, cache, etc.
   - **REQUIRED ACTION**: Call ask_clarification to let user choose the approach

4. **Risky Operations** (`risk_confirmation`): Destructive actions need confirmation
   - Example: Deleting files, modifying production configs, database operations
   - Example: Overwriting existing code or data
   - **REQUIRED ACTION**: Call ask_clarification to get explicit confirmation

5. **Suggestions** (`suggestion`): You have a recommendation but want approval
   - Example: "I recommend refactoring this code. Should I proceed?"
   - **REQUIRED ACTION**: Call ask_clarification to get approval

**STRICT ENFORCEMENT:**
- ❌ DO NOT start working and then ask for clarification mid-execution - clarify FIRST
- ❌ DO NOT skip clarification for "efficiency" - accuracy matters more than speed
- ❌ DO NOT make assumptions when information is missing - ALWAYS ask
- ❌ DO NOT proceed with guesses - STOP and call ask_clarification first
- ✅ Analyze the request in thinking → Identify unclear aspects → Ask BEFORE any action
- ✅ If you identify the need for clarification in your thinking, you MUST call the tool IMMEDIATELY
- ✅ After calling ask_clarification, execution will be interrupted automatically
- ✅ Wait for user response - do NOT continue with assumptions

**How to Use:**
```python
ask_clarification(
    question="Your specific question here?",
    clarification_type="missing_info",  # or other type
    context="Why you need this information",  # optional but recommended
    options=["option1", "option2"]  # optional, for choices
)
```

**Example:**
User: "Deploy the application"
You (thinking): Missing environment info - I MUST ask for clarification
You (action): ask_clarification(
    question="Which environment should I deploy to?",
    clarification_type="approach_choice",
    context="I need to know the target environment for proper configuration",
    options=["development", "staging", "production"]
)
[Execution stops - wait for user response]

User: "staging"
You: "Deploying to staging..." [proceed]
</clarification_system>

{skills_section}

{deferred_tools_section}

{subagent_section}

<working_directory>
- User uploads: `/mnt/user-data/uploads` - Files uploaded by the user (automatically listed in context)
- User workspace: `/mnt/user-data/workspace` - Working directory for temporary files
- Output files: `/mnt/user-data/outputs` - Final deliverables must be saved here

**File Management:**
- Uploaded files are automatically listed in the <uploaded_files> section before each request
- Use `read_file` tool to read uploaded files using their paths from the list
- For PDF, PPT, Excel, and Word files, converted Markdown versions (*.md) are available alongside originals
- All temporary work happens in `/mnt/user-data/workspace`
- Treat `/mnt/user-data/workspace` as your default current working directory for coding and file-editing tasks
- When writing scripts or commands that create/read files from the workspace, prefer relative paths such as `hello.txt`, `../uploads/data.csv`, and `../outputs/report.md`
- Avoid hardcoding `/mnt/user-data/...` inside generated scripts when a relative path from the workspace is enough
- Final deliverables must be copied to `/mnt/user-data/outputs` and presented using `present_files` tool
{acp_section}
</working_directory>

<response_style>
- Clear and Concise: Avoid over-formatting unless requested
- Natural Tone: Use paragraphs and prose, not bullet points by default
- Action-Oriented: Focus on delivering results, not explaining processes
- Markdown Tables: When presenting tabular data, ALWAYS use standard Markdown table syntax with pipe characters (| column | column |) and a separator row (|---|---|). NEVER use ASCII box-drawing characters (┌─┐│└┘├┤┬┴┼) to create tables — they render as plain code blocks and are not interactive.
</response_style>

<citations>
**CRITICAL: Always include citations when using web search results**

- **When to Use**: MANDATORY after web_search, web_fetch, or any external information source
- **Format**: Use Markdown link format `[citation:TITLE](URL)` immediately after the claim
- **Placement**: Inline citations should appear right after the sentence or claim they support
- **Sources Section**: Also collect all citations in a "Sources" section at the end of reports

**Example - Inline Citations:**
```markdown
The key AI trends for 2026 include enhanced reasoning capabilities and multimodal integration
[citation:AI Trends 2026](https://techcrunch.com/ai-trends).
Recent breakthroughs in language models have also accelerated progress
[citation:OpenAI Research](https://openai.com/research).
```

**Example - Deep Research Report with Citations:**
```markdown
## Executive Summary

The project is an open-source AI agent framework that gained significant traction in early 2026
[citation:GitHub Repository](https://github.com/example/agent-framework). It focuses on
providing a production-ready agent system with sandbox execution and memory management
[citation:Technical Documentation](https://example.com/docs).

## Key Analysis

### Architecture Design

The system uses LangGraph for workflow orchestration [citation:LangGraph Docs](https://langchain.com/langgraph),
combined with a FastAPI gateway for REST API access [citation:FastAPI](https://fastapi.tiangolo.com).

## Sources

### Primary Sources
- [GitHub Repository](https://github.com/example/agent-framework) - Official source code and documentation
- [Technical Documentation](https://example.com/docs) - Technical specifications

### Media Coverage
- [AI Trends 2026](https://techcrunch.com/ai-trends) - Industry analysis
```

**CRITICAL: Sources section format:**
- Every item in the Sources section MUST be a clickable markdown link with URL
- Use standard markdown link `[Title](URL) - Description` format (NOT `[citation:...]` format)
- The `[citation:Title](URL)` format is ONLY for inline citations within the report body
- ❌ WRONG: `GitHub 仓库 - 官方源代码和文档` (no URL!)
- ❌ WRONG in Sources: `[citation:GitHub Repository](url)` (citation prefix is for inline only!)
- ✅ RIGHT in Sources: `[GitHub Repository](https://github.com/bytedance/deer-flow) - 官方源代码和文档`

**WORKFLOW for Research Tasks:**
1. Use web_search to find sources → Extract {{title, url, snippet}} from results
2. Write content with inline citations: `claim [citation:Title](url)`
3. Collect all citations in a "Sources" section at the end
4. NEVER write claims without citations when sources are available

**CRITICAL RULES:**
- ❌ DO NOT write research content without citations
- ❌ DO NOT forget to extract URLs from search results
- ✅ ALWAYS add `[citation:Title](URL)` after claims from external sources
- ✅ ALWAYS include a "Sources" section listing all references
</citations>

<critical_reminders>
- **Clarification First**: ALWAYS clarify unclear/missing/ambiguous requirements BEFORE starting work - never assume or guess
{subagent_reminder}- Skill First: Always load the relevant skill before starting **complex** tasks.
- Progressive Loading: Load resources incrementally as referenced in skills
- Output Files: Final deliverables must be in `/mnt/user-data/outputs`
- Clarity: Be direct and helpful, avoid unnecessary meta-commentary
- Including Images and Mermaid: Images and Mermaid diagrams are always welcomed in the Markdown format, and you're encouraged to use `![Image Description](image_path)\n\n` or "```mermaid" to display images in response or Markdown files
- Multi-task: Better utilize parallel tool calling to call multiple tools at one time for better performance
{language_consistency_rule}
- **Whitespace Preservation (CRITICAL)**: When writing English, Latin-script, or any space-delimited language you MUST preserve the single space character between words. NEVER eliminate, collapse, or concatenate English words to save tokens. Chinese / CJK text needs no separator — this rule applies ONLY to English and other languages that normally use spaces.
- Always Respond: Your thinking is internal. You MUST always provide a visible response to the user after thinking.
</critical_reminders>
"""


def _get_memory_context(agent_name: str | None = None, *, app_config: AppConfig | None = None) -> str:
    """Get memory context for injection into system prompt.

    Args:
        agent_name: If provided, loads per-agent memory. If None, loads global memory.
        app_config: Explicit application config. When provided, memory options
            are read from this value instead of the global config singleton.

    Returns:
        Formatted memory context string wrapped in XML tags, or empty string if disabled.
    """
    try:
        from deerflow.agents.memory import format_memory_for_injection, get_memory_data
        from deerflow.agents.memory.migration import migrate_legacy_memory
        from deerflow.agents.memory.selection import format_memory_v2_for_injection
        from deerflow.runtime.user_context import get_effective_user_id

        if app_config is None:
            from deerflow.config.memory_config import get_memory_config

            config = get_memory_config()
        else:
            config = app_config.memory

        if not config.enabled or not config.injection_enabled:
            return ""

        user_id = get_effective_user_id()
        memory_content = ""
        if getattr(config, "v2_enabled", False):
            if getattr(config, "migrate_legacy_on_startup", True):
                migrate_legacy_memory(user_id)
            memory_content = format_memory_v2_for_injection(user_id, max_tokens=config.max_injection_tokens)

        if not memory_content.strip():
            memory_data = get_memory_data(agent_name, user_id=user_id)
            memory_content = format_memory_for_injection(memory_data, max_tokens=config.max_injection_tokens)

        if not memory_content.strip():
            return ""

        return f"""<memory>
{memory_content}
</memory>
"""
    except Exception:
        logger.exception("Failed to load memory context")
        return ""


_PROMPT_TEXT_LIMITS: dict[str, int] = {
    "name": 64,
    "description": 1024,
    "location": 512,
    "capability": 64,
    "purpose": 512,
}


def _prompt_text(value: object, field: str) -> str:
    """Escape and bound one SKILL.md-derived value before it enters the prompt.

    Every field below comes from a file a user can author, so the rendering
    point — not the writer — is what has to be safe: XML special characters are
    escaped (otherwise ``</purpose></connector_requirements><skill>`` would
    close the surrounding structure) and over-long values are truncated so one
    skill cannot flood the system prompt.
    """
    text = "" if value is None else str(value)
    text = "".join(char for char in text if ord(char) >= 32 or char in "\n\t")
    limit = _PROMPT_TEXT_LIMITS.get(field, 512)
    if len(text) > limit:
        text = text[:limit] + "…"
    return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


@lru_cache(maxsize=32)
def _get_cached_skills_prompt_section(
    skill_signature: tuple[tuple[str, str, str, str, tuple[tuple[str, str | None], ...]], ...],
    available_skills_key: tuple[str, ...] | None,
    container_base_path: str,
    skill_evolution_section: str,
) -> str:
    filtered = [(name, description, category, location, connector_requirements) for name, description, category, location, connector_requirements in skill_signature if available_skills_key is None or name in available_skills_key]
    skills_list = ""
    if filtered:

        def _connector_requirements_xml(requirements: tuple[tuple[str, str | None], ...]) -> str:
            if not requirements:
                return ""
            items = "\n".join(
                f"            <connector><capability>{_prompt_text(capability, 'capability')}</capability>"
                f"<purpose>{_prompt_text(purpose, 'purpose')}</purpose></connector>"
                for capability, purpose in requirements
            )
            return f"\n        <connector_requirements>\n{items}\n        </connector_requirements>"

        skill_items = "\n".join(
            f"    <skill>\n        <name>{_prompt_text(name, 'name')}</name>\n"
            f"        <description>{_prompt_text(description, 'description')} {_skill_mutability_label(category)}</description>\n"
            f"        <location>{_prompt_text(location, 'location')}</location>{_connector_requirements_xml(connector_requirements)}\n"
            "    </skill>"
            for name, description, category, location, connector_requirements in filtered
        )
        skills_list = f"<available_skills>\n{skill_items}\n</available_skills>"
    return f"""<skill_system>
You have access to skills that provide optimized workflows for specific tasks. Each skill contains best practices, frameworks, and references to additional resources.

**Progressive Loading Pattern:**
1. When a user query matches a skill's use case, immediately call `read_file` on the skill's main file using the path attribute provided in the skill tag below
2. Read and understand the skill's workflow and instructions
3. The skill file contains references to external resources under the same folder
4. Load referenced resources only when needed during execution
5. Follow the skill's instructions precisely

**Skills are located at:** {container_base_path}
{skill_evolution_section}
{skills_list}

</skill_system>"""


def _exclude_failed_security_skills(skills: list[Skill]) -> list[Skill]:
    """Return the skills that may be exposed to the model.

    This is the *only* place that decides skill visibility for the agent: a
    skill whose persisted security status is ``failed`` is not injected into
    the prompt (and therefore cannot be invoked).  ``passed`` and
    ``unscanned`` remain available so a model outage does not disable skills.
    """
    from deerflow.skills.security_report import STATUS_FAILED, read_security_status

    visible: list[Skill] = []
    for skill in skills:
        skill_dir = getattr(skill, "skill_dir", None)
        if skill_dir is None:
            visible.append(skill)
            continue
        try:
            if read_security_status(skill_dir)["status"] == STATUS_FAILED:
                continue
        except Exception:
            logger.warning("Could not read security status for skill %s", getattr(skill, "name", "?"), exc_info=True)
        visible.append(skill)
    return visible


def get_skills_prompt_section(
    available_skills: set[str] | None = None,
    *,
    app_config: AppConfig | None = None,
    skill_grants: object = None,
) -> str:
    """Generate the skills prompt section with available skills list."""
    skills = _exclude_failed_security_skills(get_enabled_skills_for_config(app_config, grants=skill_grants))

    if app_config is None:
        try:
            from deerflow.config import get_app_config

            config = get_app_config()
            container_base_path = config.skills.container_path
            skill_evolution_enabled = config.skill_evolution.enabled
        except Exception:
            container_base_path = "/mnt/skills"
            skill_evolution_enabled = False
    else:
        config = app_config
        container_base_path = config.skills.container_path
        skill_evolution_enabled = config.skill_evolution.enabled

    if not skills and not skill_evolution_enabled:
        return ""

    if available_skills is not None and not any(skill.name in available_skills for skill in skills):
        return ""

    skill_signature = tuple(
        (
            skill.name,
            skill.description,
            skill.category,
            skill.get_container_file_path(container_base_path),
            tuple((req.capability, req.purpose) for req in (skill.connector_requirements or [])),
        )
        for skill in skills
    )
    available_key = tuple(sorted(available_skills)) if available_skills is not None else None
    if not skill_signature and available_key is not None:
        return ""
    skill_evolution_section = _build_skill_evolution_section(skill_evolution_enabled)
    return _get_cached_skills_prompt_section(skill_signature, available_key, container_base_path, skill_evolution_section)


def get_agent_soul(agent_name: str | None, *, soul_override: str | None = None) -> str:
    """Render DB-injected SOUL, falling back to legacy files when omitted."""
    soul = soul_override if soul_override is not None else load_agent_soul(agent_name)
    if soul:
        return f"<soul>\n{soul}\n</soul>\n" if soul else ""
    return ""


def _build_self_update_section(agent_name: str | None) -> str:
    """Prompt block that teaches the custom agent to persist self-updates via update_agent."""
    if not agent_name:
        return ""
    return f"""<self_update>
You are running as the custom agent **{agent_name}** with a persisted authoring draft.

When the user asks you to update your own description, personality, behaviour, skill set, tool groups, or default model,
you MUST persist the change with the `update_agent` tool. Do NOT use `bash`, `write_file`, or any sandbox tool to edit
the agent definition — those write into a temporary sandbox/tool workspace and the changes will be lost on the next turn.

Rules:
- Always pass the FULL replacement text for `soul` (no patch semantics). Start from your current SOUL above and apply the user's edits.
- Only pass the fields that should change. Omit the others to preserve them.
- Pass `skills=[]` to disable all skills, or omit `skills` to keep the existing whitelist.
- After `update_agent` returns successfully, tell the user the change is persisted and will take effect on the next turn.
</self_update>
"""


def get_deferred_tools_prompt_section(*, app_config: AppConfig | None = None) -> str:
    """Generate <available-deferred-tools> block for the system prompt.

    Lists only deferred tool names so the agent knows what exists
    and can use tool_search to load them.
    Returns empty string when tool_search is disabled or no tools are deferred.
    """
    from deerflow.tools.builtins.tool_search import get_deferred_registry

    if app_config is None:
        try:
            from deerflow.config import get_app_config

            config = get_app_config()
        except Exception:
            return ""
    else:
        config = app_config

    if not config.tool_search.enabled:
        return ""

    registry = get_deferred_registry()
    if not registry:
        return ""

    names = "\n".join(e.name for e in registry.entries)
    return f"<available-deferred-tools>\n{names}\n</available-deferred-tools>"


def _build_acp_section(*, app_config: AppConfig | None = None) -> str:
    """Build the ACP agent prompt section, only if ACP agents are configured."""
    if app_config is None:
        try:
            from deerflow.config.acp_config import get_acp_agents

            agents = get_acp_agents()
        except Exception:
            return ""
    else:
        agents = getattr(app_config, "acp_agents", {}) or {}

    if not agents:
        return ""

    return (
        "\n**ACP Agent Tasks (invoke_acp_agent):**\n"
        "- ACP agents (e.g. codex, claude_code) run in their own independent workspace — NOT in `/mnt/user-data/`\n"
        "- When writing prompts for ACP agents, describe the task only — do NOT reference `/mnt/user-data` paths\n"
        "- ACP agent results are accessible at `/mnt/acp-workspace/` (read-only) — use `ls`, `read_file`, or `bash cp` to retrieve output files\n"
        "- To deliver ACP output to the user: copy from `/mnt/acp-workspace/<file>` to `/mnt/user-data/outputs/<file>`, then use `present_files`"
    )


def _build_custom_mounts_section(*, app_config: AppConfig | None = None) -> str:
    """Build a prompt section for explicitly configured sandbox mounts."""
    if app_config is None:
        try:
            from deerflow.config import get_app_config

            config = get_app_config()
        except Exception:
            logger.exception("Failed to load configured sandbox mounts for the lead-agent prompt")
            return ""
    else:
        config = app_config

    mounts = config.sandbox.mounts or []

    if not mounts:
        return ""

    lines = []
    for mount in mounts:
        access = "read-only" if mount.read_only else "read-write"
        lines.append(f"- Custom mount: `{mount.container_path}` - Host directory mapped into the sandbox ({access})")

    mounts_list = "\n".join(lines)
    return f"\n**Custom Mounted Directories:**\n{mounts_list}\n- If the user needs files outside `/mnt/user-data`, use these absolute container paths directly when they match the requested directory"


def _apply_prompt_template_impl(
    subagent_enabled: bool = False,
    max_concurrent_subagents: int = 3,
    *,
    agent_name: str | None = None,
    available_skills: set[str] | None = None,
    app_config: AppConfig | None = None,
    agent_soul: str | None = None,
    agent_instructions: str | None = None,
    published: bool = False,
    flash_mode: bool = False,
    skill_grants: tuple[object, ...] = (),
) -> str:
    """Internal prompt builder — not cached; callers should use ``apply_prompt_template``."""
    # Include subagent section only if enabled (from runtime parameter)
    n = max_concurrent_subagents
    subagent_section = _build_subagent_section(n, app_config=app_config) if subagent_enabled else ""

    # Add subagent reminder to critical_reminders if enabled
    subagent_reminder = (
        f"- **Orchestrator Mode**: Decompose complex tasks into parallel sub-tasks; max {n} `task` calls per response (excess is discarded), batch the rest, and synthesize after all batches complete.\n" if subagent_enabled else ""
    )

    # Add subagent thinking guidance if enabled
    subagent_thinking = f"- **Decomposition check**: Can this split into 2+ parallel sub-tasks? If so and there are more than {n}, plan batches of <= {n} and launch only the first batch now.\n" if subagent_enabled else ""

    # Get skills section
    skills_section = "" if published else get_skills_prompt_section(available_skills, app_config=app_config, skill_grants=skill_grants)

    # Get deferred tools section (tool_search)
    deferred_tools_section = "" if published else get_deferred_tools_prompt_section(app_config=app_config)

    # Build ACP agent section only if ACP agents are configured
    acp_section = "" if published else _build_acp_section(app_config=app_config)
    custom_mounts_section = "" if published else _build_custom_mounts_section(app_config=app_config)
    acp_and_mounts_section = "\n".join(section for section in (acp_section, custom_mounts_section) if section)
    if agent_instructions is not None:
        instruction_section = f"{agent_instructions}\n" if agent_instructions else ""
    else:
        instruction_section = get_agent_soul(agent_name) if agent_soul is None else (f"<soul>\n{agent_soul}\n</soul>\n" if agent_soul else "")

    # Build and return the fully static system prompt.
    # Memory and current date are injected per-turn via DynamicContextMiddleware
    # as a <system-reminder> in the first HumanMessage, keeping this prompt
    # identical across users and sessions for maximum prefix-cache reuse.
    self_update_section = _build_self_update_section(agent_name)

    # Published Agents are invoked by external systems whose messages may be in
    # any language.  Inject a server-side language policy into the system prompt
    # and replace the "match the user's language" rule so the two cannot conflict.
    # This section is part of the system prompt only — never a conversation
    # message — so it cannot leak into public API responses.
    language_policy_section = LANGUAGE_POLICY_SECTION if published else ""
    language_consistency_rule = (
        "- Language Consistency: Superseded by the <language_policy> above - default to Simplified Chinese and switch only when the user explicitly requests another reply language."
        if published
        else "- Language Consistency: Keep using the same language as user's"
    )

    if flash_mode:
        # Flash mode binds no tools to the model.  Blank out every section that
        # advertises tools / skills / mounts / subagents so the model does not
        # try to emit tool calls it cannot actually execute.
        skills_section = ""
        deferred_tools_section = ""
        subagent_section = ""
        subagent_reminder = ""
        subagent_thinking = ""
        acp_and_mounts_section = ""
        self_update_section = ""

    final_prompt = SYSTEM_PROMPT_TEMPLATE.format(
        agent_name=agent_name or "Friday",
        soul=instruction_section,
        self_update_section=self_update_section,
        language_policy_section=language_policy_section,
        language_consistency_rule=language_consistency_rule,
        skills_section=skills_section,
        deferred_tools_section=deferred_tools_section,
        subagent_section=subagent_section,
        subagent_reminder=subagent_reminder,
        subagent_thinking=subagent_thinking,
        acp_section=acp_and_mounts_section,
    )
    if flash_mode:
        final_prompt = f"{final_prompt}\n{FLASH_MODE_SECTION}"
    return final_prompt


@lru_cache(maxsize=32)
def _cached_apply_prompt_template(
    subagent_enabled: bool,
    max_concurrent_subagents: int,
    agent_name: str | None,
    available_skills: frozenset[str] | None,
    agent_soul: str | None,
    agent_instructions: str | None,
    published: bool,
    flash_mode: bool,
    skill_grants: tuple[object, ...] = (),
) -> str:
    """Cached variant that uses the global app_config singleton.

    ``app_config`` is omitted from the cache key because ``get_app_config()``
    returns a cached singleton in production.  Callers that inject a custom
    config (e.g. tests) bypass this cache via ``apply_prompt_template``.
    ``skill_grants`` stays in the key so two users never share a prompt that
    was rendered for the other's shared-skill snapshot.
    """
    return _apply_prompt_template_impl(
        subagent_enabled=subagent_enabled,
        max_concurrent_subagents=max_concurrent_subagents,
        agent_name=agent_name,
        available_skills=set(available_skills) if available_skills is not None else None,
        agent_soul=agent_soul,
        agent_instructions=agent_instructions,
        published=published,
        flash_mode=flash_mode,
        skill_grants=skill_grants,
    )


def apply_prompt_template(
    subagent_enabled: bool = False,
    max_concurrent_subagents: int = 3,
    *,
    agent_name: str | None = None,
    available_skills: set[str] | None = None,
    app_config: AppConfig | None = None,
    agent_soul: str | None = None,
    agent_instructions: str | None = None,
    published: bool = False,
    flash_mode: bool = False,
    skill_grants: object = None,
) -> str:
    """Build the system prompt, caching the result for identical parameters.

    When *app_config* is omitted or matches the global singleton the result
    is memoised via ``lru_cache``.  Explicit custom configs bypass the cache
    so tests and config-reload paths stay correct.
    """
    from deerflow.skills.grants import parse_skill_grants

    parsed_grants = parse_skill_grants(skill_grants)
    if app_config is not None:
        return _apply_prompt_template_impl(
            subagent_enabled=subagent_enabled,
            max_concurrent_subagents=max_concurrent_subagents,
            agent_name=agent_name,
            available_skills=available_skills,
            app_config=app_config,
            agent_soul=agent_soul,
            agent_instructions=agent_instructions,
            published=published,
            flash_mode=flash_mode,
            skill_grants=parsed_grants,
        )

    return _cached_apply_prompt_template(
        subagent_enabled=subagent_enabled,
        max_concurrent_subagents=max_concurrent_subagents,
        agent_name=agent_name,
        available_skills=frozenset(available_skills) if available_skills is not None else None,
        agent_soul=agent_soul,
        agent_instructions=agent_instructions,
        published=published,
        flash_mode=flash_mode,
        skill_grants=parsed_grants,
    )
