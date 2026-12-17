from __future__ import annotations

from types import SimpleNamespace

import pytest
import pytest_asyncio
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from deerflow.config.app_config import ModelDefaultsConfig
from deerflow.config.effective_config import invalidate_user_model_cache, merge_model_configs, reset_user_model_cache_for_tests
from deerflow.config.model_config import ModelConfig
from deerflow.persistence.base import Base
from deerflow.persistence.user_model import UserModelRepository
from deerflow.user_models import service as user_models_service
from deerflow.user_models.schemas import MASKED_API_KEY, UserModelCreateRequest, UserModelUpdateRequest
from deerflow.user_models.secrets import ModelSecretStore
from deerflow.user_models.service import UserModelService, to_model_config


@pytest.fixture(autouse=True)
def _clear_user_model_cache():
    reset_user_model_cache_for_tests()
    yield
    reset_user_model_cache_for_tests()


@pytest_asyncio.fixture()
async def user_model_service(tmp_path):
    engine = create_async_engine(f"sqlite+aiosqlite:///{tmp_path / 'user_models_service.db'}")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    secret_store = ModelSecretStore()
    service = UserModelService(UserModelRepository(async_sessionmaker(engine, expire_on_commit=False)), secret_store=secret_store)
    try:
        yield service, secret_store
    finally:
        await engine.dispose()


@pytest.mark.asyncio
async def test_user_model_service_encrypts_api_key_and_masks_response(user_model_service):
    service, secret_store = user_model_service
    created = await service.create_model(
        "user-a",
        UserModelCreateRequest(
            name="my-claude",
            display_name="My Claude",
            provider="anthropic",
            model="claude-3-5-sonnet-20241022",
            base_url="https://api.anthropic.com",
            api_key="sk-ant-test-key",
        ),
    )

    assert created.has_api_key is True
    assert created.api_key_last_four == "-key"
    assert "sk-ant" not in created.model_dump_json()

    row = await service._repo.get(created.id, user_id="user-a")
    assert row is not None
    assert secret_store.decrypt_api_key(row["api_key_ref"]) == "sk-ant-test-key"


@pytest.mark.asyncio
async def test_user_model_service_update_preserves_api_key_when_masked(user_model_service):
    service, _secret_store = user_model_service
    created = await service.create_model(
        "user-a",
        UserModelCreateRequest(
            name="my-gpt4o",
            provider="openai",
            model="gpt-4o",
            api_key="sk-test-key-1234",
        ),
    )

    before = await service._repo.get(created.id, user_id="user-a")
    updated = await service.update_model(
        "user-a",
        created.id,
        UserModelUpdateRequest(display_name="Updated", api_key=MASKED_API_KEY),
    )
    after = await service._repo.get(created.id, user_id="user-a")

    assert updated.display_name == "Updated"
    assert after["api_key_ref"] == before["api_key_ref"]


def test_to_model_config_maps_provider_to_use():
    row = {
        "name": "my-openai",
        "display_name": "My OpenAI",
        "provider": "openai",
        "model": "gpt-4o",
        "base_url": "https://example.com/v1",
        "api_key_ref": ModelSecretStore().encrypt_api_key("sk-test"),
    }
    config = to_model_config(row, secret_store=ModelSecretStore())
    assert config.use == "langchain_openai:ChatOpenAI"
    assert config.model == "gpt-4o"
    assert config.base_url == "https://example.com/v1"
    assert config.api_key == "sk-test"
    # supports_thinking defaults to the table default (False), so an undeclared
    # row gets the plain output budget.
    assert config.max_tokens == 8192


def test_to_model_config_maps_gaia_to_openai_use():
    row = {
        "name": "yumcode-pro",
        "display_name": "Yumcode Pro",
        "provider": "gaia",
        "model": "yumcode-pro",
        "base_url": "http://api.llm.prd.yumc.local/v1",
        "api_key_ref": ModelSecretStore().encrypt_api_key("sk-gaia"),
    }
    config = to_model_config(row, secret_store=ModelSecretStore())
    assert config.use == "langchain_openai:ChatOpenAI"
    assert config.model == "yumcode-pro"
    assert config.base_url == "http://api.llm.prd.yumc.local/v1"
    assert config.api_key == "sk-gaia"
    assert config.max_tokens == 8192
    assert config.supports_thinking is False
    # reasoning effort is derived from the provider, not from stored values.
    assert config.supports_reasoning_effort is True


