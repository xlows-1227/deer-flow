"""Middleware for logging token usage and annotating step attribution."""

from __future__ import annotations

import json
import logging
from collections import defaultdict
from collections.abc import Awaitable, Callable, Sequence
from typing import Any, override

from langchain.agents import AgentState
from langchain.agents.middleware import AgentMiddleware
from langchain.agents.middleware.todo import Todo
from langchain.agents.middleware.types import ModelCallResult, ModelRequest, ModelResponse
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
from langchain_core.utils.function_calling import convert_to_openai_tool
from langgraph.runtime import Runtime

from deerflow.config.paths import VIEWABLE_IMAGE_EXTENSIONS
from deerflow.utils.token_estimation import estimate_text_tokens

logger = logging.getLogger(__name__)

TOKEN_USAGE_ATTRIBUTION_KEY = "token_usage_attribution"
PUBLISHED_RUN_TOKEN_BUDGET_ERROR = "The run exceeded its token budget."

# 图片按「一张图片 = 固定 token 成本」估算。provider 是按像素计费的
# （1600x1200 的照片约 2k tokens），而 base64 字符数会把它高估几十倍
# （1 MB 图片的 base64 约 1.4 M 字符 ≈ 35 万 tokens），足以让合法图片请求
# 在 preflight 阶段被误判为超预算，从而根本到不了模型。
_IMAGE_TOKEN_COST = 2000
_MEDIA_CONTENT_BLOCK_TYPES = frozenset({"image_url", "image", "input_image", "file_path"})


def _strip_media_payload(content: Any) -> tuple[Any, int]:
    """Return (content with media payloads replaced, media block count)."""
    if not isinstance(content, list):
        return content, 0
    media = 0
    stripped: list[Any] = []
    for block in content:
        if not _is_media_block(block):
            stripped.append(block)
            continue
        media += 1
        # Placeholder keeps the part visible to serialisers while removing
        # the (very large) base64 payload from the text estimate.
        stripped.append({"type": "text", "text": "[image]"})
    return stripped, media


def _is_media_block(block: Any) -> bool:
    if not isinstance(block, dict):
        return False
    block_type = block.get("type")
    if block_type != "file_path":
        return isinstance(block_type, str) and block_type in _MEDIA_CONTENT_BLOCK_TYPES
    # A file reference only costs image tokens when it points at an image.
    suffix = str(block.get("path") or "").rsplit(".", 1)[-1].lower()
    return f".{suffix}" in VIEWABLE_IMAGE_EXTENSIONS


def _strip_images_from_messages(messages: Sequence[Any]) -> tuple[list[Any], int]:
    """Return (messages without image payloads, image count)."""
    cleaned: list[Any] = []
    media_total = 0
    for message in messages:
        content = getattr(message, "content", None)
        stripped, media = _strip_media_payload(content)
        media_total += media
        if media:
            copy = getattr(message, "model_copy", None)
            cleaned.append(copy(update={"content": stripped}) if callable(copy) else message)
        else:
            cleaned.append(message)
    return cleaned, media_total


class PublishedRunTokenLimitError(RuntimeError):
    """Raised when a published Run exhausts its effective token budget."""


def _string_arg(value: Any) -> str | None:
    if isinstance(value, str):
        normalized = value.strip()
        return normalized or None
    return None


def _normalize_todos(value: Any) -> list[Todo]:
    if not isinstance(value, list):
        return []

    normalized: list[Todo] = []
    for item in value:
        if not isinstance(item, dict):
            continue

        todo: Todo = {}
        content = _string_arg(item.get("content"))
        status = item.get("status")

        if content is not None:
            todo["content"] = content
        if status in {"pending", "in_progress", "completed"}:
            todo["status"] = status

        normalized.append(todo)

    return normalized


