"""Sandbox disk governance, browser metrics cleanup and restart circuit breaker."""

from __future__ import annotations

import importlib
import threading
from pathlib import Path
from types import SimpleNamespace

import pytest

from deerflow.config.sandbox_config import SandboxConfig
from deerflow.sandbox.exceptions import SandboxRestartCircuitOpenError

aio_mod = importlib.import_module("deerflow.community.aio_sandbox.aio_sandbox_provider")


def _provider(*, warn: int = 0, hard: int = 0, threshold: int = 2) -> object:
    provider = aio_mod.AioSandboxProvider.__new__(aio_mod.AioSandboxProvider)
    provider._config = {
        "container_prefix": "deer-flow-sandbox",
        "disk_usage_warn_bytes": warn,
        "disk_usage_hard_limit_bytes": hard,
        "restart_failure_threshold": threshold,
        "restart_failure_window_seconds": 600,
        "restart_cooldown_seconds": 300,
    }
    provider._lock = threading.RLock()
    provider._run_leases = {}
    provider._sandboxes = {}
    provider._sandbox_infos = {}
    provider._thread_sandboxes = {}
    provider._restart_failures = {}
    provider._restart_cooldown_until = {}
    provider._destroyed = []
    provider.destroy = lambda sandbox_id: provider._destroyed.append(sandbox_id)
    provider._is_run_lease_live = lambda sandbox_id, now: False
    return provider


def _backend(usage: dict[str, int]):
    return SimpleNamespace(writable_layer_bytes=lambda: usage)


# ── defaults are off ─────────────────────────────────────────────────────────


def test_disk_governance_defaults_are_disabled():
    config = SandboxConfig(use="deerflow.community.aio_sandbox:AioSandboxProvider")

    assert config.disk_usage_warn_bytes == 0
    assert config.disk_usage_hard_limit_bytes == 0
    assert config.tmpfs_mounts == []
    assert config.restart_failure_threshold > 0


def test_sampling_is_skipped_when_both_thresholds_are_zero():
    provider = _provider()
    calls = []
    provider._backend = SimpleNamespace(writable_layer_bytes=lambda: calls.append(1) or {})

    provider._sample_sandbox_disk_usage()

    assert calls == []


def test_warning_threshold_logs_without_destroying(caplog):
    provider = _provider(warn=100, hard=0)
    provider._backend = _backend({"deer-flow-sandbox-abc": 500})

    with caplog.at_level("WARNING"):
        provider._sample_sandbox_disk_usage()

    assert provider._destroyed == []
    assert any("writable layer is large" in record.message for record in caplog.records)


def test_hard_limit_destroys_sandbox_without_a_run_lease():
    provider = _provider(warn=100, hard=1000)
    provider._backend = _backend({"deer-flow-sandbox-abc": 5000})

    provider._sample_sandbox_disk_usage()

    assert provider._destroyed == ["abc"]


def test_hard_limit_keeps_a_sandbox_with_a_live_run_lease():
    provider = _provider(warn=100, hard=1000)
    provider._backend = _backend({"deer-flow-sandbox-abc": 5000})
    provider._is_run_lease_live = lambda sandbox_id, now: True

    provider._sample_sandbox_disk_usage()

    assert provider._destroyed == []


def test_backend_sampling_errors_are_swallowed():
    provider = _provider(warn=100, hard=1000)

    def explode():
        raise RuntimeError("docker missing")

    provider._backend = SimpleNamespace(writable_layer_bytes=explode)

    provider._sample_sandbox_disk_usage()  # must not raise

    assert provider._destroyed == []


# ── browser metrics cleanup ─────────────────────────────────────────────────


def test_browser_metrics_cleanup_runs_the_expected_command():
    commands = []

    provider = _provider()
    provider._cleanup_browser_metrics_best_effort(SimpleNamespace(execute_command=commands.append, id="sbx"))

    assert commands == [aio_mod.BROWSER_METRICS_CLEANUP_COMMAND]
    assert "~/.config/browser/BrowserMetrics" in aio_mod.BROWSER_METRICS_CLEANUP_COMMAND


def test_browser_metrics_cleanup_never_breaks_startup():
    def explode(_command):
        raise RuntimeError("exec failed")

    provider = _provider()
    provider._cleanup_browser_metrics_best_effort(SimpleNamespace(execute_command=explode, id="sbx"))


def test_browser_metrics_cleanup_tolerates_missing_sandbox():
    provider = _provider()

    provider._cleanup_browser_metrics_best_effort(None)