@pytest.mark.asyncio
async def test_user_model_service_persists_capability_flags(user_model_service):
    service, _secret_store = user_model_service
    created = await service.create_model(
        "user-a",
        UserModelCreateRequest(
            name="capable-model",
            provider="openai",
            model="gpt-4o",
            supports_thinking=False,
        ),
    )

    assert created.supports_thinking is False
    assert created.supports_reasoning_effort is True

    configs = await service.list_model_configs("user-a")
    assert configs[0].supports_thinking is False
    assert configs[0].supports_reasoning_effort is True

    updated = await service.update_model(
        "user-a",
        created.id,
        UserModelUpdateRequest(supports_thinking=True),
    )
    assert updated.supports_thinking is True
    assert updated.supports_reasoning_effort is True


def test_to_model_config_defaults_to_no_thinking_settings():
    row = {
        "name": "plain-openai",
        "provider": "openai",
        "model": "gpt-4o",
        "base_url": "https://example.com/v1",
        "api_key_ref": ModelSecretStore().encrypt_api_key("sk-test"),
    }
    config = to_model_config(row, secret_store=ModelSecretStore())
    assert config.when_thinking_enabled is None
    assert config.when_thinking_disabled is None


def test_to_model_config_derives_qwen_protocol_for_openai_family():
    """The OpenAI family always gets the vLLM switch; the stored column is ignored."""
    row = {
        "name": "yumcode-pro",
        "provider": "gaia",
        "model": "qwen3.6-27b",
        "base_url": "http://api.llm.prd.yumc.local/v1",
        "api_key_ref": ModelSecretStore().encrypt_api_key("sk-gaia"),
        "supports_thinking": True,
        "thinking_protocol": "none",
    }
    config = to_model_config(row, secret_store=ModelSecretStore())
    assert config.when_thinking_enabled == {"extra_body": {"chat_template_kwargs": {"enable_thinking": True}}}
    assert config.when_thinking_disabled == {"extra_body": {"chat_template_kwargs": {"enable_thinking": False}}}


def test_to_model_config_skips_thinking_settings_when_disabled():
    row = {
        "name": "yumcode-pro",
        "provider": "gaia",
        "model": "qwen3.6-27b",
        "api_key_ref": ModelSecretStore().encrypt_api_key("sk-gaia"),
        "thinking_protocol": "qwen",
        "supports_thinking": False,
    }
    config = to_model_config(row, secret_store=ModelSecretStore())
    assert config.supports_thinking is False
    assert config.when_thinking_enabled is None
    assert config.when_thinking_disabled is None


def test_to_model_config_anthropic_legacy_protocol_is_ignored(caplog):
    """A legacy anthropic row with thinking_protocol="qwen" must not warn.

    anthropic has no chat_template_kwargs switch, so no thinking settings are
    emitted; this is the derived behaviour, not a misconfiguration, therefore
    it is logged at debug level only.
    """
    row = {
        "name": "legacy-claude",
        "provider": "anthropic",
        "model": "claude-3-5-sonnet-20241022",
        "api_key_ref": ModelSecretStore().encrypt_api_key("sk-ant"),
        "thinking_protocol": "qwen",
        "supports_thinking": True,
    }
    with caplog.at_level("WARNING", logger="deerflow.user_models.service"):
        config = to_model_config(row, secret_store=ModelSecretStore())

    assert config.use == "langchain_anthropic:ChatAnthropic"
    assert config.when_thinking_enabled is None
    assert config.when_thinking_disabled is None
    assert config.supports_thinking is True
    assert config.supports_reasoning_effort is False
    assert [record for record in caplog.records if record.name == "deerflow.user_models.service"] == []


def test_to_model_config_passes_supports_vision():
    row = {
        "name": "vision-model",
        "provider": "gaia",
        "model": "qwen3.6-vl",
        "api_key_ref": ModelSecretStore().encrypt_api_key("sk-gaia"),
        "supports_vision": True,
    }
    assert to_model_config(row, secret_store=ModelSecretStore()).supports_vision is True

    row["supports_vision"] = False
    assert to_model_config(row, secret_store=ModelSecretStore()).supports_vision is False


@pytest.mark.asyncio
async def test_legacy_thinking_protocol_payload_is_ignored(user_model_service):
    """Old clients may still send thinking_protocol; it must be accepted and ignored."""
    service, _secret_store = user_model_service
    created = await service.create_model(
        "user-a",
        UserModelCreateRequest(
            name="yumcode-pro",
            provider="gaia",
            model="qwen3.6-27b",
            base_url="http://api.llm.prd.yumc.local/v1",
            api_key="sk-gaia",
            thinking_protocol="qwen",
        ),
    )
    # The response reports the derived protocol, not the stored column.
    assert created.thinking_protocol == "qwen"

    # A legacy "none" on an OpenAI-family row must not disable the derived switch.
    cleared = await service.update_model(
        "user-a",
        created.id,
        UserModelUpdateRequest(thinking_protocol="none"),
    )
    assert cleared.thinking_protocol == "qwen"

    configs = await service.list_model_configs("user-a")
    assert configs[0].when_thinking_enabled == {
        "extra_body": {"chat_template_kwargs": {"enable_thinking": True}}
    }


