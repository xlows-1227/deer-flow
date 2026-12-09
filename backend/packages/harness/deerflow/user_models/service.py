from __future__ import annotations

import logging
from typing import Any

from deerflow.config import get_app_config
from deerflow.config.effective_config import invalidate_user_model_cache
from deerflow.config.model_config import ModelConfig
from deerflow.persistence.engine import get_session_factory
from deerflow.persistence.user_model import UserModelRepository
from deerflow.user_models.schemas import (
    DEFAULT_BASE_URLS,
    MASKED_API_KEY,
    PROVIDER_USE_MAP,
    UserModelCreateRequest,
    UserModelRecord,
    UserModelUpdateRequest,
)
from deerflow.user_models.secrets import ModelSecretStore

logger = logging.getLogger(__name__)

# Wire format per thinking protocol: (enabled settings, disabled settings).
# Only providers using langchain_openai:ChatOpenAI accept `extra_body`.
_THINKING_PROTOCOL_SETTINGS: dict[str, tuple[dict[str, Any], dict[str, Any]]] = {
    "qwen": (
        {"extra_body": {"chat_template_kwargs": {"enable_thinking": True}}},
        {"extra_body": {"chat_template_kwargs": {"enable_thinking": False}}},
    ),
}

# 保存时若 provider/协议组合无法下发对应参数，保留用户选择，只返回提示；
# 实际是否发送由 create_chat_model 决定。
THINKING_UNSUPPORTED_WARNING = "当前 provider 不支持思考参数，运行时不会下发思考参数。"
THINKING_PROTOCOL_MISSING_WARNING = (
    "未选择思考协议，运行时不会下发思考参数；如需下发，请选择 vLLM 模板。"
)
REASONING_EFFORT_UNSUPPORTED_WARNING = (
    "当前 provider 不支持 reasoning_effort 参数，运行时不会下发该参数。"
)


def _provider_use_is_openai_compatible(provider: str) -> bool:
    """Whether the provider uses ``langchain_openai:ChatOpenAI``.

    Only this family accepts the ``extra_body`` / ``reasoning_effort`` fields
    that user models rely on to turn thinking on and off.
    """
    return PROVIDER_USE_MAP.get(provider) == "langchain_openai:ChatOpenAI"


def _can_send_thinking(provider: str, thinking_protocol: str) -> bool:
    """Thinking needs both an OpenAI-compatible provider and a protocol mapping."""
    return (
        _provider_use_is_openai_compatible(provider)
        and thinking_protocol in _THINKING_PROTOCOL_SETTINGS
    )


def _can_send_reasoning_effort(provider: str) -> bool:
    """``reasoning_effort`` is dropped for the Anthropic family."""
    return _provider_use_is_openai_compatible(provider)


def _normalize_capability_flags(
    provider: str,
    thinking_protocol: str,
    supports_thinking: bool,
    supports_reasoning_effort: bool,
    *,
    name: str,
) -> tuple[bool, bool, list[str]]:
    """Keep user-selected capability flags and explain when they cannot be sent.

    The UI is allowed to enable any mode; the model factory is responsible for
    dropping parameters the provider/protocol cannot honor. This helper only
    produces user-facing warnings so the choice is not changed silently.
    """
    warnings: list[str] = []
    if supports_thinking and not _can_send_thinking(provider, thinking_protocol):
        warnings.append(
            THINKING_PROTOCOL_MISSING_WARNING
            if _provider_use_is_openai_compatible(provider)
            else THINKING_UNSUPPORTED_WARNING
        )
        logger.warning(
            "User model %r: provider %r with thinking_protocol %r cannot send "
            "thinking parameters; the request will run in non-thinking mode.",
            name,
            provider,
            thinking_protocol,
        )
    if supports_reasoning_effort and not _can_send_reasoning_effort(provider):
        warnings.append(REASONING_EFFORT_UNSUPPORTED_WARNING)
        logger.warning(
            "User model %r: provider %r drops reasoning_effort; "
            "the parameter will not be sent.",
            name,
            provider,
        )
    return supports_thinking, supports_reasoning_effort, warnings