# ── crash circuit breaker ───────────────────────────────────────────────────


def test_breaker_trips_after_threshold_failures():
    provider = _provider(threshold=2)

    assert provider._record_restart_failure("sbx") is False
    assert provider._record_restart_failure("sbx") is True
    assert provider._restart_circuit_open("sbx") > 0


def test_breaker_is_disabled_with_threshold_zero():
    provider = _provider(threshold=0)

    assert provider._record_restart_failure("sbx") is False
    assert provider._restart_circuit_open("sbx") == 0.0


def test_cooldown_expires_and_clears_failures(monkeypatch):
    provider = _provider(threshold=1)
    provider._record_restart_failure("sbx")

    assert provider._restart_circuit_open("sbx") > 0
    # Pretend the cooldown elapsed.
    provider._restart_cooldown_until["sbx"] = 0.0

    assert provider._restart_circuit_open("sbx") == 0.0
    assert "sbx" not in provider._restart_failures


def test_rebuild_refuses_while_the_circuit_is_open():
    provider = _provider()
    provider._restart_cooldown_until["sbx"] = 10**12

    with pytest.raises(SandboxRestartCircuitOpenError) as excinfo:
        provider._rebuild_sandbox_handle("sbx", reason="probe_failed")

    assert excinfo.value.details["reason"] == "restart_circuit_open"
    assert excinfo.value.cooldown_seconds is not None


def test_recover_returns_none_while_the_circuit_is_open():
    provider = _provider()
    provider._restart_cooldown_until["sbx"] = 10**12

    assert provider.recover("sbx") is None


def test_trip_destroys_the_sandbox():
    provider = _provider()

    provider._trip_restart_circuit("sbx", reason="probe_failed")

    assert provider._destroyed == ["sbx"]


# ── tmpfs is opt-in ─────────────────────────────────────────────────────────


def test_tmpfs_mounts_are_passed_to_docker_only_when_configured(tmp_path: Path):
    local_backend = importlib.import_module("deerflow.community.aio_sandbox.local_backend")
    commands: list[list[str]] = []

    class _Result:
        returncode = 0
        stdout = "container-id\n"
        stderr = ""

    def fake_run(cmd, **_kwargs):
        commands.append(list(cmd))
        return _Result()

    original_run = local_backend.subprocess.run
    local_backend.subprocess.run = fake_run
    try:
        backend = local_backend.LocalContainerBackend(
            image="all-in-one-sandbox:1.11.0",
            base_port=18080,
            container_prefix="deer-flow-sandbox",
            config_mounts=[],
            environment={},
            tmpfs_mounts=["/tmp:rw,size=64m"],
        )
        backend._runtime = "docker"
        backend._start_container("deer-flow-sandbox-sbx-1", 18081)
    finally:
        local_backend.subprocess.run = original_run

    run_command = next(cmd for cmd in commands if "--tmpfs" in cmd)
    assert "/tmp:rw,size=64m" in run_command


def test_no_tmpfs_flag_by_default(tmp_path: Path):
    local_backend = importlib.import_module("deerflow.community.aio_sandbox.local_backend")
    commands: list[list[str]] = []

    class _Result:
        returncode = 0
        stdout = "container-id\n"
        stderr = ""

    def fake_run(cmd, **_kwargs):
        commands.append(list(cmd))
        return _Result()

    original_run = local_backend.subprocess.run
    local_backend.subprocess.run = fake_run
    try:
        backend = local_backend.LocalContainerBackend(
            image="all-in-one-sandbox:1.11.0",
            base_port=18080,
            container_prefix="deer-flow-sandbox",
            config_mounts=[],
            environment={},
        )
        backend._runtime = "docker"
        backend._start_container("deer-flow-sandbox-sbx-1", 18081)
    finally:
        local_backend.subprocess.run = original_run

    assert all("--tmpfs" not in cmd for cmd in commands)


def test_docker_size_tokens_are_parsed():
    local_backend = importlib.import_module("deerflow.community.aio_sandbox.local_backend")

    assert local_backend._parse_docker_size("12.3MB") == 12_300_000
    assert local_backend._parse_docker_size("1.5GB") == 1_500_000_000
    assert local_backend._parse_docker_size("512kB") == 512_000
    assert local_backend._parse_docker_size("0B") == 0
    assert local_backend._parse_docker_size("") is None
    assert local_backend._parse_docker_size("garbage") is None