def _todo_action_kind(previous: Todo | None, current: Todo) -> str:
    status = current.get("status")
    previous_content = previous.get("content") if previous else None
    current_content = current.get("content")

    if previous is None:
        if status == "completed":
            return "todo_complete"
        if status == "in_progress":
            return "todo_start"
        return "todo_update"

    if previous_content != current_content:
        return "todo_update"

    if status == "completed":
        return "todo_complete"
    if status == "in_progress":
        return "todo_start"
    return "todo_update"


def _build_todo_actions(previous_todos: list[Todo], next_todos: list[Todo]) -> list[dict[str, Any]]:
    # This is the single source of truth for precise write_todos token
    # attribution. The frontend intentionally falls back to a generic
    # "Update to-do list" label when this metadata is missing or malformed.
    previous_by_content: dict[str, list[tuple[int, Todo]]] = defaultdict(list)
    matched_previous_indices: set[int] = set()

    for index, todo in enumerate(previous_todos):
        content = todo.get("content")
        if isinstance(content, str) and content:
            previous_by_content[content].append((index, todo))

    actions: list[dict[str, Any]] = []

    for index, todo in enumerate(next_todos):
        content = todo.get("content")
        if not isinstance(content, str) or not content:
            continue

        previous_match: Todo | None = None
        content_matches = previous_by_content.get(content)
        if content_matches:
            while content_matches and content_matches[0][0] in matched_previous_indices:
                content_matches.pop(0)
            if content_matches:
                previous_index, previous_match = content_matches.pop(0)
                matched_previous_indices.add(previous_index)

        if previous_match is None and index < len(previous_todos) and index not in matched_previous_indices:
            previous_match = previous_todos[index]
            matched_previous_indices.add(index)

        if previous_match is not None:
            previous_content = previous_match.get("content")
            previous_status = previous_match.get("status")
            if previous_content == content and previous_status == todo.get("status"):
                continue

        actions.append(
            {
                "kind": _todo_action_kind(previous_match, todo),
                "content": content,
            }
        )

    for index, todo in enumerate(previous_todos):
        if index in matched_previous_indices:
            continue

        content = todo.get("content")
        if not isinstance(content, str) or not content:
            continue

        actions.append(
            {
                "kind": "todo_remove",
                "content": content,
            }
        )

    return actions


def _describe_tool_call(tool_call: dict[str, Any], todos: list[Todo]) -> list[dict[str, Any]]:
    name = _string_arg(tool_call.get("name")) or "unknown"
    args = tool_call.get("args") if isinstance(tool_call.get("args"), dict) else {}
    tool_call_id = _string_arg(tool_call.get("id"))

    if name == "write_todos":
        next_todos = _normalize_todos(args.get("todos"))
        actions = _build_todo_actions(todos, next_todos)
        if not actions:
            return [
                {
                    "kind": "tool",
                    "tool_name": name,
                    "tool_call_id": tool_call_id,
                }
            ]
        return [
            {
                **action,
                "tool_call_id": tool_call_id,
            }
            for action in actions
        ]

    if name == "task":
        return [
            {
                "kind": "subagent",
                "description": _string_arg(args.get("description")),
                "subagent_type": _string_arg(args.get("subagent_type")),
                "tool_call_id": tool_call_id,
            }
        ]

    if name in {"web_search", "image_search"}:
        query = _string_arg(args.get("query"))
        return [
            {
                "kind": "search",
                "tool_name": name,
                "query": query,
                "tool_call_id": tool_call_id,
            }
        ]

    if name == "present_files":
        return [
            {
                "kind": "present_files",
                "tool_call_id": tool_call_id,
            }
        ]

    if name == "ask_clarification":
        return [
            {
                "kind": "clarification",
                "tool_call_id": tool_call_id,
            }
        ]

    return [
        {
            "kind": "tool",
            "tool_name": name,
            "description": _string_arg(args.get("description")),
            "tool_call_id": tool_call_id,
        }
    ]


