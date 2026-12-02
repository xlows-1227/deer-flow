import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, call, patch

import pytest
from langchain_core.messages import AIMessage, AIMessageChunk, HumanMessage
from langchain_core.outputs import ChatGeneration, ChatResult
from langgraph.checkpoint.base import empty_checkpoint
from langgraph.checkpoint.memory import InMemorySaver

from deerflow.runtime.runs.manager import RunManager
from deerflow.runtime.runs.schemas import RunStatus
from deerflow.runtime.runs.worker import (
    RunContext,
    _agent_factory_supports_app_config,
    _build_runtime_context,
    _flash_direct_checkpoint_metadata,
    _install_runtime_context,
    _queue_flash_memory_capture,
    _rollback_to_pre_run_checkpoint,
    _should_track_run_tokens,
    _should_use_flash_direct_path,
    run_agent,
)


class FakeCheckpointer:
    def __init__(self, *, put_result):
        self.adelete_thread = AsyncMock()
        self.aput = AsyncMock(return_value=put_result)
        self.aput_writes = AsyncMock()


def _make_checkpoint(checkpoint_id: str, messages: list[str], version: int):
    checkpoint = empty_checkpoint()
    checkpoint["id"] = checkpoint_id
    checkpoint["channel_values"] = {"messages": messages}
    checkpoint["channel_versions"] = {"messages": version}
    return checkpoint


def test_build_runtime_context_includes_app_config_when_present():
    app_config = object()

    context = _build_runtime_context("thread-1", "run-1", None, app_config)

    assert context["thread_id"] == "thread-1"
    assert context["run_id"] == "run-1"
    assert context["app_config"] is app_config


def test_published_run_tracks_tokens_when_global_tracking_is_disabled():
    run_events_config = SimpleNamespace(track_token_usage=False)

    assert _should_track_run_tokens(
        SimpleNamespace(metadata={"published_agent": True}),
        run_events_config,
    )
    assert not _should_track_run_tokens(
        SimpleNamespace(metadata={}),
        run_events_config,
    )


def test_install_runtime_context_preserves_existing_thread_id_and_threads_app_config():
    app_config = object()
    config = {"context": {"thread_id": "caller-thread"}}

    _install_runtime_context(
        config,
        {
            "thread_id": "record-thread",
            "run_id": "run-1",
            "app_config": app_config,
        },
    )

    assert config["context"]["thread_id"] == "caller-thread"
    assert config["context"]["run_id"] == "run-1"
    assert config["context"]["app_config"] is app_config


def test_flash_direct_path_queues_memory_capture():
    queue = SimpleNamespace(add=MagicMock())
    app_config = SimpleNamespace(memory=SimpleNamespace(enabled=True))

    with (
        patch("deerflow.agents.memory.queue.get_memory_queue", return_value=queue),
        patch("deerflow.runtime.runs.worker.get_effective_user_id", return_value="user-a"),
    ):
        _queue_flash_memory_capture(
            thread_id="thread-a",
            messages=[HumanMessage(content="我偏好中文"), AIMessage(content="收到")],
            app_config=app_config,
        )

    queue.add.assert_called_once()
    assert queue.add.call_args.kwargs["thread_id"] == "thread-a"
    assert queue.add.call_args.kwargs["user_id"] == "user-a"


@pytest.mark.anyio
async def test_run_agent_threads_explicit_app_config_into_config_only_factory():
    run_manager = RunManager()
    record = await run_manager.create("thread-1")
    bridge = SimpleNamespace(
        publish=AsyncMock(),
        publish_end=AsyncMock(),
        cleanup=AsyncMock(),
    )
    app_config = object()
    captured: dict[str, object] = {}

    class DummyAgent:
        async def astream(self, graph_input, config=None, stream_mode=None, subgraphs=False):
            captured["astream_context"] = config["context"]
            yield {"messages": []}

    def factory(*, config):
        captured["factory_context"] = config["context"]
        return DummyAgent()

    await run_agent(
        bridge,
        run_manager,
        record,
        ctx=RunContext(checkpointer=None, app_config=app_config),
        agent_factory=factory,
        graph_input={},
        config={},
    )
    await asyncio.sleep(0)

    assert captured["factory_context"]["app_config"] is app_config
    assert captured["astream_context"]["app_config"] is app_config
    fetched = await run_manager.get(record.run_id)
    assert fetched is not None
    assert fetched.status == RunStatus.success
    bridge.publish_end.assert_awaited_once_with(record.run_id)
    bridge.cleanup.assert_awaited_once_with(record.run_id, delay=60)


