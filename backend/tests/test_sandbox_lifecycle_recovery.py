"""Lifecycle self-healing tests for the AIO sandbox provider.

Covers the production failure modes:
- a cached handle pointing at a deleted container must be probed and rebuilt;
- concurrent tool calls must not rebuild a sandbox in a storm;
- a long run without tool calls must not be reclaimed while its run lease is live;
- leaked run leases must expire so idle reclamation still works;
- per-user quotas and the global protection line reclaim idle sandboxes first;
- the host-container scavenger reclaims orphaned containers independently of
  the in-process dictionaries.
"""

import importlib
import json
import threading
import time
from pathlib import Path
from unittest.mock import MagicMock

import pytest

from deerflow.config.paths import Paths
from deerflow.sandbox.exceptions import SandboxCapacityError, SandboxQuotaExceededError

aio_mod = importlib.import_module("deerflow.community.aio_sandbox.aio_sandbox_provider")
local_backend_mod = importlib.import_module("deerflow.community.aio_sandbox.local_backend")


class _FakeBackend:
    """Minimal backend double that records lifecycle operations."""

    def __init__(self, *, alive_ids=(), discover_results=None, create_info=None):
        self.alive_ids = set(alive_ids)
        self.discover_results = list(discover_results or [])
        self.create_info = create_info
        self.create_calls = 0
        self.destroyed = []
        self.is_alive_calls = 0
        self.create_delay = 0.0
        self.created_event = threading.Event()

    def list_running(self):
        return []

    def is_alive(self, info):
        self.is_alive_calls += 1
        return info.sandbox_id in self.alive_ids

    def discover(self, sandbox_id):
        if self.discover_results:
            return self.discover_results.pop(0)
        return None

    def create(self, thread_id, sandbox_id, *, extra_mounts=None):
        self.create_calls += 1
        if self.create_delay:
            time.sleep(self.create_delay)
        self.created_event.set()
        alive = self.create_info or aio_mod.SandboxInfo(
            sandbox_id=sandbox_id,
            sandbox_url="http://127.0.0.1:18080",
            container_name=f"deer-flow-sandbox-{sandbox_id}",
        )
        self.alive_ids.add(alive.sandbox_id)
        return alive

    def destroy(self, info):
        self.destroyed.append(info.sandbox_id)
        self.alive_ids.discard(info.sandbox_id)

    def prune_dead_containers(self):
        return 0


class _FakeLocalBackend(local_backend_mod.LocalContainerBackend):
    """Local backend subclass so isinstance-based scavenging paths are exercised."""

    def __init__(self, running, *, alive=True):
        self._running = list(running)
        self._alive = alive
        self.destroyed = []
        self._runtime = "docker"

    def list_running(self):
        return list(self._running)

    def is_alive(self, info):
        return self._alive

    def destroy(self, info):
        self.destroyed.append(info.sandbox_id)

    def prune_dead_containers(self):
        return 0


def _make_provider(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, backend) -> "aio_mod.AioSandboxProvider":
    monkeypatch.setattr(aio_mod, "get_paths", lambda: Paths(base_dir=tmp_path))
    monkeypatch.setattr(aio_mod, "get_effective_user_id", lambda: "user-1")
    monkeypatch.setattr(aio_mod, "wait_for_sandbox_ready", lambda *args, **kwargs: True)
    monkeypatch.setattr(aio_mod, "check_sandbox_api_ready", lambda *args, **kwargs: False)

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
    provider._instance_id = "instance-under-test"
    provider._shutdown_called = False
    provider._idle_checker_stop = threading.Event()
    provider._idle_checker_thread = None
    provider._heartbeat_stop = threading.Event()
    provider._heartbeat_thread = None
    return provider


def _track(provider, sandbox_id, *, thread_id="thread-1", owner="user-1", last_activity=None):
    info = aio_mod.SandboxInfo(
        sandbox_id=sandbox_id,
        sandbox_url="http://127.0.0.1:18080",
        container_name=f"deer-flow-sandbox-{sandbox_id}",
    )
    provider._sandboxes[sandbox_id] = aio_mod.AioSandbox(id=sandbox_id, base_url=info.sandbox_url)
    provider._sandbox_infos[sandbox_id] = info
    provider._last_activity[sandbox_id] = time.time() if last_activity is None else last_activity
    provider._sandbox_owners[sandbox_id] = owner
    if thread_id:
        provider._thread_sandboxes[thread_id] = sandbox_id
    return info