def _infer_step_kind(message: AIMessage, actions: list[dict[str, Any]]) -> str:
    if actions:
        first_kind = actions[0].get("kind")
        if len(actions) == 1 and first_kind in {"todo_start", "todo_complete", "todo_update", "todo_remove"}:
            return "todo_update"
        if len(actions) == 1 and first_kind == "subagent":
            return "subagent_dispatch"
        return "tool_batch"

    if message.content:
        return "final_answer"
    return "thinking"


def _has_tool_call(message: AIMessage, tool_call_id: str) -> bool:
    """Return True if the AIMessage contains a tool_call with the given id."""
    for tc in message.tool_calls or []:
        if isinstance(tc, dict):
            if tc.get("id") == tool_call_id:
                return True
        elif hasattr(tc, "id") and tc.id == tool_call_id:
            return True
    return False


def _build_attribution(message: AIMessage, todos: list[Todo]) -> dict[str, Any]:
    tool_calls = getattr(message, "tool_calls", None) or []
    actions: list[dict[str, Any]] = []
    current_todos = list(todos)

    for raw_tool_call in tool_calls:
        if not isinstance(raw_tool_call, dict):
            continue

        described_actions = _describe_tool_call(raw_tool_call, current_todos)
        actions.extend(described_actions)

        if raw_tool_call.get("name") == "write_todos":
            args = raw_tool_call.get("args") if isinstance(raw_tool_call.get("args"), dict) else {}
            current_todos = _normalize_todos(args.get("todos"))

    tool_call_ids: list[str] = []
    for tool_call in tool_calls:
        if not isinstance(tool_call, dict):
            continue

        tool_call_id = _string_arg(tool_call.get("id"))
        if tool_call_id is not None:
            tool_call_ids.append(tool_call_id)

    return {
        # Schema changes should remain additive where possible so older
        # frontends can ignore unknown fields and fall back safely.
        "version": 1,
        "kind": _infer_step_kind(message, actions),
        "shared_attribution": len(actions) > 1,
        "tool_call_ids": tool_call_ids,
        "actions": actions,
    }