@pytest.mark.anyio
async def test_run_agent_publishes_warning_for_unsupported_events_mode():
    """Requesting the unsupported 'events' mode must surface a warning event."""
    run_manager = RunManager()
    record = await run_manager.create("thread-1")
    bridge = SimpleNamespace(
        publish=AsyncMock(),
        publish_end=AsyncMock(),
        cleanup=AsyncMock(),
    )

    class DummyAgent:
        async def astream(self, graph_input, config=None, stream_mode=None, subgraphs=False):
            yield {"messages": []}

    def factory(*, config):
        return DummyAgent()

    await run_agent(
        bridge,
        run_manager,
        record,
        ctx=RunContext(checkpointer=None),
        agent_factory=factory,
        graph_input={},
        config={},
        stream_modes=["values", "events"],
    )

    warnings = [
        call.args for call in bridge.publish.await_args_list if call.args[1] == "warning"
    ]
    assert len(warnings) == 1
    payload = warnings[0][2]
    assert payload["code"] == "unsupported_stream_mode"
    assert payload["unsupported"] == ["events"]


@pytest.mark.anyio
async def test_run_agent_defaults_root_run_name_from_assistant_id():
    run_manager = RunManager()
    record = await run_manager.create("thread-1", assistant_id="lead_agent")
    bridge = SimpleNamespace(
        publish=AsyncMock(),
        publish_end=AsyncMock(),
        cleanup=AsyncMock(),
    )
    captured: dict[str, object] = {}

    class DummyAgent:
        async def astream(self, graph_input, config=None, stream_mode=None, subgraphs=False):
            captured["astream_run_name"] = config["run_name"]
            yield {"messages": []}

    def factory(*, config):
        captured["factory_run_name"] = config["run_name"]
        return DummyAgent()

    await run_agent(
        bridge,
        run_manager,
        record,
        ctx=RunContext(checkpointer=None),
        agent_factory=factory,
        graph_input={},
        config={},
    )

    assert captured["factory_run_name"] == "lead_agent"
    assert captured["astream_run_name"] == "lead_agent"


@pytest.mark.anyio
async def test_run_agent_defaults_root_run_name_from_context_agent_name():
    run_manager = RunManager()
    record = await run_manager.create("thread-1", assistant_id="lead_agent")
    bridge = SimpleNamespace(
        publish=AsyncMock(),
        publish_end=AsyncMock(),
        cleanup=AsyncMock(),
    )
    captured: dict[str, object] = {}

    class DummyAgent:
        async def astream(self, graph_input, config=None, stream_mode=None, subgraphs=False):
            captured["astream_run_name"] = config["run_name"]
            yield {"messages": []}

    def factory(*, config):
        captured["factory_run_name"] = config["run_name"]
        return DummyAgent()

    await run_agent(
        bridge,
        run_manager,
        record,
        ctx=RunContext(checkpointer=None),
        agent_factory=factory,
        graph_input={},
        config={"context": {"agent_name": "finalis"}},
    )

    assert captured["factory_run_name"] == "finalis"
    assert captured["astream_run_name"] == "finalis"


