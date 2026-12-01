import logging
from types import SimpleNamespace

import pytest

from deerflow.skills import installer
from deerflow.skills.security_report import STATUS_PASSED
from deerflow.skills.security_scanner import (
    _extract_json_object,
    get_effective_scan_model_name,
    resolve_creator_scan_model,
    scan_skill_content,
)


def _make_env(monkeypatch, response_content):
    config = SimpleNamespace(skill_evolution=SimpleNamespace(moderation_model_name=None))
    fake_response = SimpleNamespace(content=response_content)

    class FakeModel:
        async def ainvoke(self, *args, **kwargs):
            self.args = args
            self.kwargs = kwargs
            return fake_response

    model = FakeModel()
    monkeypatch.setattr("deerflow.skills.security_scanner.get_app_config", lambda: config)
    monkeypatch.setattr("deerflow.skills.security_scanner.create_chat_model", lambda **kwargs: model)
    return model


SKILL_CONTENT = "---\nname: demo-skill\ndescription: demo\n---\n"


# --- _extract_json_object unit tests ---


def test_extract_json_plain():
    assert _extract_json_object('{"decision":"allow","reason":"ok"}') == {"decision": "allow", "reason": "ok"}


def test_extract_json_markdown_fence():
    raw = '```json\n{"decision": "allow", "reason": "ok"}\n```'
    assert _extract_json_object(raw) == {"decision": "allow", "reason": "ok"}


def test_extract_json_fence_no_language():
    raw = '```\n{"decision": "allow", "reason": "ok"}\n```'
    assert _extract_json_object(raw) == {"decision": "allow", "reason": "ok"}


def test_extract_json_prose_wrapped():
    raw = 'Looking at this content I conclude: {"decision": "allow", "reason": "clean"} and that is final.'
    assert _extract_json_object(raw) == {"decision": "allow", "reason": "clean"}


def test_extract_json_nested_braces_in_reason():
    raw = '{"decision": "allow", "reason": "no issues with {placeholder} found"}'
    assert _extract_json_object(raw) == {"decision": "allow", "reason": "no issues with {placeholder} found"}


def test_extract_json_nested_braces_code_snippet():
    raw = 'Here is my review: {"decision": "block", "reason": "contains {\\"x\\": 1} code injection"}'
    assert _extract_json_object(raw) == {"decision": "block", "reason": 'contains {"x": 1} code injection'}


def test_extract_json_returns_none_for_garbage():
    assert _extract_json_object("no json here") is None


def test_extract_json_returns_none_for_unclosed_brace():
    assert _extract_json_object('{"decision": "allow"') is None


# --- scan_skill_content integration tests ---


@pytest.mark.anyio
async def test_scan_skill_content_passes_run_name_to_model(monkeypatch):
    model = _make_env(monkeypatch, '{"decision":"allow","reason":"ok"}')
    result = await scan_skill_content(SKILL_CONTENT, executable=False)
    assert result.decision == "allow"
    assert model.kwargs["config"] == {"run_name": "security_agent"}


@pytest.mark.anyio
async def test_scan_skill_content_degrades_when_model_unavailable(monkeypatch):
    config = SimpleNamespace(skill_evolution=SimpleNamespace(moderation_model_name=None))
    monkeypatch.setattr("deerflow.skills.security_scanner.get_app_config", lambda: config)
    monkeypatch.setattr("deerflow.skills.security_scanner.create_chat_model", lambda **kwargs: (_ for _ in ()).throw(RuntimeError("boom")))

    result = await scan_skill_content(SKILL_CONTENT, executable=False)

    assert result.decision == "warn"
    assert result.skipped is True
    assert "unavailable" in result.reason


@pytest.mark.anyio
async def test_scan_allows_markdown_fenced_response(monkeypatch):
    _make_env(monkeypatch, '```json\n{"decision": "allow", "reason": "clean"}\n```')
    result = await scan_skill_content(SKILL_CONTENT, executable=False)
    assert result.decision == "allow"
    assert result.reason == "clean"


@pytest.mark.anyio
async def test_scan_normalizes_decision_case(monkeypatch):
    _make_env(monkeypatch, '{"decision": "Allow", "reason": "looks fine"}')
    result = await scan_skill_content(SKILL_CONTENT, executable=False)
    assert result.decision == "allow"


@pytest.mark.anyio
async def test_scan_normalizes_uppercase_decision(monkeypatch):
    _make_env(monkeypatch, '{"decision": "BLOCK", "reason": "dangerous"}')
    result = await scan_skill_content(SKILL_CONTENT, executable=False)
    assert result.decision == "block"


