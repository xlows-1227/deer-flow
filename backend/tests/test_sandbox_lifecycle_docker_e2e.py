"""Real-Docker lifecycle experiments for the AIO sandbox provider.

These tests launch actual containers and exercise the reconciliation / probe /
rebuild paths against them. They are skipped when the Docker daemon or a
long-running local image is unavailable.

They deliberately do not need the full AIO sandbox HTTP API: the provider's
container-level lifecycle (inspect, remove, recreate) and its durable lease
files are the subject under test. The tool-level HTTP retry is covered by unit
tests.
"""

import importlib
import json
import shutil
import subprocess
import threading
import time
from pathlib import Path

import pytest

from deerflow.config.paths import Paths

aio_mod = importlib.import_module("deerflow.community.aio_sandbox.aio_sandbox_provider")

pytestmark = pytest.mark.skipif(shutil.which("docker") is None, reason="docker CLI not available")

_PREFIX = "deer-flow-sandbox-e2e"
_IMAGE = None


def _docker(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run(["docker", *args], capture_output=True, text=True, timeout=60)


def _find_sleep_image() -> str | None:
    result = _docker("images", "--format", "{{.ID}} {{.Repository}}")
    if result.returncode != 0:
        return None
    for line in result.stdout.splitlines():
        parts = line.split()
        if len(parts) == 2 and parts[1] in {"redis", "postgres"}:
            return parts[0]
    return None


@pytest.fixture(scope="module", autouse=True)
def _require_docker_image():
    global _IMAGE
    if _docker("info").returncode != 0:
        pytest.skip("docker daemon is not running")
    _IMAGE = _find_sleep_image()
    if _IMAGE is None:
        pytest.skip("no long-running local image (redis/postgres) for the container experiment")
    yield
    names = _docker("ps", "-a", "--format", "{{.Names}}", "--filter", f"name={_PREFIX}")
    for name in names.stdout.split():
        _docker("rm", "-f", name)


def _run_container(name: str) -> None:
    _docker("rm", "-f", name)
    result = _docker("run", "-d", "--name", name, "--entrypoint", "/bin/sleep", _IMAGE, "600")
    assert result.returncode == 0, result.stderr


def _container_running(name: str) -> bool:
    result = _docker("inspect", "-f", "{{.State.Running}}", name)
    return result.returncode == 0 and result.stdout.strip() == "true"


def _container_names() -> list[str]:
    result = _docker("ps", "-a", "--format", "{{.Names}}", "--filter", f"name={_PREFIX}")
    return result.stdout.split()


class _RealDockerBackend:
    """Backend double that performs real Docker operations."""

    def __init__(self, prefix: str = _PREFIX):
        self._prefix = prefix

    def _name(self, sandbox_id: str) -> str:
        return f"{self._prefix}-{sandbox_id}"

    def list_running(self):
        result = _docker("ps", "--format", "{{.Names}}", "--filter", f"name={self._prefix}-")
        if result.returncode != 0:
            return []
        prefix = f"{self._prefix}-"
        return [
            aio_mod.SandboxInfo(
                sandbox_id=name[len(prefix):],
                sandbox_url="http://127.0.0.1:18080",
                container_name=name,
                created_at=time.time() - aio_mod.AIO_ORPHAN_CONTAINER_GRACE_SECONDS - 60,
            )
            for name in result.stdout.split()
            if name.startswith(prefix)
        ]

    def is_alive(self, info):
        return _container_running(self._name(info.sandbox_id))

    def discover(self, sandbox_id):
        name = self._name(sandbox_id)
        if not _container_running(name):
            return None
        return aio_mod.SandboxInfo(
            sandbox_id=sandbox_id,
            sandbox_url="http://127.0.0.1:18080",
            container_name=name,
        )

    def create(self, thread_id, sandbox_id, *, extra_mounts=None):
        name = self._name(sandbox_id)
        _run_container(name)
        return aio_mod.SandboxInfo(
            sandbox_id=sandbox_id,
            sandbox_url="http://127.0.0.1:18080",
            container_name=name,
            created_at=time.time(),
        )

    def destroy(self, info):
        _docker("rm", "-f", self._name(info.sandbox_id))

    def prune_dead_containers(self):
        return 0


def _make_provider(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, backend, *, instance_id: str):
    monkeypatch.setattr(aio_mod, "get_paths", lambda: Paths(base_dir=tmp_path))
    monkeypatch.setattr(aio_mod, "get_effective_user_id", lambda: "user-1")
    monkeypatch.setattr(aio_mod, "wait_for_sandbox_ready", lambda *args, **kwargs: True)
    monkeypatch.setattr(aio_mod, "check_sandbox_api_ready", lambda *args, **kwargs: True)

    provider = aio_mod.AioSandboxProvider.__new__(aio_mod.AioSandboxProvider)
    provider._config = {}
    provider._backend = backend
    provider._sandboxes = {}
    provider._sandbox_infos = {}
    provider._thread_sandboxes = {}
    provider._thread_owners = {}
    provider._thread_locks = {}
    provider._last_activity = {}
    provider._sandbox_use_versions = {}
    provider._late_create_cleanup_tasks = set()
    provider._backend_create_operations = {}
    provider._sandbox_lifecycle_paths = {}
    provider._warm_pool = {}
    provider._probe_ok_at = {}
    provider._probe_locks = {}
    provider._run_leases = {}
    provider._sandbox_owners = {}
    provider._foreign_owned_sandbox_ids = None
    provider._lock = threading.Lock()
    provider._instance_id = instance_id
    provider._shutdown_called = False
    provider._idle_checker_stop = threading.Event()
    provider._idle_checker_thread = None
    provider._heartbeat_stop = threading.Event()
    provider._heartbeat_thread = None
    return provider


def _track(provider, sandbox_id: str, thread_id: str = "thread-e2e", owner: str = "user-1"):
    info = aio_mod.SandboxInfo(
        sandbox_id=sandbox_id,
        sandbox_url="http://127.0.0.1:18080",
        container_name=f"{_PREFIX}-{sandbox_id}",
        created_at=time.time(),
    )
    provider._sandboxes[sandbox_id] = aio_mod.AioSandbox(id=sandbox_id, base_url=info.sandbox_url)
    provider._sandbox_infos[sandbox_id] = info
    provider._last_activity[sandbox_id] = time.time()
    provider._sandbox_owners[sandbox_id] = owner
    provider._thread_sandboxes[thread_id] = sandbox_id
    provider._probe_ok_at[sandbox_id] = time.time()
    return info


def _write_lifecycle(tmp_path: Path, sandbox_id: str, *, lease_expires_at: float, owner_instance_id: str) -> Path:
    path = tmp_path / "users" / "user-1" / "threads" / "thread-e2e" / f".{sandbox_id}.lifecycle.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(
            {
                "sandbox_id": sandbox_id,
                "thread_id": "thread-e2e",
                "owner_user_id": "user-1",
                "owner_instance_id": owner_instance_id,
                "generation": 1,
                "state": "active",
                "created_at": time.time() - 600,
                "lease_expires_at": lease_expires_at,
            }
        ),
        encoding="utf-8",
    )
    return path