@pytest.mark.anyio
async def test_run_agent_flash_without_attachments_uses_direct_model_path(monkeypatch):
    run_manager = RunManager()
    record = await run_manager.create("thread-1", assistant_id="lead_agent")
    record.model_name = "flash-model"
    published: list[tuple[str, object]] = []
    bridge = SimpleNamespace(
        publish=AsyncMock(side_effect=lambda _run_id, event, data: published.append((event, data))),
        publish_end=AsyncMock(),
        cleanup=AsyncMock(),
    )

    class MockModelConfig:
        use = "tests.fake:ChatModel"
        supports_thinking = False
        supports_vision = False

    app_config = SimpleNamespace(get_model_config=lambda _name: MockModelConfig())
    combined_instructions = "<agent_instructions>\nDB AGENT instructions\n</agent_instructions>\n\n<agent_soul>\nDB SOUL instructions\n</agent_soul>"
    captured_prompt_kwargs: list[dict] = []

    async def hydrate_database_agent(config, *, owner_user_id):
        assert owner_user_id
        configurable = config.setdefault("configurable", {})
        configurable.update(
            {
                "__agent_config_source": "database",
                "__agent_config": {
                    "name": "db-agent",
                    "description": "",
                    "model": "flash-model",
                    "tool_groups": [],
                    "skills": [],
                },
                "__agent_instructions": combined_instructions,
                "__agent_draft_revision": 7,
            }
        )

    def capture_prompt(**kwargs):
        captured_prompt_kwargs.append(dict(kwargs))
        return kwargs["agent_instructions"]

    class FakeModel:
        def with_config(self, **_kwargs):
            return self

        def _generate(self, messages, stop=None, run_manager=None, **kwargs):
            return ChatResult(generations=[ChatGeneration(message=AIMessage(content="hello!"))])

        async def _agenerate(self, messages, stop=None, run_manager=None, **kwargs):
            return ChatResult(generations=[ChatGeneration(message=AIMessage(content="hello!"))])

        async def astream(self, messages, config=None):
            assert messages[0].type == "system"
            assert messages[0].content == combined_instructions
            yield AIMessageChunk(content="hello")
            yield AIMessageChunk(content="!")

    def forbidden_factory(**_kwargs):
        raise AssertionError("agent_factory should not be called for flash direct path")

    monkeypatch.setattr("deerflow.agents.lead_agent.agent._resolve_model_name", lambda requested=None, *, app_config=None: requested or "flash-model")
    monkeypatch.setattr("deerflow.publishing.runtime_loader.hydrate_runtime_agent_config", hydrate_database_agent)
    monkeypatch.setattr("deerflow.agents.lead_agent.prompt.apply_prompt_template", capture_prompt)
    monkeypatch.setattr(
        "deerflow.models.factory.create_chat_model",
        lambda **_kwargs: FakeModel(),
    )

    await run_agent(
        bridge,
        run_manager,
        record,
        ctx=RunContext(checkpointer=None, app_config=app_config),
        agent_factory=forbidden_factory,
        graph_input={"messages": [HumanMessage(content="hi")]},
        config={
            "context": {
                "agent_name": "db-agent",
                "mode": "flash",
                "thinking_enabled": False,
                "is_plan_mode": False,
                "subagent_enabled": False,
            }
        },
        stream_modes=["values", "messages-tuple"],
        stream_subgraphs=True,
    )

    fetched = await run_manager.get(record.run_id)
    assert fetched is not None
    assert fetched.status == RunStatus.success
    assert [event for event, _data in published].count("messages") == 2
    values_events = [data for event, data in published if event == "values"]
    assert values_events
    assert values_events[-1]["messages"][-1]["content"] == "hello!"
    assert captured_prompt_kwargs[-1]["agent_instructions"] == combined_instructions
    bridge.publish_end.assert_awaited_once_with(record.run_id)