@pytest.mark.anyio
async def test_scan_parses_category_and_line(monkeypatch):
    _make_env(
        monkeypatch,
        '{"decision":"block","category":"hardcoded_credential","line":2,"reason":"secret on line 2"}',
    )
    result = await scan_skill_content(SKILL_CONTENT, executable=False)

    assert (result.decision, result.category, result.line) == ("block", "hardcoded_credential", 2)


@pytest.mark.anyio
async def test_scan_normalises_unknown_category_and_bogus_line(monkeypatch):
    _make_env(monkeypatch, '{"decision":"warn","category":"made up","line":9999,"reason":"x"}')
    result = await scan_skill_content(SKILL_CONTENT, executable=False)

    assert result.category == "other"
    assert result.line is None


@pytest.mark.anyio
async def test_scan_rejects_boolean_line(monkeypatch):
    _make_env(monkeypatch, '{"decision":"warn","category":"other","line":true,"reason":"x"}')
    result = await scan_skill_content(SKILL_CONTENT, executable=False)

    assert result.line is None


@pytest.mark.anyio
async def test_scan_logs_category_and_line_but_never_reason(monkeypatch, caplog):
    _make_env(
        monkeypatch,
        '{"decision":"block","category":"exfiltration","line":2,"reason":"QUOTED SECRET TEXT"}',
    )
    with caplog.at_level(logging.INFO, logger="deerflow.skills.security_scanner"):
        result = await scan_skill_content(SKILL_CONTENT, executable=False)

    assert result.reason == "QUOTED SECRET TEXT"
    logged = " ".join(record.getMessage() for record in caplog.records)
    assert "category=exfiltration" in logged
    assert "line=2" in logged
    assert "QUOTED SECRET TEXT" not in logged


@pytest.mark.anyio
async def test_scan_handles_nested_braces_in_reason(monkeypatch):
    _make_env(monkeypatch, '{"decision": "allow", "reason": "no issues with {placeholder}"}')
    result = await scan_skill_content(SKILL_CONTENT, executable=False)
    assert result.decision == "allow"
    assert "{placeholder}" in result.reason


@pytest.mark.anyio
async def test_scan_handles_prose_wrapped_json(monkeypatch):
    _make_env(monkeypatch, 'I reviewed the content: {"decision": "allow", "reason": "safe"}\nDone.')
    result = await scan_skill_content(SKILL_CONTENT, executable=False)
    assert result.decision == "allow"


# --- creator-model resolution / fallback ---


def _config_with_models(names=("system-model",), moderation=None):
    models = [SimpleNamespace(name=name) for name in names]
    return SimpleNamespace(
        models=models,
        skill_evolution=SimpleNamespace(moderation_model_name=moderation),
        get_model_config=lambda name: next((model for model in models if model.name == name), None),
    )


def test_effective_scan_model_name_prefers_moderation_then_first_model():
    assert get_effective_scan_model_name(_config_with_models(("system-model",), moderation="mod")) == "mod"
    assert get_effective_scan_model_name(_config_with_models(("system-model",))) == "system-model"


@pytest.mark.anyio
async def test_resolve_creator_scan_model_prefers_newest_custom_model(monkeypatch):
    config = _config_with_models(("system-model", "newest", "older"))

    async def _load(user_id: str):
        return [SimpleNamespace(name="newest"), SimpleNamespace(name="older")]

    monkeypatch.setattr("deerflow.config.effective_config.load_user_model_configs", _load)

    assert await resolve_creator_scan_model("user-1", config) == ("newest", "creator", True)


@pytest.mark.anyio
async def test_resolve_creator_scan_model_uses_system_without_custom_models(monkeypatch):
    config = _config_with_models(("system-model",))

    async def _load(user_id: str):
        return []

    monkeypatch.setattr("deerflow.config.effective_config.load_user_model_configs", _load)

    assert await resolve_creator_scan_model("user-1", config) == (None, "system", False)
    assert await resolve_creator_scan_model("default", config) == (None, "system", False)


@pytest.mark.anyio
async def test_resolve_creator_scan_model_skips_models_missing_from_config(monkeypatch):
    config = _config_with_models(("system-model",))

    async def _load(user_id: str):
        return [SimpleNamespace(name="stale-model")]

    monkeypatch.setattr("deerflow.config.effective_config.load_user_model_configs", _load)

    assert await resolve_creator_scan_model("user-1", config) == (None, "system", False)