@pytest.mark.asyncio
async def test_create_anthropic_model_ignores_capability_payload(user_model_service):
    """anthropic cannot send effort params; the payload is ignored without warnings."""
    service, _secret_store = user_model_service
    created = await service.create_model(
        "user-a",
        UserModelCreateRequest(
            name="my-claude",
            provider="anthropic",
            model="claude-3-5-sonnet-20241022",
            supports_thinking=True,
            supports_reasoning_effort=True,
            thinking_protocol="qwen",
        ),
    )

    assert created.supports_thinking is True
    # Derived from the provider: anthropic never accepts reasoning_effort.
    assert created.supports_reasoning_effort is False
    assert created.thinking_protocol == "none"
    assert created.capability_warnings == []

    configs = await service.list_model_configs("user-a")
    assert configs[0].supports_thinking is True
    assert configs[0].supports_reasoning_effort is False
    assert configs[0].when_thinking_enabled is None


@pytest.mark.asyncio
async def test_create_openai_model_sends_thinking_without_protocol_choice(user_model_service):
    """OpenAI-compatible providers derive the qwen switch on their own."""
    service, _secret_store = user_model_service
    created = await service.create_model(
        "user-a",
        UserModelCreateRequest(
            name="qwen-openai",
            provider="openai",
            model="qwen3.6-27b",
            base_url="https://example.com/v1",
            api_key="sk-test",
        ),
    )

    assert created.supports_thinking is True
    assert created.supports_reasoning_effort is True
    assert created.thinking_protocol == "qwen"
    assert created.capability_warnings == []

    configs = await service.list_model_configs("user-a")
    assert configs[0].when_thinking_enabled == {
        "extra_body": {"chat_template_kwargs": {"enable_thinking": True}}
    }


@pytest.mark.asyncio
async def test_create_defaults_follow_provider_capability(user_model_service):
    """Omitted capability flags default to whether the provider can send them."""
    service, _secret_store = user_model_service
    anthropic = await service.create_model(
        "user-a",
        UserModelCreateRequest(
            name="claude-default",
            provider="anthropic",
            model="claude-3-5-sonnet-20241022",
        ),
    )
    openai = await service.create_model(
        "user-a",
        UserModelCreateRequest(
            name="gpt-default",
            provider="openai",
            model="gpt-4o",
        ),
    )

    assert anthropic.supports_thinking is False
    assert anthropic.supports_reasoning_effort is False
    assert anthropic.capability_warnings == []
    assert openai.supports_thinking is True
    assert openai.supports_reasoning_effort is True
    assert openai.capability_warnings == []


@pytest.mark.asyncio
async def test_update_anthropic_model_derives_effort_and_warns_nothing(user_model_service):
    """Switching to anthropic must drop the effort capability instead of warning."""
    service, _secret_store = user_model_service
    created = await service.create_model(
        "user-a",
        UserModelCreateRequest(
            name="my-claude",
            provider="openai",
            model="gpt-4o",
        ),
    )
    assert created.supports_reasoning_effort is True

    updated = await service.update_model(
        "user-a",
        created.id,
        UserModelUpdateRequest(
            provider="anthropic",
            supports_thinking=True,
            supports_reasoning_effort=True,
        ),
    )

    assert updated.supports_thinking is True
    assert updated.supports_reasoning_effort is False
    assert updated.thinking_protocol == "none"
    assert updated.capability_warnings == []


@pytest.mark.asyncio
async def test_create_and_update_support_vision_flag(user_model_service):
    service, _secret_store = user_model_service
    created = await service.create_model(
        "user-a",
        UserModelCreateRequest(
            name="vision-model",
            provider="gaia",
            model="qwen3.6-vl",
            base_url="http://api.llm.prd.yumc.local/v1",
            supports_vision=True,
        ),
    )
    assert created.supports_vision is True

    configs = await service.list_model_configs("user-a")
    assert configs[0].supports_vision is True

    updated = await service.update_model(
        "user-a",
        created.id,
        UserModelUpdateRequest(supports_vision=False),
    )
    assert updated.supports_vision is False
    configs = await service.list_model_configs("user-a")
    assert configs[0].supports_vision is False


@pytest.mark.asyncio
async def test_gaia_thinking_choice_is_delivered_without_warnings(user_model_service):
    """Gaia always derives the vLLM switch, so enabling thinking now really sends it."""
    service, _secret_store = user_model_service
    created = await service.create_model(
        "user-a",
        UserModelCreateRequest(
            name="gaia-thinking",
            provider="gaia",
            model="DeepSeek-V4-Flash-QSmart",
            base_url="http://api.llm.prd.yumc.local/v1",
            supports_thinking=True,
            thinking_protocol="none",
        ),
    )

    assert created.supports_thinking is True
    assert created.capability_warnings == []

    configs = await service.list_model_configs("user-a")
    assert configs[0].supports_thinking is True
    assert configs[0].when_thinking_enabled is not None