@pytest.mark.anyio
async def test_run_agent_flash_direct_tool_call_falls_back_to_full_graph(monkeypatch):
    run_manager = RunManager()
    record = await run_manager.create("thread-1", assistant_id="lead_agent")
    record.model_name = "flash-model"
    published: list[tuple[str, object]] = []
    bridge = SimpleNamespace(
        publish=AsyncMock(side_effect=lambda _run_id, event, data: published.append((event, data))),
        publish_end=AsyncMock(),
        cleanup=AsyncMock(),
    )

    class MockModelConfig:
        use = "tests.fake:ChatModel"
        supports_thinking = False
        supports_vision = False

    app_config = SimpleNamespace(get_model_config=lambda _name: MockModelConfig())

    class FakeModel:
        def with_config(self, **_kwargs):
            return self

        def _generate(self, messages, stop=None, run_manager=None, **kwargs):
            return ChatResult(
                generations=[
                    ChatGeneration(
                        message=AIMessage(
                            content="",
                            additional_kwargs={
                                "tool_calls": [
                                    {
                                        "id": "call-1",
                                        "type": "function",
                                        "function": {"name": "read_file", "arguments": "{}"},
                                    }
                                ]
                            },
                        )
                    )
                ]
            )

        async def _agenerate(self, messages, stop=None, run_manager=None, **kwargs):
            return self._generate(messages)

        async def astream(self, messages, config=None):
            yield AIMessageChunk(
                content="",
                additional_kwargs={
                    "tool_calls": [
                        {
                            "id": "call-1",
                            "type": "function",
                            "function": {"name": "read_file", "arguments": "{}"},
                        }
                    ]
                },
            )

    class FallbackAgent:
        async def astream(self, graph_input, config=None, stream_mode=None, subgraphs=False):
            yield ("values", {"messages": [AIMessage(content="fallback")]})

    factory = MagicMock(return_value=FallbackAgent())

    monkeypatch.setattr("deerflow.agents.lead_agent.agent._resolve_model_name", lambda requested=None, *, app_config=None: requested or "flash-model")
    monkeypatch.setattr("deerflow.agents.lead_agent.prompt.apply_prompt_template", lambda **_kwargs: "system prompt")
    monkeypatch.setattr(
        "deerflow.models.factory.create_chat_model",
        lambda **_kwargs: FakeModel(),
    )

    await run_agent(
        bridge,
        run_manager,
        record,
        ctx=RunContext(checkpointer=None, app_config=app_config),
        agent_factory=factory,
        graph_input={"messages": [HumanMessage(content="read file")]},
        config={
            "context": {
                "mode": "flash",
                "thinking_enabled": False,
                "is_plan_mode": False,
                "subagent_enabled": False,
            }
        },
        stream_modes=["values", "messages-tuple"],
        stream_subgraphs=True,
    )

    factory.assert_called_once()
    values_events = [data for event, data in published if event == "values"]
    assert values_events
    assert values_events[-1]["messages"][-1]["content"] == "fallback"
    assert [event for event, _data in published].count("messages") == 0


@pytest.mark.anyio
async def test_flash_direct_path_persists_checkpoint_history(monkeypatch):
    run_manager = RunManager()
    checkpointer = InMemorySaver()
    captured_model_messages: list[list[str]] = []

    class MockModelConfig:
        use = "tests.fake:ChatModel"
        supports_thinking = False
        supports_vision = False

    app_config = SimpleNamespace(get_model_config=lambda _name: MockModelConfig())

    class FakeModel:
        def _generate(self, messages, stop=None, run_manager=None, **kwargs):
            return ChatResult(
                generations=[
                    ChatGeneration(
                        message=AIMessage(content=f"response-{len(captured_model_messages) + 1}")
                    )
                ]
            )

        async def _agenerate(self, messages, stop=None, run_manager=None, **kwargs):
            return self._generate(messages)

        async def astream(self, messages, config=None):
            captured_model_messages.append([getattr(message, "content", "") for message in messages])
            yield AIMessageChunk(content=f"response-{len(captured_model_messages)}")

        def with_config(self, **_kwargs):
            return self

    def forbidden_factory(**_kwargs):
        raise AssertionError("agent_factory should not be called for flash direct path")

    monkeypatch.setattr("deerflow.agents.lead_agent.agent._resolve_model_name", lambda requested=None, *, app_config=None: requested or "flash-model")
    monkeypatch.setattr("deerflow.agents.lead_agent.prompt.apply_prompt_template", lambda **_kwargs: "system prompt")
    monkeypatch.setattr(
        "deerflow.models.factory.create_chat_model",
        lambda **_kwargs: FakeModel(),
    )

    for text in ("first", "second"):
        record = await run_manager.create("thread-1", assistant_id="lead_agent")
        record.model_name = "flash-model"
        bridge = SimpleNamespace(
            publish=AsyncMock(),
            publish_end=AsyncMock(),
            cleanup=AsyncMock(),
        )
        await run_agent(
            bridge,
            run_manager,
            record,
            ctx=RunContext(checkpointer=checkpointer, app_config=app_config),
            agent_factory=forbidden_factory,
            graph_input={"messages": [HumanMessage(content=text)]},
            config={
                "context": {
                    "mode": "flash",
                    "thinking_enabled": False,
                    "is_plan_mode": False,
                    "subagent_enabled": False,
                }
            },
            stream_modes=["values"],
        )

    assert captured_model_messages[0] == ["system prompt", "first"]
    assert captured_model_messages[1] == ["system prompt", "first", "response-1", "second"]

    ckpt = await checkpointer.aget_tuple({"configurable": {"thread_id": "thread-1", "checkpoint_ns": ""}})
    metadata = getattr(ckpt, "metadata", {}) or {}
    assert metadata["step"] == 1
    assert metadata["source"] == "flash_direct"
    assert isinstance(metadata.get("parents"), dict)