def _write_lifecycle(tmp_path: Path, sandbox_id: str, *, lease_expires_at: float, owner_instance_id: str = "instance-under-test", state: str = "active") -> Path:
    path = tmp_path / "users" / "user-1" / "threads" / "thread-1" / f".{sandbox_id}.lifecycle.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(
            {
                "sandbox_id": sandbox_id,
                "thread_id": "thread-1",
                "owner_user_id": "user-1",
                "owner_instance_id": owner_instance_id,
                "generation": 1,
                "state": state,
                "created_at": time.time() - 600,
                "lease_expires_at": lease_expires_at,
            }
        ),
        encoding="utf-8",
    )
    return path


# ── Reuse must probe and heal ─────────────────────────────────────────────


def test_get_rebuilds_cached_handle_when_container_is_deleted(tmp_path, monkeypatch):
    backend = _FakeBackend(alive_ids=set())
    provider = _make_provider(tmp_path, monkeypatch, backend)
    sandbox_id = provider._sandbox_id_for_thread("thread-1", user_id="user-1")
    _track(provider, sandbox_id)

    sandbox = provider.get(sandbox_id)

    assert sandbox is not None
    assert sandbox.id == sandbox_id
    assert backend.create_calls == 1
    assert provider._thread_sandboxes["thread-1"] == sandbox_id
    assert provider._probe_ok_at[sandbox_id] >= time.time() - 5


def test_get_reuses_handle_within_probe_ttl_without_touching_backend(tmp_path, monkeypatch):
    backend = _FakeBackend(alive_ids=set())
    backend.is_alive = MagicMock(side_effect=AssertionError("probe must be cached"))
    provider = _make_provider(tmp_path, monkeypatch, backend)
    now = time.time()
    _track(provider, "healthy123", last_activity=now)
    provider._probe_ok_at["healthy123"] = now

    assert provider.get("healthy123") is not None
    assert provider.get("healthy123") is not None
    backend.is_alive.assert_not_called()


def test_concurrent_get_on_dead_handle_rebuilds_only_once(tmp_path, monkeypatch):
    backend = _FakeBackend(alive_ids=set())
    backend.create_delay = 0.1
    provider = _make_provider(tmp_path, monkeypatch, backend)
    sandbox_id = provider._sandbox_id_for_thread("thread-1", user_id="user-1")
    _track(provider, sandbox_id)

    barrier = threading.Barrier(4)
    results = []

    def worker():
        barrier.wait()
        results.append(provider.get(sandbox_id))

    threads = [threading.Thread(target=worker) for _ in range(4)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=10)

    assert all(result is not None for result in results)
    assert backend.create_calls == 1


# ── Idle reclamation vs. in-flight runs ──────────────────────────────────


def test_idle_cleanup_destroys_unpinned_idle_sandbox(tmp_path, monkeypatch):
    backend = _FakeBackend(alive_ids={"idle123"})
    provider = _make_provider(tmp_path, monkeypatch, backend)
    _track(provider, "idle123", last_activity=time.time() - 1000)

    provider._cleanup_idle_sandboxes(600)

    assert backend.destroyed == ["idle123"]


def test_idle_cleanup_skips_in_flight_run(tmp_path, monkeypatch):
    backend = _FakeBackend(alive_ids={"busy123"})
    provider = _make_provider(tmp_path, monkeypatch, backend)
    now = time.time()
    _track(provider, "busy123", last_activity=now - 1000)
    provider._run_leases["busy123"] = aio_mod._SandboxRunLease(count=1, acquired_at=now, last_renewed_at=now)

    provider._cleanup_idle_sandboxes(600)

    assert backend.destroyed == []
    assert "busy123" in provider._sandboxes
    assert "busy123" in provider._run_leases


def test_expired_run_lease_allows_idle_cleanup(tmp_path, monkeypatch):
    backend = _FakeBackend(alive_ids={"leaked123"})
    provider = _make_provider(tmp_path, monkeypatch, backend)
    now = time.time()
    _track(provider, "leaked123", last_activity=now - 1000)
    provider._run_leases["leaked123"] = aio_mod._SandboxRunLease(
        count=1,
        acquired_at=now - aio_mod.AIO_RUN_LEASE_MAX_SECONDS - 1,
        last_renewed_at=now,
    )

    provider._cleanup_idle_sandboxes(600)

    assert backend.destroyed == ["leaked123"]
    assert "leaked123" not in provider._run_leases


