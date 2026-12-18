import logging
from collections.abc import Iterable
from typing import Protocol

from deerflow.skills.types import Skill

logger = logging.getLogger(__name__)

# System-level base tools.  Skill ``allowed-tools`` narrows the toolset, but it
# must not remove the tools that carry the caller's own conversation context:
# ``get_conversation_attributes`` is the only way a skill can read the
# attributes supplied when the conversation was created (``client_metadata``).
DEFAULT_BASE_ALLOWED_TOOLS: frozenset[str] = frozenset({"get_conversation_attributes"})


class NamedTool(Protocol):
    name: str


def _normalize_tool_names(values: object) -> set[str]:
    """Return the non-empty string entries of *values*, ignoring anything else."""
    if not isinstance(values, Iterable) or isinstance(values, (str, bytes, dict)):
        return set()
    return {value.strip() for value in values if isinstance(value, str) and value.strip()}


def resolve_base_allowed_tools(app_config: object | None = None) -> set[str]:
    """Return the system base tools that skill ``allowed-tools`` cannot remove.

    The effective set is ``DEFAULT_BASE_ALLOWED_TOOLS`` unioned with the optional
    ``skills.base_allowed_tools`` list from ``config.yaml``.  A missing or empty
    value keeps the built-in default, so an incomplete deployment can never
    disable every tool through an empty base list.
    """
    base = set(DEFAULT_BASE_ALLOWED_TOOLS)
    if app_config is None:
        try:
            from deerflow.config import get_app_config

            app_config = get_app_config()
        except Exception:  # noqa: BLE001 - base tools must survive a missing/broken config
            logger.warning("Failed to load config for base allowed-tools; using defaults", exc_info=True)
            return base

    skills_config = getattr(app_config, "skills", None)
    base.update(_normalize_tool_names(getattr(skills_config, "base_allowed_tools", None)))
    return base


def allowed_tool_names_for_skills(skills: list[Skill], *, base_allowed_tools: set[str] | None = None) -> set[str] | None:
    """Return the union of explicit skill allowed-tools declarations.

    None means legacy allow-all behavior. It is returned only when no loaded
    skill declares allowed-tools. Once any skill declares the field, legacy
    skills without the field contribute no tools instead of disabling the
    explicit restrictions from other skills.

    System base tools are unioned into the result whenever the restriction
    applies, so declarations can never hide the conversation-context tools.
    """
    if not skills:
        return None

    allowed: set[str] = set()
    has_explicit_declaration = False
    for skill in skills:
        if skill.allowed_tools is None:
            continue
        has_explicit_declaration = True
        if not skill.allowed_tools:
            logger.info("Skill %s declared empty allowed-tools", skill.name)
        allowed.update(skill.allowed_tools)

    if not has_explicit_declaration:
        return None

    base = resolve_base_allowed_tools() if base_allowed_tools is None else base_allowed_tools
    allowed.update(base)
    return allowed


def filter_tools_by_skill_allowed_tools[ToolT: NamedTool](
    tools: list[ToolT],
    skills: list[Skill],
    *,
    base_allowed_tools: set[str] | None = None,
) -> list[ToolT]:
    allowed = allowed_tool_names_for_skills(skills, base_allowed_tools=base_allowed_tools)
    if allowed is None:
        return tools

    kept = [tool for tool in tools if tool.name in allowed]
    dropped = [tool.name for tool in tools if tool.name not in allowed]
    if dropped:
        logger.info(
            "Skill allowed-tools applied (skills=%s): kept=%s dropped=%s",
            ", ".join(skill.name for skill in skills),
            ", ".join(tool.name for tool in kept),
            ", ".join(dropped),
        )
    return kept