def test_flash_direct_checkpoint_metadata_advances_step_from_parent():
    parent = SimpleNamespace(metadata={"step": 4, "parents": {"": "ckpt-1"}, "source": "loop"})
    metadata = _flash_direct_checkpoint_metadata(parent)
    assert metadata == {"source": "flash_direct", "step": 5, "parents": {"": "ckpt-1"}}


def test_flash_direct_checkpoint_metadata_defaults_step_to_zero():
    metadata = _flash_direct_checkpoint_metadata(None)
    assert metadata == {"source": "flash_direct", "step": 0, "parents": {}}


def test_flash_direct_checkpoint_metadata_matches_langgraph_resume_contract():
    metadata = _flash_direct_checkpoint_metadata(SimpleNamespace(metadata={"step": -1, "parents": {}, "source": "input"}))
    assert metadata["step"] + 1 == 1


def test_flash_direct_path_rejects_tool_requiring_context(monkeypatch):
    monkeypatch.setattr("deerflow.runtime.runs.worker._thread_has_historical_uploads", lambda _thread_id: False)

    base_kwargs = {
        "graph_input": {"messages": [HumanMessage(content="hi")]},
        "thread_id": "thread-1",
        "interrupt_before": None,
        "interrupt_after": None,
    }

    assert _should_use_flash_direct_path(config={"context": {"mode": "flash"}}, **base_kwargs) is True
    assert _should_use_flash_direct_path(config={"context": {"mode": "flash", "connector_ids": ["db-1"]}}, **base_kwargs) is False
    assert _should_use_flash_direct_path(config={"context": {"mode": "flash", "external_allowed_skills": []}}, **base_kwargs) is False
    assert (
        _should_use_flash_direct_path(
            graph_input={"messages": [AIMessage(content="", tool_calls=[{"name": "read_file", "args": {}, "id": "call-1"}])]},
            config={"context": {"mode": "flash"}},
            thread_id="thread-1",
            interrupt_before=None,
            interrupt_after=None,
        )
        is False
    )


@pytest.mark.anyio
async def test_run_agent_defaults_root_run_name_from_configurable_agent_name():
    run_manager = RunManager()
    record = await run_manager.create("thread-1", assistant_id="lead_agent")
    bridge = SimpleNamespace(
        publish=AsyncMock(),
        publish_end=AsyncMock(),
        cleanup=AsyncMock(),
    )
    captured: dict[str, object] = {}

    class DummyAgent:
        async def astream(self, graph_input, config=None, stream_mode=None, subgraphs=False):
            captured["astream_run_name"] = config["run_name"]
            yield {"messages": []}

    def factory(*, config):
        captured["factory_run_name"] = config["run_name"]
        return DummyAgent()

    await run_agent(
        bridge,
        run_manager,
        record,
        ctx=RunContext(checkpointer=None),
        agent_factory=factory,
        graph_input={},
        config={"configurable": {"agent_name": "finalis"}},
    )

    assert captured["factory_run_name"] == "finalis"
    assert captured["astream_run_name"] == "finalis"