def test_cached_handle_pointing_at_deleted_real_container_is_rebuilt(tmp_path, monkeypatch):
    backend = _RealDockerBackend()
    provider = _make_provider(tmp_path, monkeypatch, backend, instance_id="e2e-instance")
    sandbox_id = provider._sandbox_id_for_thread("thread-e2e", user_id="user-1")
    backend.create("thread-e2e", sandbox_id)
    _track(provider, sandbox_id)
    _write_lifecycle(tmp_path, sandbox_id, lease_expires_at=time.time() + 300, owner_instance_id="e2e-instance")

    assert _container_running(f"{_PREFIX}-{sandbox_id}")
    _docker("rm", "-f", f"{_PREFIX}-{sandbox_id}")
    assert not _container_running(f"{_PREFIX}-{sandbox_id}")
    # Expire the cached successful probe so the next get() actually inspects.
    provider._probe_ok_at[sandbox_id] = time.time() - 60

    sandbox = provider.get(sandbox_id)

    assert sandbox is not None
    assert sandbox.id == sandbox_id
    assert _container_running(f"{_PREFIX}-{sandbox_id}")
    assert _container_names() == [f"{_PREFIX}-{sandbox_id}"]


def test_long_run_without_tool_calls_keeps_real_container_alive(tmp_path, monkeypatch):
    backend = _RealDockerBackend()
    provider = _make_provider(tmp_path, monkeypatch, backend, instance_id="e2e-instance")
    sandbox_id = "longrun1"
    backend.create("thread-e2e", sandbox_id)
    _track(provider, sandbox_id)
    lifecycle_path = _write_lifecycle(tmp_path, sandbox_id, lease_expires_at=time.time() - 30, owner_instance_id="e2e-instance")
    provider._sandbox_lifecycle_paths[sandbox_id] = lifecycle_path

    # An in-flight run: no tool calls for a long time, but the run lease is held.
    provider._pin_sandbox_run(sandbox_id)
    started = time.time()
    provider._heartbeat_run_leases()
    provider._renew_owned_lifecycle_leases()
    provider._reconcile_orphans()
    provider._cleanup_idle_sandboxes(0.001)

    assert _container_running(f"{_PREFIX}-{sandbox_id}")
    state = json.loads(lifecycle_path.read_text(encoding="utf-8"))
    assert state["lease_expires_at"] > time.time()
    assert time.time() - started < 5