# ── Reconciliation must not kill live runs ───────────────────────────────


def test_reconcile_keeps_sandbox_with_live_in_process_run_lease(tmp_path, monkeypatch):
    backend = _FakeBackend(alive_ids={"run123"})
    provider = _make_provider(tmp_path, monkeypatch, backend)
    info = _track(provider, "run123")
    backend._running = [info]
    backend.list_running = lambda: list(backend._running)
    lifecycle_path = _write_lifecycle(tmp_path, "run123", lease_expires_at=time.time() - 30)
    now = time.time()
    provider._run_leases["run123"] = aio_mod._SandboxRunLease(count=1, acquired_at=now, last_renewed_at=now)

    provider._reconcile_orphans()

    assert backend.destroyed == []
    state = json.loads(lifecycle_path.read_text(encoding="utf-8"))
    assert state["state"] == "active"
    assert state["lease_expires_at"] > time.time()


def test_reconcile_keeps_sandbox_with_run_lease_from_another_worker(tmp_path, monkeypatch):
    backend = _FakeBackend(alive_ids={"peer-run"})
    provider = _make_provider(tmp_path, monkeypatch, backend)
    info = _track(provider, "peer-run")
    backend._running = [info]
    backend.list_running = lambda: list(backend._running)
    _write_lifecycle(tmp_path, "peer-run", lease_expires_at=time.time() - 30, owner_instance_id="other-worker")
    provider._write_run_lease("peer-run", "thread-1", 1, time.time(), time.time())

    provider._reconcile_orphans()

    assert backend.destroyed == []


def test_reconcile_keeps_sandbox_owned_by_live_peer_instance(tmp_path, monkeypatch):
    backend = _FakeBackend(alive_ids={"peer123"})
    provider = _make_provider(tmp_path, monkeypatch, backend)
    info = _track(provider, "peer123")
    backend._running = [info]
    backend.list_running = lambda: list(backend._running)
    _write_lifecycle(tmp_path, "peer123", lease_expires_at=time.time() - 30, owner_instance_id="other-worker")
    provider._write_json_atomic(
        provider._instance_heartbeat_path("other-worker"),
        {"instance_id": "other-worker", "pid": 4242, "heartbeat_at": time.time()},
    )

    provider._reconcile_orphans()

    assert backend.destroyed == []


def test_reconcile_fences_expired_sandbox_without_live_run(tmp_path, monkeypatch):
    backend = _FakeBackend(alive_ids={"dead-run"})
    provider = _make_provider(tmp_path, monkeypatch, backend)
    info = _track(provider, "dead-run")
    backend._running = [info]
    backend.list_running = lambda: list(backend._running)
    lifecycle_path = _write_lifecycle(tmp_path, "dead-run", lease_expires_at=time.time() - 30)

    provider._reconcile_orphans()

    assert backend.destroyed == ["dead-run"]
    assert not lifecycle_path.exists()


def test_reconcile_removes_cleanup_record_for_missing_container(tmp_path, monkeypatch):
    backend = _FakeBackend(alive_ids=set())
    provider = _make_provider(tmp_path, monkeypatch, backend)
    lifecycle_path = _write_lifecycle(tmp_path, "gone123", lease_expires_at=time.time() - 30, state="cleanup_pending")

    provider._reconcile_orphans()

    assert not lifecycle_path.exists()
    assert backend.destroyed == []


# ── Quotas and the global protection line ────────────────────────────────


def test_per_user_quota_reclaims_that_users_oldest_idle_sandbox(tmp_path, monkeypatch):
    backend = _FakeBackend(alive_ids={"u1", "u2", "u3"})
    provider = _make_provider(tmp_path, monkeypatch, backend)
    provider._config = {"max_sandboxes_per_user": 3}
    now = time.time()
    for index, sandbox_id in enumerate(("u1", "u2", "u3")):
        _track(provider, sandbox_id, owner="user-1", last_activity=now - 900 + index)

    provider._enforce_container_capacity("u4", owner_user_id="user-1")

    assert backend.destroyed == ["u1"]
    assert provider._count_user_sandboxes("user-1") == 2