@pytest.mark.anyio
async def test_rollback_restores_snapshot_without_deleting_thread():
    checkpointer = FakeCheckpointer(put_result={"configurable": {"thread_id": "thread-1", "checkpoint_ns": "", "checkpoint_id": "restored-1"}})

    await _rollback_to_pre_run_checkpoint(
        checkpointer=checkpointer,
        thread_id="thread-1",
        run_id="run-1",
        pre_run_checkpoint_id="ckpt-1",
        pre_run_snapshot={
            "checkpoint_ns": "",
            "checkpoint": {
                "id": "ckpt-1",
                "channel_versions": {"messages": 3},
                "channel_values": {"messages": ["before"]},
            },
            "metadata": {"source": "input"},
            "pending_writes": [
                ("task-a", "messages", {"content": "first"}),
                ("task-a", "status", "done"),
                ("task-b", "events", {"type": "tool"}),
            ],
        },
        snapshot_capture_failed=False,
    )

    checkpointer.adelete_thread.assert_not_awaited()
    checkpointer.aput.assert_awaited_once()
    restore_config, restored_checkpoint, restored_metadata, new_versions = checkpointer.aput.await_args.args
    assert restore_config == {"configurable": {"thread_id": "thread-1", "checkpoint_ns": ""}}
    assert restored_checkpoint["id"] != "ckpt-1"
    assert "channel_versions" in restored_checkpoint
    assert "channel_values" in restored_checkpoint
    assert restored_checkpoint["channel_versions"] == {"messages": 3}
    assert restored_checkpoint["channel_values"] == {"messages": ["before"]}
    assert restored_metadata == {"source": "input"}
    assert new_versions == {"messages": 3}
    assert checkpointer.aput_writes.await_args_list == [
        call(
            {"configurable": {"thread_id": "thread-1", "checkpoint_ns": "", "checkpoint_id": "restored-1"}},
            [("messages", {"content": "first"}), ("status", "done")],
            task_id="task-a",
        ),
        call(
            {"configurable": {"thread_id": "thread-1", "checkpoint_ns": "", "checkpoint_id": "restored-1"}},
            [("events", {"type": "tool"})],
            task_id="task-b",
        ),
    ]


@pytest.mark.anyio
async def test_rollback_restored_checkpoint_becomes_latest_with_real_checkpointer():
    checkpointer = InMemorySaver()
    thread_config = {"configurable": {"thread_id": "thread-1", "checkpoint_ns": ""}}
    before_checkpoint = _make_checkpoint("0001", ["before"], 1)
    before_config = checkpointer.put(thread_config, before_checkpoint, {"step": 1}, {"messages": 1})
    after_checkpoint = _make_checkpoint("0002", ["after"], 2)
    after_config = checkpointer.put(before_config, after_checkpoint, {"step": 2}, {"messages": 2})
    checkpointer.put_writes(after_config, [("messages", "pending-after")], task_id="task-after")

    await _rollback_to_pre_run_checkpoint(
        checkpointer=checkpointer,
        thread_id="thread-1",
        run_id="run-1",
        pre_run_checkpoint_id="0001",
        pre_run_snapshot={
            "checkpoint_ns": "",
            "checkpoint": before_checkpoint,
            "metadata": {"step": 1},
            "pending_writes": [("task-before", "messages", "pending-before")],
        },
        snapshot_capture_failed=False,
    )

    latest = checkpointer.get_tuple(thread_config)

    assert latest is not None
    assert latest.config["configurable"]["checkpoint_id"] != "0001"
    assert latest.config["configurable"]["checkpoint_id"] != "0002"
    assert latest.checkpoint["channel_values"] == {"messages": ["before"]}
    assert latest.pending_writes == [("task-before", "messages", "pending-before")]
    assert ("task-after", "messages", "pending-after") not in latest.pending_writes


@pytest.mark.anyio
async def test_rollback_deletes_thread_when_no_snapshot_exists():
    checkpointer = FakeCheckpointer(put_result=None)

    await _rollback_to_pre_run_checkpoint(
        checkpointer=checkpointer,
        thread_id="thread-1",
        run_id="run-1",
        pre_run_checkpoint_id=None,
        pre_run_snapshot=None,
        snapshot_capture_failed=False,
    )

    checkpointer.adelete_thread.assert_awaited_once_with("thread-1")
    checkpointer.aput.assert_not_awaited()
    checkpointer.aput_writes.assert_not_awaited()


@pytest.mark.anyio
async def test_rollback_raises_when_restore_config_has_no_checkpoint_id():
    checkpointer = FakeCheckpointer(put_result={"configurable": {"thread_id": "thread-1", "checkpoint_ns": ""}})

    with pytest.raises(RuntimeError, match="did not return checkpoint_id"):
        await _rollback_to_pre_run_checkpoint(
            checkpointer=checkpointer,
            thread_id="thread-1",
            run_id="run-1",
            pre_run_checkpoint_id="ckpt-1",
            pre_run_snapshot={
                "checkpoint_ns": "",
                "checkpoint": {"id": "ckpt-1", "channel_versions": {}},
                "metadata": {},
                "pending_writes": [("task-a", "messages", "value")],
            },
            snapshot_capture_failed=False,
        )

    checkpointer.adelete_thread.assert_not_awaited()
    checkpointer.aput.assert_awaited_once()
    checkpointer.aput_writes.assert_not_awaited()