class UserModelValidationError(ValueError):
    pass


class UserModelNotFoundError(LookupError):
    pass


class UserModelPersistenceError(RuntimeError):
    pass


def _last_four(api_key: str) -> str:
    return api_key[-4:] if len(api_key) >= 4 else api_key


def _normalize_supported_reasoning_efforts(values: list[str] | None) -> list[str] | None:
    """Lower-case, trim and de-duplicate the declared effort allow-list."""
    if not values:
        return None
    normalized: list[str] = []
    seen: set[str] = set()
    for raw in values:
        label = str(raw).strip().lower()
        if label and label not in seen:
            seen.add(label)
            normalized.append(label)
    return normalized or None


def _resolve_default_max_tokens(supports_thinking: bool) -> int:
    """Return the configured output budget for a per-user model.

    Falls back to the historical 8192 when the config file predates
    ``model_defaults`` (or when the config cannot be loaded).
    """
    defaults = getattr(get_app_config(), "model_defaults", None)
    if defaults is None:
        return 16384 if supports_thinking else 8192
    return int(defaults.thinking_max_tokens if supports_thinking else defaults.default_max_tokens)


def _apply_default_max_tokens(kwargs: dict[str, Any], *, supports_thinking: bool) -> None:
    """Inject the fallback budget without overriding an explicit value."""
    kwargs.setdefault("max_tokens", _resolve_default_max_tokens(supports_thinking))


def _record_from_row(row: dict[str, Any]) -> UserModelRecord:
    return UserModelRecord(
        id=row["id"],
        user_id=row["user_id"],
        name=row["name"],
        display_name=row.get("display_name"),
        provider=row["provider"],
        model=row["model"],
        base_url=row.get("base_url"),
        enabled=bool(row.get("enabled", True)),
        supports_thinking=bool(row.get("supports_thinking", False)),
        supports_reasoning_effort=bool(row.get("supports_reasoning_effort", False)),
        thinking_protocol=row.get("thinking_protocol") or "none",
        has_api_key=bool(row.get("api_key_ref")),
        api_key_last_four=row.get("api_key_last_four"),
        created_at=row.get("created_at").isoformat() if row.get("created_at") else None,
        updated_at=row.get("updated_at").isoformat() if row.get("updated_at") else None,
    )


def to_model_config(row: dict[str, Any], *, secret_store: ModelSecretStore | None = None) -> ModelConfig:
    provider = row["provider"]
    if provider not in PROVIDER_USE_MAP:
        raise UserModelValidationError(f"Unsupported provider: {provider}")

    kwargs: dict[str, Any] = {
        "name": row["name"],
        "display_name": row.get("display_name") or row["name"],
        "use": PROVIDER_USE_MAP[provider],
        "model": row["model"],
    }
    base_url = (row.get("base_url") or "").strip()
    if base_url:
        kwargs["base_url"] = base_url

    api_key_ref = row.get("api_key_ref")
    if api_key_ref:
        store = secret_store or ModelSecretStore()
        kwargs["api_key"] = store.decrypt_api_key(api_key_ref)

    # Published Runs need an enforceable output cap on the model instance.
    # Anthropic requires max_tokens; OpenAI-compatible gateways (openai/gaia)
    # get the same default so TokenUsageMiddleware can min(remaining, cap).
    # Thinking models receive a larger budget because reasoning tokens and the
    # answer share the same completion cap.
    supports_thinking = bool(row.get("supports_thinking", True))
    _apply_default_max_tokens(kwargs, supports_thinking=supports_thinking)

    kwargs["supports_thinking"] = supports_thinking
    kwargs["supports_reasoning_effort"] = bool(row.get("supports_reasoning_effort", True))

    supported_efforts = _normalize_supported_reasoning_efforts(row.get("supported_reasoning_efforts"))
    if supported_efforts:
        kwargs["supported_reasoning_efforts"] = supported_efforts

    protocol = row.get("thinking_protocol") or "none"
    protocol_settings = _THINKING_PROTOCOL_SETTINGS.get(protocol)
    if protocol_settings is not None:
        if not supports_thinking:
            _warn_protocol_conflict(row["name"], protocol)
        elif PROVIDER_USE_MAP[provider] != "langchain_openai:ChatOpenAI":
            logger.warning(
                "User model %r has thinking_protocol=%r but provider %r does not use ChatOpenAI; "
                "thinking parameters will not be sent.",
                row["name"],
                protocol,
                provider,
            )
        else:
            enabled_settings, disabled_settings = protocol_settings
            kwargs["when_thinking_enabled"] = enabled_settings
            kwargs["when_thinking_disabled"] = disabled_settings

    return ModelConfig(**kwargs)