def test_build_scan_model_falls_back_to_system_when_creator_unavailable(monkeypatch):
    config = _config_with_models(("system-model",))
    calls: list[str | None] = []

    def _create(app_config=None, model_name=None):
        calls.append(model_name)
        if model_name:
            raise installer.SkillScanModelError("quota", model_name=model_name)
        return object()

    monkeypatch.setattr(installer, "create_scan_model", _create)

    model, source = installer._build_scan_model(config, "my-model", "demo", allow_system_fallback=True)

    assert model is not None
    assert source == "system_fallback"
    assert calls == ["my-model", None]


def test_build_scan_model_degrades_when_creator_unavailable_without_fallback(monkeypatch):
    config = _config_with_models(("system-model",))
    calls: list[str | None] = []

    def _create(app_config=None, model_name=None):
        calls.append(model_name)
        raise installer.SkillScanModelError("quota", model_name=model_name)

    monkeypatch.setattr(installer, "create_scan_model", _create)

    model, source = installer._build_scan_model(config, "my-model", "demo", allow_system_fallback=False)

    assert model is None
    assert source == "unavailable"
    assert calls == ["my-model"]


@pytest.mark.anyio
async def test_screen_archive_retries_with_system_model_after_call_failure(tmp_path, monkeypatch):
    skill_dir = tmp_path / "demo-skill"
    skill_dir.mkdir()
    (skill_dir / "SKILL.md").write_text("---\nname: demo-skill\ndescription: demo\n---\n", encoding="utf-8")
    config = _config_with_models(("system-model",))
    calls: list[str | None] = []

    class _FailingModel:
        async def ainvoke(self, *args, **kwargs):
            raise RuntimeError("429 quota exceeded")

    class _AllowingModel:
        async def ainvoke(self, *args, **kwargs):
            return SimpleNamespace(content='{"decision":"allow","reason":"ok"}')

    def _create(app_config=None, model_name=None):
        calls.append(model_name)
        return _FailingModel() if model_name else _AllowingModel()

    monkeypatch.setattr(installer, "create_scan_model", _create)

    outcome = await installer._screen_skill_archive_contents(
        skill_dir,
        "demo-skill",
        model_name="my-model",
        app_config=config,
        allow_system_fallback=True,
    )

    assert outcome.status == STATUS_PASSED
    assert outcome.scan_model == "system-model"
    assert outcome.scan_model_source == "system_fallback"
    assert calls == ["my-model", None]


@pytest.mark.anyio
async def test_scan_distinguishes_unparseable_from_unavailable(monkeypatch):
    _make_env(monkeypatch, "I can't decide, this is just prose without any JSON at all.")
    result = await scan_skill_content(SKILL_CONTENT, executable=False)
    assert result.decision == "warn"
    assert result.skipped is True
    assert "unparseable" in result.reason


@pytest.mark.anyio
async def test_scan_distinguishes_unparseable_executable(monkeypatch):
    _make_env(monkeypatch, "no json here")
    result = await scan_skill_content(SKILL_CONTENT, executable=True)
    # Advisory only: unparseable output never blocks, even for executables.
    assert result.decision == "warn"
    assert result.skipped is True
    assert "unparseable" in result.reason


@pytest.mark.anyio
async def test_scan_parses_qwen_thinking_block_content(monkeypatch):
    # Anthropic-protocol Qwen deployments return the answer inside a
    # non-standard "thinking" block: {"type": "thinking", "thinking": null, "text": ANSWER}.
    _make_env(
        monkeypatch,
        [{"type": "thinking", "thinking": None, "text": '{"decision":"allow","reason":"clean"}', "index": 0}],
    )
    result = await scan_skill_content(SKILL_CONTENT, executable=False)
    assert result.decision == "allow"
    assert result.reason == "clean"


@pytest.mark.anyio
async def test_scan_parses_anthropic_text_blocks(monkeypatch):
    _make_env(
        monkeypatch,
        [
            {"type": "text", "text": '{"decision":"block",', "index": 0},
            {"type": "text", "text": '"category":"exfiltration","line":2,"reason":"curl secret"}', "index": 1},
        ],
    )
    result = await scan_skill_content(SKILL_CONTENT, executable=False)
    assert result.decision == "block"
    assert result.category == "exfiltration"
    assert result.line == 2


@pytest.mark.anyio
async def test_scan_warns_when_block_content_has_no_text(monkeypatch):
    _make_env(monkeypatch, [{"type": "tool_use", "input": {"a": 1}}])
    result = await scan_skill_content(SKILL_CONTENT, executable=False)
    assert result.decision == "warn"
    assert result.skipped is True
    assert "unparseable" in result.reason