@pytest.mark.anyio
async def test_rollback_normalizes_none_checkpoint_ns_to_root_namespace():
    checkpointer = FakeCheckpointer(put_result={"configurable": {"thread_id": "thread-1", "checkpoint_ns": "", "checkpoint_id": "restored-1"}})

    await _rollback_to_pre_run_checkpoint(
        checkpointer=checkpointer,
        thread_id="thread-1",
        run_id="run-1",
        pre_run_checkpoint_id="ckpt-1",
        pre_run_snapshot={
            "checkpoint_ns": None,
            "checkpoint": {"id": "ckpt-1", "channel_versions": {}},
            "metadata": {},
            "pending_writes": [],
        },
        snapshot_capture_failed=False,
    )

    checkpointer.aput.assert_awaited_once()
    restore_config, restored_checkpoint, restored_metadata, new_versions = checkpointer.aput.await_args.args
    assert restore_config == {"configurable": {"thread_id": "thread-1", "checkpoint_ns": ""}}
    assert restored_checkpoint["id"] != "ckpt-1"
    assert restored_checkpoint["channel_versions"] == {}
    assert restored_metadata == {}
    assert new_versions == {}


@pytest.mark.anyio
async def test_rollback_raises_on_malformed_pending_write_not_a_tuple():
    """pending_writes containing a non-3-tuple item should raise RuntimeError."""
    checkpointer = FakeCheckpointer(put_result={"configurable": {"thread_id": "thread-1", "checkpoint_ns": "", "checkpoint_id": "restored-1"}})

    with pytest.raises(RuntimeError, match="rollback failed: pending_write is not a 3-tuple"):
        await _rollback_to_pre_run_checkpoint(
            checkpointer=checkpointer,
            thread_id="thread-1",
            run_id="run-1",
            pre_run_checkpoint_id="ckpt-1",
            pre_run_snapshot={
                "checkpoint_ns": "",
                "checkpoint": {"id": "ckpt-1", "channel_versions": {}},
                "metadata": {},
                "pending_writes": [
                    ("task-a", "messages", "valid"),  # valid
                    ["only", "two"],  # malformed: only 2 elements
                ],
            },
            snapshot_capture_failed=False,
        )

    # aput succeeded but aput_writes should not be called due to malformed data
    checkpointer.aput.assert_awaited_once()
    checkpointer.aput_writes.assert_not_awaited()


@pytest.mark.anyio
async def test_rollback_raises_on_malformed_pending_write_non_string_channel():
    """pending_writes containing a non-string channel should raise RuntimeError."""
    checkpointer = FakeCheckpointer(put_result={"configurable": {"thread_id": "thread-1", "checkpoint_ns": "", "checkpoint_id": "restored-1"}})

    with pytest.raises(RuntimeError, match="rollback failed: pending_write has non-string channel"):
        await _rollback_to_pre_run_checkpoint(
            checkpointer=checkpointer,
            thread_id="thread-1",
            run_id="run-1",
            pre_run_checkpoint_id="ckpt-1",
            pre_run_snapshot={
                "checkpoint_ns": "",
                "checkpoint": {"id": "ckpt-1", "channel_versions": {}},
                "metadata": {},
                "pending_writes": [
                    ("task-a", 123, "value"),  # malformed: channel is not a string
                ],
            },
            snapshot_capture_failed=False,
        )

    checkpointer.aput.assert_awaited_once()
    checkpointer.aput_writes.assert_not_awaited()