def _warn_protocol_conflict(name: str, protocol: str) -> None:
    logger.warning(
        "User model %r has thinking_protocol=%r but supports_thinking is false; "
        "no thinking parameters will be sent to the provider.",
        name,
        protocol,
    )


class UserModelService:
    def __init__(self, repository: UserModelRepository, *, secret_store: ModelSecretStore | None = None) -> None:
        self._repo = repository
        self._secrets = secret_store or ModelSecretStore()

    async def list_models(self, user_id: str) -> list[UserModelRecord]:
        rows = await self._repo.list_for_user(user_id)
        return [_record_from_row(row) for row in rows]

    async def create_model(self, user_id: str, payload: UserModelCreateRequest) -> UserModelRecord:
        name = payload.name.strip()
        # 未显式声明能力时，默认值按 provider/协议组合的真实能力决定，
        # 避免新模型默认打开一个发不出去的开关。
        can_send_thinking = _can_send_thinking(payload.provider, payload.thinking_protocol)
        can_send_effort = _can_send_reasoning_effort(payload.provider)
        supports_thinking = (
            payload.supports_thinking if payload.supports_thinking is not None else can_send_thinking
        )
        supports_reasoning_effort = (
            payload.supports_reasoning_effort
            if payload.supports_reasoning_effort is not None
            else can_send_effort
        )
        supports_thinking, supports_reasoning_effort, warnings = _normalize_capability_flags(
            payload.provider,
            payload.thinking_protocol,
            supports_thinking,
            supports_reasoning_effort,
            name=name,
        )
        values: dict[str, Any] = {
            "user_id": user_id,
            "name": name,
            "display_name": payload.display_name.strip() if payload.display_name else None,
            "provider": payload.provider,
            "model": payload.model.strip(),
            "base_url": (payload.base_url or DEFAULT_BASE_URLS[payload.provider]).strip() or None,
            "enabled": payload.enabled,
            "supports_thinking": supports_thinking,
            "supports_reasoning_effort": supports_reasoning_effort,
            "thinking_protocol": payload.thinking_protocol,
        }
        api_key = (payload.api_key or "").strip()
        if api_key:
            values["api_key_ref"] = self._secrets.encrypt_api_key(api_key)
            values["api_key_last_four"] = _last_four(api_key)
        if values["thinking_protocol"] != "none" and not values["supports_thinking"]:
            _warn_protocol_conflict(values["name"], values["thinking_protocol"])
        try:
            row = await self._repo.create(values)
        except ValueError as exc:
            raise UserModelValidationError(str(exc)) from exc
        invalidate_user_model_cache(user_id)
        return _record_from_row(row).model_copy(update={"capability_warnings": warnings})

    async def update_model(self, user_id: str, model_id: str, payload: UserModelUpdateRequest) -> UserModelRecord:
        existing = await self._repo.get(model_id, user_id=user_id)
        if existing is None:
            raise UserModelNotFoundError(f"Model {model_id!r} not found")

        values: dict[str, Any] = {}
        if payload.name is not None:
            values["name"] = payload.name.strip()
        if payload.display_name is not None:
            values["display_name"] = payload.display_name.strip() or None
        if payload.provider is not None:
            values["provider"] = payload.provider
        if payload.model is not None:
            values["model"] = payload.model.strip()
        if payload.base_url is not None:
            values["base_url"] = payload.base_url.strip() or None
        if payload.enabled is not None:
            values["enabled"] = payload.enabled
        if payload.thinking_protocol is not None:
            values["thinking_protocol"] = payload.thinking_protocol

        # 保留用户选择的能力开关；provider/协议无法下发时只返回警告，
        # 实际参数发送由 create_chat_model 决定。
        provider = str(values.get("provider") or existing["provider"])
        effective_name = str(values.get("name") or existing["name"])
        effective_protocol = str(
            values.get("thinking_protocol") or existing.get("thinking_protocol") or "none"
        )
        effective_thinking = (
            payload.supports_thinking
            if payload.supports_thinking is not None
            else bool(existing.get("supports_thinking", False))
        )
        effective_effort = (
            payload.supports_reasoning_effort
            if payload.supports_reasoning_effort is not None
            else bool(existing.get("supports_reasoning_effort", False))
        )
        supports_thinking, supports_reasoning_effort, warnings = _normalize_capability_flags(
            provider,
            effective_protocol,
            effective_thinking,
            effective_effort,
            name=effective_name,
        )
        values["supports_thinking"] = supports_thinking
        values["supports_reasoning_effort"] = supports_reasoning_effort

        if values.get("thinking_protocol", existing.get("thinking_protocol") or "none") != "none" and not values[
            "supports_thinking"
        ]:
            _warn_protocol_conflict(
                effective_name,
                str(values.get("thinking_protocol") or existing.get("thinking_protocol") or "none"),
            )

        api_key = payload.api_key
        if api_key is not None:
            if api_key == MASKED_API_KEY or api_key == "":
                pass
            else:
                values["api_key_ref"] = self._secrets.encrypt_api_key(api_key.strip())
                values["api_key_last_four"] = _last_four(api_key.strip())

        try:
            row = await self._repo.update(model_id, values, user_id=user_id)
        except ValueError as exc:
            raise UserModelValidationError(str(exc)) from exc
        if row is None:
            raise UserModelNotFoundError(f"Model {model_id!r} not found")
        invalidate_user_model_cache(user_id)
        return _record_from_row(row).model_copy(update={"capability_warnings": warnings})

    async def learn_supported_reasoning_efforts(
        self,
        user_id: str,
        name: str,
        efforts: list[str],
    ) -> list[str] | None:
        """Persist an allow-list learned from a provider 400 response.

        Returns the effective allow-list (already stored values win over the
        newly observed ones), or ``None`` when no matching user model exists.
        """
        normalized = _normalize_supported_reasoning_efforts(efforts)
        if not normalized:
            return None

        rows = await self._repo.list_for_user(user_id)
        row = next((item for item in rows if item.get("name") == name), None)
        if row is None:
            return None

        existing = _normalize_supported_reasoning_efforts(row.get("supported_reasoning_efforts"))
        if existing:
            return existing

        updated = await self._repo.update(
            row["id"],
            {"supported_reasoning_efforts": normalized},
            user_id=user_id,
        )
        if updated is None:
            return None
        invalidate_user_model_cache(user_id)
        return _normalize_supported_reasoning_efforts(updated.get("supported_reasoning_efforts"))

    async def delete_model(self, user_id: str, model_id: str) -> None:
        deleted = await self._repo.delete(model_id, user_id=user_id)
        if not deleted:
            raise UserModelNotFoundError(f"Model {model_id!r} not found")
        invalidate_user_model_cache(user_id)

    async def list_model_configs(self, user_id: str, *, include_disabled: bool = False) -> list[ModelConfig]:
        rows = await self._repo.list_for_user(user_id, include_disabled=include_disabled)
        configs: list[ModelConfig] = []
        for row in rows:
            if not include_disabled and not row.get("enabled", True):
                continue
            try:
                configs.append(to_model_config(row, secret_store=self._secrets))
            except Exception:
                continue
        return configs


def make_user_model_service(session_factory=None) -> UserModelService:
    sf = session_factory or get_session_factory()
    if sf is None:
        raise UserModelPersistenceError("User model persistence is not available when database.backend=memory")
    return UserModelService(UserModelRepository(sf))