def test_merge_model_configs_appends_and_overrides_by_name():
    from deerflow.config.app_config import AppConfig
    from deerflow.config.sandbox_config import SandboxConfig

    base = AppConfig(
        sandbox=SandboxConfig(use="deerflow.sandbox.local:LocalSandboxProvider"),
        models=[
            ModelConfig(name="global", use="langchain_openai:ChatOpenAI", model="gpt-4o-mini"),
        ],
    )
    user_models = [
        ModelConfig(name="custom", use="langchain_openai:ChatOpenAI", model="gpt-4o", api_key="sk-user"),
        ModelConfig(name="global", use="langchain_openai:ChatOpenAI", model="gpt-4o", api_key="sk-override"),
    ]
    merged = merge_model_configs(base, user_models)
    names = [model.name for model in merged.models]
    assert names == ["global", "custom"]
    assert merged.get_model_config("global").api_key == "sk-override"
    assert merged.get_model_config("custom").api_key == "sk-user"


def test_invalidate_user_model_cache_clears_entry():
    from deerflow.config import effective_config

    effective_config._user_model_cache["user-a"] = (0.0, [])
    invalidate_user_model_cache("user-a")
    assert "user-a" not in effective_config._user_model_cache


@pytest.mark.asyncio
async def test_learn_supported_reasoning_efforts_persists_and_is_sticky(user_model_service):
    """Auto-learned allow-lists land on the row and are never overwritten later."""
    service, _secret_store = user_model_service
    created = await service.create_model(
        "user-a",
        UserModelCreateRequest(
            name="strict-model",
            provider="openai",
            model="strict-model",
            base_url="https://example.com/v1",
        ),
    )

    learned = await service.learn_supported_reasoning_efforts(
        "user-a", "strict-model", ["xhigh", "medium", "low"]
    )
    assert learned == ["xhigh", "medium", "low"]

    configs = await service.list_model_configs("user-a")
    config = next(item for item in configs if item.name == "strict-model")
    assert config.supported_reasoning_efforts == ["xhigh", "medium", "low"]

    # A second observation must not overwrite the stored vocabulary.
    again = await service.learn_supported_reasoning_efforts("user-a", "strict-model", ["only-one"])
    assert again == ["xhigh", "medium", "low"]

    assert created.id  # row was created through the public service
    assert await service.learn_supported_reasoning_efforts("user-a", "missing", ["low", "high"]) is None


def _user_model_row(**overrides):
    row = {
        "name": "strict-model",
        "display_name": None,
        "provider": "openai",
        "model": "strict-model",
        "base_url": None,
        "supports_thinking": False,
        "supports_reasoning_effort": False,
        "supported_reasoning_efforts": None,
        "thinking_protocol": "none",
    }
    row.update(overrides)
    return row


def test_to_model_config_thinking_model_uses_thinking_budget(monkeypatch):
    monkeypatch.setattr(
        user_models_service,
        "get_app_config",
        lambda: SimpleNamespace(
            model_defaults=ModelDefaultsConfig(
                default_max_tokens=1111,
                thinking_max_tokens=2222,
            )
        ),
    )

    config = to_model_config(_user_model_row(supports_thinking=True))

    assert config.max_tokens == 2222


def test_to_model_config_non_thinking_model_uses_default_budget(monkeypatch):
    monkeypatch.setattr(
        user_models_service,
        "get_app_config",
        lambda: SimpleNamespace(
            model_defaults=ModelDefaultsConfig(
                default_max_tokens=1111,
                thinking_max_tokens=2222,
            )
        ),
    )

    config = to_model_config(_user_model_row(supports_thinking=False))

    assert config.max_tokens == 1111


def test_explicit_max_tokens_is_not_overridden(monkeypatch):
    monkeypatch.setattr(
        user_models_service,
        "get_app_config",
        lambda: SimpleNamespace(
            model_defaults=ModelDefaultsConfig(
                default_max_tokens=1111,
                thinking_max_tokens=2222,
            )
        ),
    )
    kwargs = {"max_tokens": 4096}

    user_models_service._apply_default_max_tokens(kwargs, supports_thinking=True)

    assert kwargs["max_tokens"] == 4096


def test_default_max_tokens_falls_back_when_config_missing(monkeypatch):
    monkeypatch.setattr(
        user_models_service,
        "get_app_config",
        lambda: SimpleNamespace(model_defaults=None),
    )

    assert user_models_service._resolve_default_max_tokens(False) == 8192
    assert user_models_service._resolve_default_max_tokens(True) == 16384