@pytest.mark.anyio
async def test_rollback_propagates_aput_writes_failure():
    """If aput_writes fails, the exception should propagate (not be swallowed)."""
    checkpointer = FakeCheckpointer(put_result={"configurable": {"thread_id": "thread-1", "checkpoint_ns": "", "checkpoint_id": "restored-1"}})
    # Simulate aput_writes failure
    checkpointer.aput_writes.side_effect = RuntimeError("Database connection lost")

    with pytest.raises(RuntimeError, match="Database connection lost"):
        await _rollback_to_pre_run_checkpoint(
            checkpointer=checkpointer,
            thread_id="thread-1",
            run_id="run-1",
            pre_run_checkpoint_id="ckpt-1",
            pre_run_snapshot={
                "checkpoint_ns": "",
                "checkpoint": {"id": "ckpt-1", "channel_versions": {}},
                "metadata": {},
                "pending_writes": [
                    ("task-a", "messages", "value"),
                ],
            },
            snapshot_capture_failed=False,
        )

    # aput succeeded, aput_writes was called but failed
    checkpointer.aput.assert_awaited_once()
    checkpointer.aput_writes.assert_awaited_once()


def test_agent_factory_supports_app_config_detects_supported_signature():
    def factory(*, config, app_config=None):
        return (config, app_config)

    assert _agent_factory_supports_app_config(factory) is True


def test_build_runtime_context_defaults_to_thread_and_run_id():
    ctx = _build_runtime_context("thread-1", "run-1", None)
    assert ctx == {"thread_id": "thread-1", "run_id": "run-1"}


def test_build_runtime_context_merges_caller_context():
    """Regression for issue #2677: keys from ``config['context']`` (e.g. ``agent_name``)
    must be merged into the Runtime's context so that ``ToolRuntime.context`` — which
    is what ``setup_agent`` reads — can see them."""
    caller_context = {"agent_name": "my-agent", "is_bootstrap": True, "model_name": "gpt-4"}

    ctx = _build_runtime_context("thread-1", "run-1", caller_context)

    assert ctx["thread_id"] == "thread-1"
    assert ctx["run_id"] == "run-1"
    assert ctx["agent_name"] == "my-agent"
    assert ctx["is_bootstrap"] is True
    assert ctx["model_name"] == "gpt-4"


def test_build_runtime_context_caller_cannot_override_thread_id_or_run_id():
    """A malicious or buggy caller must not be able to overwrite the worker-assigned
    ``thread_id`` / ``run_id`` by stuffing them into ``config['context']``."""
    caller_context = {"thread_id": "spoofed", "run_id": "spoofed", "agent_name": "ok"}

    ctx = _build_runtime_context("real-thread", "real-run", caller_context)

    assert ctx["thread_id"] == "real-thread"
    assert ctx["run_id"] == "real-run"
    assert ctx["agent_name"] == "ok"


def test_build_runtime_context_ignores_non_dict_caller_context():
    ctx = _build_runtime_context("thread-1", "run-1", "not-a-dict")
    assert ctx == {"thread_id": "thread-1", "run_id": "run-1"}


def test_agent_factory_supports_app_config_returns_false_when_signature_lookup_fails(monkeypatch):
    class BrokenCallable:
        def __call__(self, **kwargs):
            return kwargs

    monkeypatch.setattr("deerflow.runtime.runs.worker.inspect.signature", lambda _obj: (_ for _ in ()).throw(ValueError("boom")))

    assert _agent_factory_supports_app_config(BrokenCallable()) is False


@pytest.mark.anyio
async def test_log_cleanup_exception_records_real_traceback():
    """_log_cleanup_exception must log the real exception via exc_info."""
    from deerflow.runtime.runs.worker import _log_cleanup_exception

    async def fail():
        raise RuntimeError("cleanup boom")

    task = asyncio.create_task(fail())
    with pytest.raises(RuntimeError, match="cleanup boom"):
        await task

    mock_logger = MagicMock()
    _log_cleanup_exception(task, "run-123", mock_logger)

    assert mock_logger.error.call_count == 1
    args, kwargs = mock_logger.error.call_args
    assert "Bridge cleanup failed" in args[0]
    assert kwargs.get("exc_info") is task.exception()
    assert isinstance(kwargs.get("exc_info"), RuntimeError)
    assert str(kwargs.get("exc_info")) == "cleanup boom"


@pytest.mark.anyio
async def test_log_cleanup_exception_ignores_cancelled_task():
    """Cancelled cleanup tasks should not produce an error log."""
    from deerflow.runtime.runs.worker import _log_cleanup_exception

    async def never():
        await asyncio.sleep(3600)

    task = asyncio.create_task(never())
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task

    mock_logger = MagicMock()
    _log_cleanup_exception(task, "run-123", mock_logger)

    mock_logger.error.assert_not_called()
