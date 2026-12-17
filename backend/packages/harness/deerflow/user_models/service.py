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

_CHAT_OPENAI_USE = "langchain_openai:ChatOpenAI"

# Wire format per thinking protocol: (enabled settings, disabled settings).
# Only providers using langchain_openai:ChatOpenAI accept `extra_body`.
# The protocol itself is derived from the provider, never chosen by the user.
_THINKING_PROTOCOL_SETTINGS: dict[str, tuple[dict[str, Any], dict[str, Any]]] = {
    "qwen": (
        {"extra_body": {"chat_template_kwargs": {"enable_thinking": True}}},
        {"extra_body": {"chat_template_kwargs": {"enable_thinking": False}}},
    ),
}


def _provider_uses_chat_openai(provider: str) -> bool:
    """Whether the provider uses ``langchain_openai:ChatOpenAI``.

    Only this family accepts the ``extra_body`` / ``reasoning_effort`` fields
    that user models rely on to turn thinking on and off.
    """
    return PROVIDER_USE_MAP.get(provider) == _CHAT_OPENAI_USE


def derive_thinking_protocol(provider: str) -> str:
    """Return the thinking wire format implied by the provider.

    The protocol used to be a user-selectable field, which let rows store a
    combination the provider could never honour (e.g. anthropic + qwen) and
    then fail silently. It is now a provider property: OpenAI-compatible
    gateways get the vLLM/Qwen ``enable_thinking`` switch, every other family
    keeps the provider defaults.
    """
    return "qwen" if _provider_uses_chat_openai(provider) else "none"


def derive_supports_reasoning_effort(provider: str) -> bool:
    """Whether ``reasoning_effort`` can reach the provider at all."""
    return _provider_uses_chat_openai(provider)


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
    provider = row["provider"]
    return UserModelRecord(
        id=row["id"],
        user_id=row["user_id"],
        name=row["name"],
        display_name=row.get("display_name"),
        provider=provider,
        model=row["model"],
        base_url=row.get("base_url"),
        enabled=bool(row.get("enabled", True)),
        supports_thinking=bool(row.get("supports_thinking", False)),
        # Derived capabilities are reported as they will behave at runtime
        # instead of echoing whatever a legacy row happens to store.
        supports_reasoning_effort=derive_supports_reasoning_effort(provider),
        supports_vision=bool(row.get("supports_vision", False)),
        thinking_protocol=derive_thinking_protocol(provider),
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
    # Default matches the column default (false): an undeclared row is not
    # allowed to send thinking parameters.
    supports_thinking = bool(row.get("supports_thinking", False))
    _apply_default_max_tokens(kwargs, supports_thinking=supports_thinking)

    kwargs["supports_thinking"] = supports_thinking
    # `reasoning_effort` is only deliverable on the ChatOpenAI family; the
    # legacy column is not authoritative for this capability.
    kwargs["supports_reasoning_effort"] = derive_supports_reasoning_effort(provider)
    kwargs["supports_vision"] = bool(row.get("supports_vision", False))

    supported_efforts = _normalize_supported_reasoning_efforts(row.get("supported_reasoning_efforts"))
    if supported_efforts:
        kwargs["supported_reasoning_efforts"] = supported_efforts

    # The thinking wire format follows the provider (see
    # `derive_thinking_protocol`); the stored `thinking_protocol` column is
    # ignored so a legacy row cannot produce an unsendable combination.
    protocol_settings = _THINKING_PROTOCOL_SETTINGS.get(derive_thinking_protocol(provider))
    if protocol_settings is None:
        # e.g. Anthropic: thinking is a native `thinking` field that per-user
        # models do not configure, so there is nothing to send. This is the
        # expected behaviour, not a misconfiguration.
        logger.debug(
            "User model %r: provider %r has no chat_template_kwargs thinking switch; "
            "no thinking parameters will be sent.",
            row["name"],
            provider,
        )
    elif not supports_thinking:
        logger.debug(
            "User model %r: thinking is disabled; no thinking parameters will be sent.",
            row["name"],
        )
    else:
        enabled_settings, disabled_settings = protocol_settings
        kwargs["when_thinking_enabled"] = enabled_settings
        kwargs["when_thinking_disabled"] = disabled_settings

    return ModelConfig(**kwargs)


class UserModelService:
    def __init__(self, repository: UserModelRepository, *, secret_store: ModelSecretStore | None = None) -> None:
        self._repo = repository
        self._secrets = secret_store or ModelSecretStore()

    async def list_models(self, user_id: str) -> list[UserModelRecord]:
        rows = await self._repo.list_for_user(user_id)
        return [_record_from_row(row) for row in rows]

    async def create_model(self, user_id: str, payload: UserModelCreateRequest) -> UserModelRecord:
        name = payload.name.strip()
        # 未显式声明「支持思考」时，默认值按 provider 的真实能力决定，
        # 避免新模型默认打开一个发不出去的开关。推理力度与思考协议由
        # provider 推导，请求里的旧字段一律忽略。
        supports_thinking = (
            payload.supports_thinking
            if payload.supports_thinking is not None
            else _provider_uses_chat_openai(payload.provider)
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
            "supports_reasoning_effort": derive_supports_reasoning_effort(payload.provider),
            "supports_vision": bool(payload.supports_vision),
        }
        api_key = (payload.api_key or "").strip()
        if api_key:
            values["api_key_ref"] = self._secrets.encrypt_api_key(api_key)
            values["api_key_last_four"] = _last_four(api_key)
        try:
            row = await self._repo.create(values)
        except ValueError as exc:
            raise UserModelValidationError(str(exc)) from exc
        invalidate_user_model_cache(user_id)
        return _record_from_row(row)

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

        # 「支持思考」仍是用户开关；推理力度与思考协议由 provider 推导，
        # 请求里的旧字段一律忽略（老客户端不会 400）。
        if payload.supports_thinking is not None:
            values["supports_thinking"] = payload.supports_thinking
        if payload.supports_vision is not None:
            values["supports_vision"] = payload.supports_vision
        provider = str(values.get("provider") or existing["provider"])
        values["supports_reasoning_effort"] = derive_supports_reasoning_effort(provider)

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
        return _record_from_row(row)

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