class TokenUsageMiddleware(AgentMiddleware):
    """Logs token usage from model responses and annotates the AI step."""

    def __init__(self, *, max_tokens_per_run: int | None = None, heuristic_scale: float = 1.0) -> None:
        self.max_tokens_per_run = max_tokens_per_run
        self.heuristic_scale = heuristic_scale

    @staticmethod
    def _cumulative_tokens(messages: list[Any]) -> int:
        # Agent state includes the whole Conversation. A per-Run limit starts
        # at the current input HumanMessage, not at the beginning of history.
        current_turn_start = 0
        for index in range(len(messages) - 1, -1, -1):
            if isinstance(messages[index], HumanMessage):
                current_turn_start = index + 1
                break
        total = 0
        for message in messages[current_turn_start:]:
            if not isinstance(message, AIMessage):
                continue
            usage = getattr(message, "usage_metadata", None) or {}
            value = usage.get("total_tokens", 0) or 0
            if not value:
                value = (usage.get("input_tokens", 0) or 0) + (usage.get("output_tokens", 0) or 0)
            total += int(value)
        return total

    def _enforce_limit(self, messages: list[Any], *, after_model: bool) -> None:
        limit = self.max_tokens_per_run
        if limit is None:
            return
        consumed = self._cumulative_tokens(messages)
        last = messages[-1] if messages else None
        has_pending_tools = after_model and isinstance(last, AIMessage) and bool(last.tool_calls)
        if consumed > limit or (consumed >= limit and (not after_model or has_pending_tools)):
            raise PublishedRunTokenLimitError(f"published run token limit exceeded: {consumed}/{limit}")

    @staticmethod
    def _output_token_setting(model: Any) -> str:
        fields = getattr(type(model), "model_fields", {})
        for name in ("max_tokens", "max_output_tokens", "max_completion_tokens"):
            if name in fields:
                return name
        raise PublishedRunTokenLimitError(f"published model {type(model).__name__} does not support an enforceable output token cap")

    @classmethod
    def _message_text(cls, message: Any) -> str:
        content = getattr(message, "content", None)
        if isinstance(content, str):
            return content
        if content is None:
            return ""
        content, _ = _strip_media_payload(content)
        try:
            return json.dumps(content, sort_keys=True, separators=(",", ":"), ensure_ascii=False, default=str)
        except TypeError:
            return str(content)

    def _heuristic_input_tokens(self, messages: Sequence[Any], tools: Sequence[Any]) -> int:
        """Fallback input estimate when provider token counters are unavailable."""
        count = 0
        for message in messages:
            _, media = _strip_media_payload(getattr(message, "content", None))
            count += estimate_text_tokens(self._message_text(message), scale=self.heuristic_scale)
            # Role / framing overhead so plain-text estimates stay conservative.
            # Images carry a fixed per-image cost instead of their base64 length.
            count += 4 + (media * _IMAGE_TOKEN_COST)
        if tools:
            schema_text = json.dumps(tools, sort_keys=True, separators=(",", ":"), ensure_ascii=False, default=str)
            count += estimate_text_tokens(schema_text, scale=self.heuristic_scale) + (8 * len(tools))
        return max(1, count)

    @classmethod
    def _last_turn_input_tokens(cls, messages: Sequence[Any]) -> tuple[int, int]:
        """Return (index, provider-reported input tokens) of the latest AI step this turn."""
        current_turn_start = 0
        for index in range(len(messages) - 1, -1, -1):
            if isinstance(messages[index], HumanMessage):
                current_turn_start = index + 1
                break
        for index in range(len(messages) - 1, current_turn_start - 1, -1):
            message = messages[index]
            if not isinstance(message, AIMessage):
                continue
            usage = getattr(message, "usage_metadata", None) or {}
            input_tokens = int(usage.get("input_tokens", 0) or 0)
            if input_tokens > 0:
                return index, input_tokens
        return -1, 0

    def _request_input_tokens(self, request: ModelRequest) -> int:
        """Estimate the input tokens the *next* model call will be billed for.

        The estimate is what the provider will charge for the upcoming
        request, not what this run has already spent: the provider re-sends
        (and re-bills) the whole prefix on every call. When the previous call
        of this turn reported its input tokens, that number is the most
        accurate base; otherwise the whole prompt is estimated.
        """
        messages: list[Any] = list(request.messages)
        # The provider-reported input tokens of the previous call already cover the
        # system prompt, tool schemas and the whole prefix. Only the assistant step
        # produced by that call and any newer messages are incremental.
        anchor_index, anchor_input_tokens = self._last_turn_input_tokens(messages)
        if anchor_index >= 0:
            anchor = messages[anchor_index]
            usage = getattr(anchor, "usage_metadata", None) or {}
            output_tokens = int(usage.get("output_tokens", 0) or 0)
            increment = (
                output_tokens + 4
                if output_tokens > 0
                else self._heuristic_input_tokens([anchor], [])
            )
            tail = messages[anchor_index + 1 :]
            if tail:
                increment += self._heuristic_input_tokens(tail, [])
            return anchor_input_tokens + increment

        if request.system_message is not None:
            messages.insert(0, request.system_message)
        tools: list[Any] = []
        # Counters that serialise content to text (tiktoken, provider
        # count_tokens) would charge an image's base64 length as prompt text.
        # Strip the payloads and charge a fixed per-image cost instead.
        countable, media = _strip_images_from_messages(messages)
        media_tokens = media * _IMAGE_TOKEN_COST
        try:
            tools = [convert_to_openai_tool(tool) for tool in (request.tools or [])]
            count = int(request.model.get_num_tokens_from_messages(countable)) + media_tokens
            if tools:
                # Model-specific message counters commonly omit bound tool
                # schemas. Count their canonical JSON separately and include a
                # small per-tool envelope allowance.
                schema_text = json.dumps(tools, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
                count += int(request.model.get_num_tokens(schema_text)) + (8 * len(tools))
        except NotImplementedError:
            # Custom OpenAI-compatible models (e.g. deepseek-v4-flash) often
            # don't implement get_num_tokens_from_messages. This is expected,
            # not an error — fall back to heuristic without logging a Traceback
            # that could propagate to the SSE stream and trigger frontend error
            # popups ("模型服务暂时不可用").
            logger.debug(
                "published token preflight: %s does not implement get_num_tokens_from_messages, using heuristic",
                type(request.model).__name__,
            )
            count = self._heuristic_input_tokens(messages, tools)
        except Exception:
            # Other errors (tiktoken model name not recognized, etc.) — log
            # with exc_info for debugging but still fall back to heuristic so
            # Published Runs remain callable.
            logger.warning(
                "published token preflight fallback for %s; using heuristic input estimate",
                type(request.model).__name__,
                exc_info=True,
            )
            count = self._heuristic_input_tokens(messages, tools)
        if count < 0:
            raise PublishedRunTokenLimitError("published model returned an invalid input token estimate")
        return count

    def _bounded_request(self, request: ModelRequest) -> ModelRequest:
        limit = self.max_tokens_per_run
        if limit is None:
            return request
        consumed = self._cumulative_tokens(list(request.messages))
        estimated_input = self._request_input_tokens(request)
        # ``max_tokens_per_run`` bounds the tokens the run is *billed* for, so
        # the budget that is left for the upcoming answer is the limit minus
        # what this run already spent minus what the upcoming request will
        # cost. The prefix is billed twice on purpose (once by the previous
        # call, once again by the next one), not double counted by mistake.
        remaining = limit - consumed - estimated_input
        logger.info(
            "published token preflight: consumed=%s limit=%s estimated_input=%s remaining=%s",
            consumed,
            limit,
            estimated_input,
            remaining,
        )
        if remaining <= 0:
            raise PublishedRunTokenLimitError(f"published run token limit exhausted before model call: {consumed}/{limit}")

        setting = self._output_token_setting(request.model)
        model_settings = dict(request.model_settings or {})
        # An explicit per-call setting (e.g. an escalated max_tokens) is an
        # override, not another cap: only clamp it with the remaining budget.
        explicit = model_settings.get(setting)
        if isinstance(explicit, int) and not isinstance(explicit, bool) and explicit > 0:
            configured_caps = [explicit]
        else:
            fallback = getattr(request.model, setting, None)
            configured_caps = (
                [fallback]
                if isinstance(fallback, int) and not isinstance(fallback, bool) and fallback > 0
                else []
            )
        model_settings[setting] = min([remaining, *configured_caps])
        return request.override(model_settings=model_settings)

    def _apply(self, state: AgentState) -> dict | None:
        messages = state.get("messages", [])
        if not messages:
            return None
        self._enforce_limit(messages, after_model=True)

        # Annotate subagent token usage onto the AIMessage that dispatched it.
        # When a task tool completes, its usage is cached by tool_call_id.  Detect
        # the ToolMessage → search backward for the corresponding AIMessage → merge.
        # Walk backward through consecutive ToolMessages before the new AIMessage
        # so that multiple concurrent task tool calls all get their subagent tokens
        # written back to the same dispatch message (merging into one update).
        state_updates: dict[int, AIMessage] = {}
        if len(messages) >= 2:
            from deerflow.tools.builtins.task_tool import pop_cached_subagent_usage

            idx = len(messages) - 2
            while idx >= 0:
                tool_msg = messages[idx]
                if not isinstance(tool_msg, ToolMessage) or not tool_msg.tool_call_id:
                    break

                subagent_usage = pop_cached_subagent_usage(tool_msg.tool_call_id)
                if subagent_usage:
                    # Search backward from the ToolMessage to find the AIMessage
                    # that dispatched it.  A single model response can dispatch
                    # multiple task tool calls, so we can't assume a fixed offset.
                    dispatch_idx = idx - 1
                    while dispatch_idx >= 0:
                        candidate = messages[dispatch_idx]
                        if isinstance(candidate, AIMessage) and _has_tool_call(candidate, tool_msg.tool_call_id):
                            # Accumulate into an existing update for the same
                            # AIMessage (multiple task calls in one response),
                            # or merge fresh from the original message.
                            existing_update = state_updates.get(dispatch_idx)
                            prev = existing_update.usage_metadata if existing_update else (getattr(candidate, "usage_metadata", None) or {})
                            merged = {
                                **prev,
                                "input_tokens": prev.get("input_tokens", 0) + subagent_usage["input_tokens"],
                                "output_tokens": prev.get("output_tokens", 0) + subagent_usage["output_tokens"],
                                "total_tokens": prev.get("total_tokens", 0) + subagent_usage["total_tokens"],
                            }
                            state_updates[dispatch_idx] = candidate.model_copy(update={"usage_metadata": merged})
                            break
                        dispatch_idx -= 1
                idx -= 1

        last = messages[-1]
        if not isinstance(last, AIMessage):
            if state_updates:
                return {"messages": [state_updates[idx] for idx in sorted(state_updates)]}
            return None

        usage = getattr(last, "usage_metadata", None)
        if usage:
            input_token_details = usage.get("input_token_details") or {}
            output_token_details = usage.get("output_token_details") or {}
            detail_parts = []
            if input_token_details:
                detail_parts.append(f"input_token_details={input_token_details}")
            if output_token_details:
                detail_parts.append(f"output_token_details={output_token_details}")
            detail_suffix = f" {' '.join(detail_parts)}" if detail_parts else ""
            logger.info(
                "LLM token usage: input=%s output=%s total=%s%s",
                usage.get("input_tokens", "?"),
                usage.get("output_tokens", "?"),
                usage.get("total_tokens", "?"),
                detail_suffix,
            )

        todos = state.get("todos") or []
        attribution = _build_attribution(last, todos if isinstance(todos, list) else [])
        additional_kwargs = dict(getattr(last, "additional_kwargs", {}) or {})

        if additional_kwargs.get(TOKEN_USAGE_ATTRIBUTION_KEY) == attribution:
            return {"messages": [state_updates[idx] for idx in sorted(state_updates)]} if state_updates else None

        additional_kwargs[TOKEN_USAGE_ATTRIBUTION_KEY] = attribution
        updated_msg = last.model_copy(update={"additional_kwargs": additional_kwargs})
        state_updates[len(messages) - 1] = updated_msg
        return {"messages": [state_updates[idx] for idx in sorted(state_updates)]}

    @override
    def before_model(self, state: AgentState, runtime: Runtime) -> dict | None:
        """Reject a follow-up model call after the current Run exhausts its budget."""
        del runtime
        self._enforce_limit(state.get("messages", []), after_model=False)
        return None

    @override
    async def abefore_model(self, state: AgentState, runtime: Runtime) -> dict | None:
        """Apply the current-Run token limit before an asynchronous model call."""
        return self.before_model(state, runtime)

    @override
    def wrap_model_call(
        self,
        request: ModelRequest,
        handler: Callable[[ModelRequest], ModelResponse],
    ) -> ModelCallResult:
        """Cap one synchronous model call to the current Run's remaining budget."""
        return handler(self._bounded_request(request))

    @override
    async def awrap_model_call(
        self,
        request: ModelRequest,
        handler: Callable[[ModelRequest], Awaitable[ModelResponse]],
    ) -> ModelCallResult:
        """Cap one asynchronous model call to the current Run's remaining budget."""
        return await handler(self._bounded_request(request))

    @override
    def after_model(self, state: AgentState, runtime: Runtime) -> dict | None:
        return self._apply(state)

    @override
    async def aafter_model(self, state: AgentState, runtime: Runtime) -> dict | None:
        return self._apply(state)