def test_heartbeat_stall_allows_real_container_reclamation(tmp_path, monkeypatch):
    backend = _RealDockerBackend()
    provider = _make_provider(tmp_path, monkeypatch, backend, instance_id="e2e-instance")
    sandbox_id = "stalled1"
    backend.create("thread-e2e", sandbox_id)
    _track(provider, sandbox_id)
    lifecycle_path = _write_lifecycle(tmp_path, sandbox_id, lease_expires_at=time.time() - 30, owner_instance_id="e2e-instance")

    # The run ended; no heartbeat, no lease, the lifecycle lease is expired.
    provider._unpin_sandbox_run(sandbox_id)
    started = time.time()
    provider._reconcile_orphans()
    elapsed = time.time() - started

    assert not _container_running(f"{_PREFIX}-{sandbox_id}")
    assert not lifecycle_path.exists()
    assert elapsed < 30


def test_idle_real_container_is_reclaimed_when_not_pinned(tmp_path, monkeypatch):
    backend = _RealDockerBackend()
    provider = _make_provider(tmp_path, monkeypatch, backend, instance_id="e2e-instance")
    sandbox_id = "idle1"
    backend.create("thread-e2e", sandbox_id)
    _track(provider, sandbox_id)
    provider._last_activity[sandbox_id] = time.time() - 1000

    provider._cleanup_idle_sandboxes(600)

    assert not _container_running(f"{_PREFIX}-{sandbox_id}")


def test_peer_worker_reconciliation_does_not_kill_live_owner_container(tmp_path, monkeypatch):
    backend = _RealDockerBackend()
    owner = _make_provider(tmp_path, monkeypatch, backend, instance_id="owner-instance")
    peer = _make_provider(tmp_path, monkeypatch, backend, instance_id="peer-instance")
    sandbox_id = "peerheap"
    backend.create("thread-e2e", sandbox_id)
    _track(owner, sandbox_id)
    lifecycle_path = _write_lifecycle(tmp_path, sandbox_id, lease_expires_at=time.time() - 30, owner_instance_id="owner-instance")
    owner._pin_sandbox_run(sandbox_id)
    owner._write_instance_heartbeat()

    # The peer reconciles while the owner's run lease is live.
    peer._reconcile_orphans()
    assert _container_running(f"{_PREFIX}-{sandbox_id}")
    assert json.loads(lifecycle_path.read_text(encoding="utf-8"))["lease_expires_at"] > time.time()

    # The run ends, but the owner process is still alive.
    owner._unpin_sandbox_run(sandbox_id)
    lifecycle_path.write_text(
        json.dumps({**json.loads(lifecycle_path.read_text(encoding="utf-8")), "lease_expires_at": time.time() - 30}),
        encoding="utf-8",
    )
    peer._reconcile_orphans()
    assert _container_running(f"{_PREFIX}-{sandbox_id}")

    # The owner process dies (heartbeat disappears) and the lease is expired.
    owner._instance_heartbeat_path().unlink(missing_ok=True)
    lifecycle_path.write_text(
        json.dumps({**json.loads(lifecycle_path.read_text(encoding="utf-8")), "lease_expires_at": time.time() - 30}),
        encoding="utf-8",
    )
    peer._reconcile_orphans()
    assert not _container_running(f"{_PREFIX}-{sandbox_id}")
    assert not lifecycle_path.exists()