def test_per_user_quota_rejects_only_that_user_when_all_are_in_flight(tmp_path, monkeypatch):
    backend = _FakeBackend(alive_ids={"u1", "u2", "u3"})
    provider = _make_provider(tmp_path, monkeypatch, backend)
    provider._config = {"max_sandboxes_per_user": 3}
    now = time.time()
    for sandbox_id in ("u1", "u2", "u3"):
        _track(provider, sandbox_id, owner="user-1", last_activity=now - 900)
        provider._run_leases[sandbox_id] = aio_mod._SandboxRunLease(count=1, acquired_at=now, last_renewed_at=now)

    with pytest.raises(SandboxQuotaExceededError):
        provider._enforce_container_capacity("u4", owner_user_id="user-1")

    assert backend.destroyed == []
    # Another user is not affected by user-1's quota.
    provider._enforce_container_capacity("other", owner_user_id="user-2")


def test_global_threshold_reclaims_idle_sandboxes_before_rejecting(tmp_path, monkeypatch):
    backend = _FakeBackend(alive_ids={"a1", "a2"})
    provider = _make_provider(tmp_path, monkeypatch, backend)
    provider._config = {"replicas": 1, "max_containers": 2}
    now = time.time()
    _track(provider, "a1", owner="user-1", last_activity=now - 900)
    _track(provider, "a2", owner="user-2", last_activity=now - 800)
    monkeypatch.setattr(provider, "_reconcile_orphans", lambda: None)
    monkeypatch.setattr(provider, "_scavenge_untracked_containers", lambda: 0)

    provider._enforce_container_capacity("new", owner_user_id="user-3")

    assert backend.destroyed == ["a1"]


def test_global_threshold_rejects_new_sandbox_when_everything_is_in_flight(tmp_path, monkeypatch):
    backend = _FakeBackend(alive_ids={"a1", "a2"})
    provider = _make_provider(tmp_path, monkeypatch, backend)
    provider._config = {"replicas": 1, "max_containers": 2}
    now = time.time()
    for sandbox_id in ("a1", "a2"):
        _track(provider, sandbox_id, last_activity=now - 900)
        provider._run_leases[sandbox_id] = aio_mod._SandboxRunLease(count=1, acquired_at=now, last_renewed_at=now)
    monkeypatch.setattr(provider, "_reconcile_orphans", lambda: None)
    monkeypatch.setattr(provider, "_scavenge_untracked_containers", lambda: 0)

    with pytest.raises(SandboxCapacityError):
        provider._enforce_container_capacity("new", owner_user_id="user-1")

    assert backend.destroyed == []


# ── Host-container scavenger ─────────────────────────────────────────────


def test_scavenger_reclaims_untracked_dead_container(tmp_path, monkeypatch):
    info = aio_mod.SandboxInfo(
        sandbox_id="orphan1",
        sandbox_url="http://127.0.0.1:18080",
        created_at=time.time() - aio_mod.AIO_ORPHAN_CONTAINER_GRACE_SECONDS - 10,
    )
    backend = _FakeLocalBackend([info], alive=False)
    provider = _make_provider(tmp_path, monkeypatch, backend)
    provider._foreign_owned_sandbox_ids = set()

    assert provider._scavenge_untracked_containers() == 1
    assert backend.destroyed == ["orphan1"]


def test_scavenger_leaves_young_and_foreign_containers_alone(tmp_path, monkeypatch):
    young = aio_mod.SandboxInfo(sandbox_id="young1", sandbox_url="http://127.0.0.1:18080")
    foreign = aio_mod.SandboxInfo(
        sandbox_id="foreign1",
        sandbox_url="http://127.0.0.1:18080",
        created_at=time.time() - 5000,
    )
    backend = _FakeLocalBackend([young, foreign], alive=False)
    provider = _make_provider(tmp_path, monkeypatch, backend)
    provider._foreign_owned_sandbox_ids = {"foreign1"}

    assert provider._scavenge_untracked_containers() == 0
    assert backend.destroyed == []


def test_scavenger_is_disabled_until_ownership_is_known(tmp_path, monkeypatch):
    info = aio_mod.SandboxInfo(
        sandbox_id="orphan2",
        sandbox_url="http://127.0.0.1:18080",
        created_at=time.time() - 5000,
    )
    backend = _FakeLocalBackend([info], alive=False)
    provider = _make_provider(tmp_path, monkeypatch, backend)
    provider._foreign_owned_sandbox_ids = None

    assert provider._scavenge_untracked_containers() == 0
    assert backend.destroyed == []
