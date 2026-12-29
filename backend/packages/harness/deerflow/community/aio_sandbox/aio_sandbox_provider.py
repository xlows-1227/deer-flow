"""AIO Sandbox Provider — orchestrates sandbox lifecycle with pluggable backends.

This provider composes:
- SandboxBackend: how sandboxes are provisioned (local container vs remote/K8s)

The provider itself handles:
- In-process caching for fast repeated access
- Idle timeout management
- Graceful shutdown with signal handling
- Mount computation (thread-specific, skills)
"""

import asyncio
import atexit
import hashlib
import json
import logging
import os
import signal
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path
from typing import TextIO

try:
    import fcntl
except ImportError:  # pragma: no cover - Windows fallback
    fcntl = None  # type: ignore[assignment]
    import msvcrt

from deerflow.config import get_app_config
from deerflow.config.paths import VIRTUAL_PATH_PREFIX, get_paths
from deerflow.runtime.user_context import get_effective_user_id
from deerflow.sandbox.exceptions import SandboxCapacityError, SandboxQuotaExceededError, SandboxRestartCircuitOpenError
from deerflow.sandbox.sandbox import Sandbox
from deerflow.sandbox.sandbox_provider import SandboxAcquisition, SandboxProvider

from .aio_sandbox import AioSandbox
from .backend import SandboxBackend, _normalize_sandbox_access_url, check_sandbox_api_ready, wait_for_sandbox_ready, wait_for_sandbox_ready_async
from .local_backend import LocalContainerBackend
from .remote_backend import RemoteSandboxBackend
from .sandbox_info import SandboxInfo

logger = logging.getLogger(__name__)

# Default configuration
DEFAULT_IMAGE = "enterprise-public-cn-beijing.cr.volces.com/vefaas-public/all-in-one-sandbox:latest"
DEFAULT_PORT = 8080
DEFAULT_CONTAINER_PREFIX = "deer-flow-sandbox"
DEFAULT_IDLE_TIMEOUT = 600  # 10 minutes in seconds
DEFAULT_REPLICAS = 3  # Maximum concurrent sandbox containers
DEFAULT_MAX_SANDBOXES_PER_USER = 3
DEFAULT_CONTAINER_MEMORY_LIMIT = "4g"
DEFAULT_CONTAINER_CPU_LIMIT = "2"
# Docker's default 64m /dev/shm crashes Chromium inside the sandbox.
DEFAULT_SHM_SIZE = "2g"
# Cap the browser metrics directory so .pma files cannot fill the writable layer.
# Disabled by default: the current sandbox image creates /home/gem at container
# start, so Docker pre-creates /home/gem/.config as root and the entrypoint then
# fails with "Permission denied". Set an explicit size (e.g. "64m") only after
# the image pre-creates /home/gem/.config/browser/BrowserMetrics and chowns it
# to 1000:1000.
DEFAULT_BROWSER_METRICS_TMPFS = ""
# Chrome cannot create a zygote namespace inside the sandbox and FATAL-aborts;
# gem.sh expands this into BROWSER_EXTRA_ARGS (empty string = no extra flag).
DEFAULT_BROWSER_NO_SANDBOX = "--no-sandbox"
AIO_LATE_CREATE_COMPENSATION_TIMEOUT_SECONDS = 120.0
AIO_CLEANUP_PENDING_MATERIALIZATION_GRACE_SECONDS = 300.0
AIO_LIFECYCLE_LEASE_SECONDS = 180.0
# Run lease/heartbeat. The heartbeat thread renews durable run leases and
# lifecycle leases every 30s while a run is in flight, so a long LLM turn with
# no tool calls cannot let the lifecycle lease expire.
AIO_RUN_HEARTBEAT_INTERVAL_SECONDS = 30.0
# Keep the cadence proportional to the lease so lowering the lease constant can
# never reintroduce starvation: renew at 1/3 of the lease, treat a lease as
# live for 3 heartbeats.
AIO_SANDBOX_HEARTBEAT_INTERVAL_SECONDS = max(5.0, min(AIO_RUN_HEARTBEAT_INTERVAL_SECONDS, AIO_LIFECYCLE_LEASE_SECONDS / 3))
AIO_RUN_LEASE_TTL_SECONDS = AIO_SANDBOX_HEARTBEAT_INTERVAL_SECONDS * 3
AIO_INSTANCE_HEARTBEAT_TTL_SECONDS = AIO_SANDBOX_HEARTBEAT_INTERVAL_SECONDS * 3
AIO_RUN_LEASE_STALE_CLEANUP_SECONDS = 3600.0
AIO_CLEANUP_PENDING_ALERT_SECONDS = 600.0
IDLE_CHECK_INTERVAL = 60  # Check every 60 seconds
# Crash circuit breaker defaults. A sandbox that keeps failing to rebuild or
# probe is destroyed and locked out for a cooldown instead of being rebuilt
# forever.
DEFAULT_RESTART_FAILURE_THRESHOLD = 5
DEFAULT_RESTART_FAILURE_WINDOW_SECONDS = 600
DEFAULT_RESTART_COOLDOWN_SECONDS = 300
# Browser metrics files grow without bound inside the container; removing them
# once per cold start is best-effort and never blocks startup. The target is a
# directory of ~4MB .pma files. It may also be a tmpfs mount point, where
# `rm -rf <dir>` empties the directory and then fails with EBUSY on rmdir; the
# command therefore deletes the *contents* and treats "directory is empty" as
# success. stderr is merged into stdout and a marker is echoed only on success,
# so a failed cleanup is logged instead of being swallowed.
BROWSER_METRICS_CLEANUP_COMMAND = (
    "mkdir -p ~/.config/browser/BrowserMetrics && "
    "find ~/.config/browser/BrowserMetrics -mindepth 1 -delete 2>&1 && "
    "echo BROWSER_METRICS_CLEANED"
)
BROWSER_METRICS_CLEANUP_MARKER = "BROWSER_METRICS_CLEANED"
# Successful container probes are cached for this long. The tool fast path pays
# at most one `docker inspect` + one HTTP probe per sandbox per window.
AIO_SANDBOX_PROBE_TTL_SECONDS = 15.0
AIO_SANDBOX_PROBE_TIMEOUT_SECONDS = 2.0
AIO_SANDBOX_REBUILD_LOCK_TIMEOUT_SECONDS = 120.0
# Upper bound for one run lease. Leaked leases (crashed run without release)
# expire after this, so containers can never be pinned forever.
AIO_RUN_LEASE_MAX_SECONDS = 6 * 3600
# Untracked containers younger than this are assumed to be mid-creation.
AIO_ORPHAN_CONTAINER_GRACE_SECONDS = 600.0
# Healthy untracked containers older than this with no lifecycle record are
# considered leaked and reclaimed by the scavenger.
AIO_ORPHAN_CONTAINER_RECLAIM_SECONDS = 3600.0
THREAD_LOCK_EXECUTOR_WORKERS = min(32, (os.cpu_count() or 1) + 4)
_THREAD_LOCK_EXECUTOR = ThreadPoolExecutor(max_workers=THREAD_LOCK_EXECUTOR_WORKERS, thread_name_prefix="sandbox-lock-wait")
atexit.register(_THREAD_LOCK_EXECUTOR.shutdown, wait=False, cancel_futures=True)


def _lock_file_exclusive(lock_file: TextIO) -> None:
    if fcntl is not None:
        fcntl.flock(lock_file, fcntl.LOCK_EX)
        return

    lock_file.seek(0)
    msvcrt.locking(lock_file.fileno(), msvcrt.LK_LOCK, 1)


def _unlock_file(lock_file: TextIO) -> None:
    if fcntl is not None:
        fcntl.flock(lock_file, fcntl.LOCK_UN)
        return

    lock_file.seek(0)
    msvcrt.locking(lock_file.fileno(), msvcrt.LK_UNLCK, 1)


def _open_lock_file(lock_path: Path) -> TextIO:
    return open(lock_path, "a", encoding="utf-8")


def _open_and_lock_file(lock_path: Path) -> TextIO:
    lock_file = _open_lock_file(lock_path)
    try:
        _lock_file_exclusive(lock_file)
    except BaseException:
        lock_file.close()
        raise
    return lock_file


def _unlock_and_close_file(lock_file: TextIO) -> None:
    try:
        _unlock_file(lock_file)
    finally:
        lock_file.close()


async def _acquire_file_lock_async(lock_path: Path) -> TextIO:
    """Acquire an OS file lock without closing its handle on cancellation."""
    acquire_task = asyncio.create_task(asyncio.to_thread(_open_and_lock_file, lock_path))
    try:
        return await asyncio.shield(acquire_task)
    except asyncio.CancelledError:
        acquire_task.add_done_callback(_release_cancelled_file_lock_acquire)
        raise


def _release_cancelled_file_lock_acquire(task: asyncio.Task[TextIO]) -> None:
    """Hand late file-lock ownership to a worker that unlocks and closes it."""
    if task.cancelled():
        return
    try:
        lock_file = task.result()
    except Exception as exc:
        logger.warning("Cancelled sandbox file-lock acquisition finished with error: %s", exc)
        return
    _THREAD_LOCK_EXECUTOR.submit(_unlock_and_close_file, lock_file)


async def _acquire_thread_lock_async(lock: threading.Lock) -> None:
    """Acquire a threading.Lock without polling or using the default executor."""
    loop = asyncio.get_running_loop()
    acquire_future = loop.run_in_executor(_THREAD_LOCK_EXECUTOR, lock.acquire, True)

    try:
        acquired = await asyncio.shield(acquire_future)
    except asyncio.CancelledError:
        acquire_future.add_done_callback(lambda task: _release_cancelled_lock_acquire(lock, task))
        raise

    if not acquired:
        raise RuntimeError("Failed to acquire sandbox thread lock")


def _release_cancelled_lock_acquire(lock: threading.Lock, task: asyncio.Future[bool]) -> None:
    """Release a lock acquired after its awaiting coroutine was cancelled."""
    if task.cancelled():
        return

    try:
        acquired = task.result()
    except Exception as e:
        logger.warning(f"Cancelled sandbox lock acquisition finished with error: {e}")
        return

    if acquired:
        lock.release()


@dataclass
class _BackendCreateFallback:
    lock: threading.Lock
    requested: bool = False
    claimed: bool = False
    info: SandboxInfo | None = None


@dataclass
class _SandboxRunLease:
    """Per-sandbox run lease protecting in-flight runs from idle reclamation.

    ``count`` is a reference count (acquire/release pairs). ``acquired_at`` is
    never renewed, which bounds how long a leaked lease can protect a container.
    """

    count: int
    acquired_at: float
    last_renewed_at: float


@dataclass(frozen=True)
class _BackendCreateOperation:
    token: str
    thread_id: str | None
    sandbox_id: str
    owner_user_id: str | None
    observed_use_version: int
    durable_generation: int
    lifecycle_state_path: Path | None
    fallback: _BackendCreateFallback


def _read_sandbox_lifecycle_state(path: Path) -> dict[str, object] | None:
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (FileNotFoundError, json.JSONDecodeError, OSError):
        return None
    return payload if isinstance(payload, dict) else None


def _write_sandbox_lifecycle_state(path: Path, payload: dict[str, object]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temp_path = path.with_suffix(f".{uuid.uuid4().hex}.tmp")
    try:
        temp_path.write_text(json.dumps(payload, sort_keys=True), encoding="utf-8")
        temp_path.replace(path)
    finally:
        temp_path.unlink(missing_ok=True)


class AioSandboxProvider(SandboxProvider):
    """Sandbox provider that manages containers running the AIO sandbox.

    Architecture:
        This provider composes a SandboxBackend (how to provision), enabling:
        - Local Docker/Apple Container mode (auto-start containers)
        - Remote/K8s mode (connect to pre-existing sandbox URL)

    Configuration options in config.yaml under sandbox:
        use: deerflow.community.aio_sandbox:AioSandboxProvider
        image: <container image>
        port: 8080                      # Base port for local containers
        container_prefix: deer-flow-sandbox
        idle_timeout: 600               # Idle timeout in seconds (0 to disable)
        replicas: 3                     # Max concurrent sandbox containers (LRU eviction when exceeded)
        mounts:                         # Volume mounts for local containers
          - host_path: /path/on/host
            container_path: /path/in/container
            read_only: false
        environment:                    # Environment variables for containers
          NODE_ENV: production
          API_KEY: $MY_API_KEY
    """

    def __init__(self):
        self._instance_id = uuid.uuid4().hex
        self._lock = threading.Lock()
        self._sandboxes: dict[str, AioSandbox] = {}  # sandbox_id -> AioSandbox instance
        self._sandbox_infos: dict[str, SandboxInfo] = {}  # sandbox_id -> SandboxInfo (for destroy)
        self._thread_sandboxes: dict[str, str] = {}  # thread_id -> sandbox_id
        self._thread_owners: dict[str, str] = {}  # thread_id -> trusted owner user_id
        self._thread_locks: dict[str, threading.Lock] = {}  # thread_id -> in-process lock
        self._last_activity: dict[str, float] = {}  # sandbox_id -> last activity timestamp
        self._sandbox_use_versions: dict[str, int] = {}
        self._late_create_cleanup_tasks: set[asyncio.Task[None]] = set()
        self._backend_create_operations: dict[str, _BackendCreateOperation] = {}
        self._sandbox_lifecycle_paths: dict[str, Path] = {}
        # Liveness probe cache (successful probes only) and per-sandbox
        # single-flight locks so concurrent tool calls do not rebuild in storms.
        self._probe_ok_at: dict[str, float] = {}
        self._probe_locks: dict[str, threading.Lock] = {}
        # Run leases: sandbox_id -> in-flight acquisition reference count.
        self._run_leases: dict[str, _SandboxRunLease] = {}
        # Crash circuit breaker: rebuild/probe failure timestamps per sandbox,
        # plus the cooldown deadline once the breaker trips.
        self._restart_failures: dict[str, list[float]] = {}
        self._restart_cooldown_until: dict[str, float] = {}
        # sandbox_id -> owner user_id, used for per-user quotas.
        self._sandbox_owners: dict[str, str] = {}
        # Sandboxes owned by another live provider instance, refreshed by
        # ``_reconcile_orphans``. ``None`` means "unknown; do not scavenge".
        self._foreign_owned_sandbox_ids: set[str] | None = None
        # Warm pool: released sandboxes whose containers are still running.
        # Maps sandbox_id -> (SandboxInfo, release_timestamp).
        # Containers here can be reclaimed quickly (no cold-start) or destroyed
        # when replicas capacity is exhausted.
        self._warm_pool: dict[str, tuple[SandboxInfo, float]] = {}
        self._shutdown_called = False
        self._idle_checker_stop = threading.Event()
        self._idle_checker_thread: threading.Thread | None = None
        self._heartbeat_stop = threading.Event()
        self._heartbeat_thread: threading.Thread | None = None

        self._config = self._load_config()
        self._backend: SandboxBackend = self._create_backend()

        # Register shutdown handler
        atexit.register(self.shutdown)
        self._register_signal_handlers()

        # Publish this process as a live lifecycle owner before reconciling, so
        # peer workers never fence records renewed by this instance.
        self._write_instance_heartbeat()

        # Reconcile orphaned containers from previous process lifecycles
        self._reconcile_orphans()

        # Dead containers from crashed processes hold disk forever; reclaim them
        # before the periodic loop starts.
        try:
            self._backend.prune_dead_containers()
        except Exception as exc:
            logger.warning("Failed to prune dead sandbox containers during startup: %s", exc)

        # Lifecycle reconciliation always runs, including idle_timeout=0;
        # capacity cleanup must not depend on idle eviction being enabled.
        self._start_idle_checker()
        self._start_heartbeat()

    @property
    def uses_thread_data_mounts(self) -> bool:
        """Whether thread workspace/uploads/outputs are visible via mounts.

        Local container backends bind-mount the thread data directories, so files
        written by the gateway are already visible when the sandbox starts.
        Remote backends may require explicit file sync.
        """
        return isinstance(self._backend, LocalContainerBackend)

    # ── Factory methods ──────────────────────────────────────────────────

    def _create_backend(self) -> SandboxBackend:
        """Create the appropriate backend based on configuration.

        Selection logic (checked in order):
        1. ``provisioner_url`` set → RemoteSandboxBackend (provisioner mode)
              Provisioner dynamically creates Pods + Services in k3s.
        2. Default → LocalContainerBackend (local mode)
              Local provider manages container lifecycle directly (start/stop).
        """
        provisioner_url = self._config.get("provisioner_url")
        if provisioner_url:
            logger.info(f"Using remote sandbox backend with provisioner at {provisioner_url}")
            return RemoteSandboxBackend(provisioner_url=provisioner_url)

        logger.info("Using local container sandbox backend")
        return LocalContainerBackend(
            image=self._config["image"],
            base_port=self._config["port"],
            container_prefix=self._config["container_prefix"],
            config_mounts=self._config["mounts"],
            environment=self._config["environment"],
            memory_limit=self._config.get("container_memory_limit"),
            cpu_limit=self._config.get("container_cpu_limit"),
            tmpfs_mounts=self._config.get("tmpfs_mounts") or None,
            shm_size=self._config.get("shm_size"),
            browser_metrics_tmpfs=self._config.get("browser_metrics_tmpfs"),
        )

    def _provider_instance_id(self) -> str:
        """Return this process-local lifecycle owner ID, including test-built instances."""
        instance_id = getattr(self, "_instance_id", None)
        if instance_id is None:
            instance_id = uuid.uuid4().hex
            self._instance_id = instance_id
        return instance_id

    # ── Configuration ────────────────────────────────────────────────────

    def _load_config(self) -> dict:
        """Load sandbox configuration from app config."""
        config = get_app_config()
        sandbox_config = config.sandbox

        idle_timeout = getattr(sandbox_config, "idle_timeout", None)
        replicas = getattr(sandbox_config, "replicas", None)

        environment = self._resolve_env_vars(sandbox_config.environment or {})
        # Chrome inside the sandbox dies on startup: the zygote cannot move to a
        # new namespace ("Operation not permitted") and FATAL-aborts, and every
        # restart leaves ~4MB BrowserMetrics/*.pma files behind. gem.sh expands
        # BROWSER_NO_SANDBOX into the chrome args, so default it to --no-sandbox.
        # Operators can opt out with an explicit empty string in config.yaml,
        # which gem.sh expands to nothing (setdefault keeps existing keys).
        environment.setdefault("BROWSER_NO_SANDBOX", DEFAULT_BROWSER_NO_SANDBOX)

        return {
            "image": sandbox_config.image or DEFAULT_IMAGE,
            "port": sandbox_config.port or DEFAULT_PORT,
            "container_prefix": sandbox_config.container_prefix or DEFAULT_CONTAINER_PREFIX,
            "idle_timeout": idle_timeout if idle_timeout is not None else DEFAULT_IDLE_TIMEOUT,
            "replicas": replicas if replicas is not None else DEFAULT_REPLICAS,
            "max_containers": getattr(sandbox_config, "max_containers", None),
            "max_sandboxes_per_user": getattr(sandbox_config, "max_sandboxes_per_user", None),
            # ``None`` means "not configured" and gets the documented default;
            # an empty string explicitly disables the ceiling.
            "container_memory_limit": self._resolve_limit(
                getattr(sandbox_config, "container_memory_limit", None),
                DEFAULT_CONTAINER_MEMORY_LIMIT,
            ),
            "container_cpu_limit": self._resolve_limit(
                getattr(sandbox_config, "container_cpu_limit", None),
                DEFAULT_CONTAINER_CPU_LIMIT,
            ),
            # Docker's 64m /dev/shm crashes Chromium; "0"/"" keeps the legacy
            # behavior (no --shm-size flag) for rollback.
            "shm_size": self._resolve_docker_option(
                getattr(sandbox_config, "shm_size", None),
                DEFAULT_SHM_SIZE,
            ),
            # tmpfs hard cap for BrowserMetrics only (never the whole profile).
            # Disabled unless configured explicitly; see DEFAULT_BROWSER_METRICS_TMPFS.
            "browser_metrics_tmpfs": self._resolve_docker_option(
                getattr(sandbox_config, "browser_metrics_tmpfs", None),
                DEFAULT_BROWSER_METRICS_TMPFS,
            ),
            "mounts": sandbox_config.mounts or [],
            "environment": environment,
            # Disk governance is opt-in: both thresholds default to 0 so a
            # deployment cannot kill sandboxes by accident.
            "disk_usage_warn_bytes": int(getattr(sandbox_config, "disk_usage_warn_bytes", 0) or 0),
            "disk_usage_hard_limit_bytes": int(getattr(sandbox_config, "disk_usage_hard_limit_bytes", 0) or 0),
            "restart_failure_threshold": int(getattr(sandbox_config, "restart_failure_threshold", DEFAULT_RESTART_FAILURE_THRESHOLD) or 0),
            "restart_failure_window_seconds": int(getattr(sandbox_config, "restart_failure_window_seconds", DEFAULT_RESTART_FAILURE_WINDOW_SECONDS) or DEFAULT_RESTART_FAILURE_WINDOW_SECONDS),
            "restart_cooldown_seconds": int(getattr(sandbox_config, "restart_cooldown_seconds", DEFAULT_RESTART_COOLDOWN_SECONDS) or DEFAULT_RESTART_COOLDOWN_SECONDS),
            "tmpfs_mounts": list(getattr(sandbox_config, "tmpfs_mounts", []) or []),
            # provisioner URL for dynamic pod management (e.g. http://provisioner:8002)
            "provisioner_url": getattr(sandbox_config, "provisioner_url", None) or "",
        }

    @staticmethod
    def _resolve_limit(configured: str | None, default: str) -> str:
        """Apply the documented default unless the operator opted out with ``""``."""
        if configured is None:
            return default
        return configured

    @staticmethod
    def _resolve_docker_option(configured: str | None, default: str) -> str:
        """Resolve a Docker flag value: default when unset, ``""`` when disabled.

        ``"0"`` and empty/blank strings mean "do not pass the flag", which keeps
        the pre-existing docker run command available as a rollback path.
        """
        if configured is None:
            return default
        value = str(configured).strip()
        if value in {"", "0"}:
            return ""
        return value

    @staticmethod
    def _resolve_env_vars(env_config: dict[str, str]) -> dict[str, str]:
        """Resolve environment variable references (values starting with $)."""
        resolved = {}
        for key, value in env_config.items():
            if isinstance(value, str) and value.startswith("$"):
                env_name = value[1:]
                resolved[key] = os.environ.get(env_name, "")
            else:
                resolved[key] = str(value)
        return resolved

    # ── Run leases (protect in-flight runs from idle reclamation) ─────────

    def _pin_sandbox_run(self, sandbox_id: str) -> None:
        """Register one in-flight run using ``sandbox_id``.

        The durable run lease is what lets reconciliation (in any worker
        process) tell "run is executing, just not calling tools" apart from
        "owner crashed"; it is heartbeat-refreshed until release.
        """
        now = time.time()
        with self._lock:
            leases = self._run_leases
            lease = leases.get(sandbox_id)
            if lease is None:
                lease = _SandboxRunLease(count=1, acquired_at=now, last_renewed_at=now)
                leases[sandbox_id] = lease
            else:
                lease.count += 1
                lease.last_renewed_at = now
            thread_id = next((tid for tid, sid in self._thread_sandboxes.items() if sid == sandbox_id), None)
            count = lease.count
            acquired_at = lease.acquired_at
            # Persist under the same lock so pin/unpin cannot leave a stale
            # lease file behind after a fast acquire→release pair.
            self._write_run_lease(sandbox_id, thread_id, count, acquired_at, now)
        logger.info(
            "Pinned sandbox run lease",
            extra={"sandbox_id": sandbox_id, "thread_id": thread_id, "reason": "acquire"},
        )

    def _unpin_sandbox_run(self, sandbox_id: str) -> None:
        """Release one in-flight run reference for ``sandbox_id``."""
        with self._lock:
            lease = self._run_leases.get(sandbox_id)
            if lease is None:
                return
            lease.count -= 1
            if lease.count > 0:
                return
            self._run_leases.pop(sandbox_id, None)
            self._delete_run_lease(sandbox_id)
        logger.info(
            "Released sandbox run lease",
            extra={"sandbox_id": sandbox_id, "reason": "release"},
        )

    def _renew_run_lease_locked(self, sandbox_id: str, now: float) -> None:
        """Refresh the activity timestamp of an active lease (lock held)."""
        lease = self._run_leases.get(sandbox_id)
        if lease is not None:
            lease.last_renewed_at = now

    def _is_run_lease_active_locked(self, sandbox_id: str, now: float) -> bool:
        """Whether a fresh in-flight lease protects ``sandbox_id`` (lock held).

        Expired leases are dropped so a crashed run cannot pin a container
        forever; the container then returns to normal idle reclamation.
        """
        lease = self._run_leases.get(sandbox_id)
        if lease is None:
            return False
        if now - lease.acquired_at > AIO_RUN_LEASE_MAX_SECONDS:
            self._run_leases.pop(sandbox_id, None)
            thread_id = next((tid for tid, sid in self._thread_sandboxes.items() if sid == sandbox_id), None)
            logger.warning(
                "Sandbox run lease exceeded its maximum hold; allowing reclamation",
                extra={
                    "sandbox_id": sandbox_id,
                    "thread_id": thread_id,
                    "reason": "run_lease_expired",
                    "held_seconds": round(now - lease.acquired_at, 1),
                },
            )
            return False
        return True

    def _has_run_lease(self, sandbox_id: str) -> bool:
        with self._lock:
            return sandbox_id in self._run_leases

    # ── Liveness probing and self-healing ────────────────────────────────

    def _thread_id_for_sandbox(self, sandbox_id: str) -> str | None:
        with self._lock:
            return next((tid for tid, sid in self._thread_sandboxes.items() if sid == sandbox_id), None)

    def _sandbox_owner(self, sandbox_id: str) -> str | None:
        with self._lock:
            return self._sandbox_owners.get(sandbox_id)

    def _get_probe_lock(self, sandbox_id: str) -> threading.Lock:
        with self._lock:
            lock = self._probe_locks.get(sandbox_id)
            if lock is None:
                lock = threading.Lock()
                self._probe_locks[sandbox_id] = lock
            return lock

    def _probe_sandbox_handle(self, sandbox_id: str, info: SandboxInfo) -> bool:
        """Return whether the container is both running and serving its API."""
        try:
            if not self._backend.is_alive(info):
                return False
        except Exception as exc:
            logger.warning(
                "Sandbox container liveness probe failed",
                extra={"sandbox_id": sandbox_id, "reason": f"backend_is_alive_error:{exc}"},
            )
            return False
        if not info.sandbox_url:
            return False
        try:
            return check_sandbox_api_ready(
                _normalize_sandbox_access_url(info.sandbox_url),
                timeout=AIO_SANDBOX_PROBE_TIMEOUT_SECONDS,
            )
        except Exception as exc:
            logger.warning(
                "Sandbox API probe failed",
                extra={"sandbox_id": sandbox_id, "reason": f"api_probe_error:{exc}"},
            )
            return False

    def _mark_probe_ok_locked(self, sandbox_id: str, now: float | None = None) -> None:
        self._probe_ok_at[sandbox_id] = now if now is not None else time.time()

    def _probe_result_is_fresh(self, sandbox_id: str, now: float) -> bool:
        with self._lock:
            probed_at = self._probe_ok_at.get(sandbox_id)
        return probed_at is not None and (now - probed_at) < AIO_SANDBOX_PROBE_TTL_SECONDS

    def _forget_thread_mapping(self, sandbox_id: str) -> None:
        with self._lock:
            thread_ids = [tid for tid, sid in self._thread_sandboxes.items() if sid == sandbox_id]
            for thread_id in thread_ids:
                del self._thread_sandboxes[thread_id]

    def _invalidate_sandbox_handle(self, sandbox_id: str, *, reason: str, keep_thread_mapping: bool = False) -> None:
        """Drop a stale cached handle and best-effort destroy its container."""
        thread_ids_to_remove: list[str] = []
        with self._lock:
            info = self._sandbox_infos.pop(sandbox_id, None)
            self._sandboxes.pop(sandbox_id, None)
            self._last_activity.pop(sandbox_id, None)
            self._probe_ok_at.pop(sandbox_id, None)
            self._sandbox_owners.pop(sandbox_id, None)
            if not keep_thread_mapping:
                thread_ids_to_remove = [tid for tid, sid in self._thread_sandboxes.items() if sid == sandbox_id]
                for tid in thread_ids_to_remove:
                    del self._thread_sandboxes[tid]
        logger.warning(
            "Invalidated sandbox handle",
            extra={"sandbox_id": sandbox_id, "thread_id": thread_ids_to_remove[0] if thread_ids_to_remove else None, "reason": reason},
        )
        if info is None:
            return
        try:
            self._destroy_backend_info_if_owned(sandbox_id, info)
        except Exception as exc:
            logger.warning(
                "Failed to destroy invalidated sandbox container",
                extra={"sandbox_id": sandbox_id, "reason": str(exc)},
            )

    def _adopt_sandbox_for_recovery(
        self,
        thread_id: str,
        sandbox_id: str,
        *,
        owner_user_id: str | None,
    ) -> str | None:
        """Register a peer-owned container without taking durable ownership.

        Used only after a probe proved the local handle stale. The lifecycle
        record of the peer is remembered so this provider never renews or
        destroys a container it does not own.
        """
        try:
            info = self._backend.discover(sandbox_id)
        except Exception as exc:
            logger.warning(
                "Sandbox rediscovery failed during recovery",
                extra={"sandbox_id": sandbox_id, "thread_id": thread_id, "reason": str(exc)},
            )
            return None
        if info is None:
            return None
        try:
            resolved_owner = owner_user_id if owner_user_id is not None else get_effective_user_id()
            lifecycle_path = get_paths().thread_dir(thread_id, user_id=resolved_owner) / f".{sandbox_id}.lifecycle.json"
            sandbox = AioSandbox(id=sandbox_id, base_url=_normalize_sandbox_access_url(info.sandbox_url))
            with self._lock:
                self._sandboxes[sandbox_id] = sandbox
                self._sandbox_infos[sandbox_id] = info
                self._last_activity[sandbox_id] = time.time()
                self._thread_sandboxes[thread_id] = sandbox_id
                self._sandbox_owners[sandbox_id] = resolved_owner
                self._mark_probe_ok_locked(sandbox_id)
                if lifecycle_path.exists():
                    self._sandbox_lifecycle_paths[sandbox_id] = lifecycle_path
        except Exception as exc:
            logger.warning(
                "Sandbox recovery adoption failed",
                extra={"sandbox_id": sandbox_id, "thread_id": thread_id, "reason": str(exc)},
            )
            return None
        logger.warning(
            "Recovered sandbox by adopting a peer-owned container",
            extra={"sandbox_id": sandbox_id, "thread_id": thread_id, "reason": "recovered_adoption"},
        )
        return sandbox_id

    def _rebuild_sandbox_handle(self, sandbox_id: str, *, reason: str) -> Sandbox | None:
        """Rebuild a stale handle once, single-flighted per ``sandbox_id``."""
        cooldown_remaining = self._restart_circuit_open(sandbox_id)
        if cooldown_remaining > 0:
            raise SandboxRestartCircuitOpenError(
                f"Sandbox {sandbox_id} is cooling down after repeated failures ({cooldown_remaining:.0f}s left)",
                sandbox_id,
                cooldown_seconds=int(cooldown_remaining),
            )
        rebuild_lock = self._get_probe_lock(sandbox_id)
        if not rebuild_lock.acquire(timeout=AIO_SANDBOX_REBUILD_LOCK_TIMEOUT_SECONDS):
            logger.error(
                "Timed out waiting for the sandbox rebuild lock",
                extra={"sandbox_id": sandbox_id, "reason": f"rebuild_lock_timeout:{reason}"},
            )
            return None
        try:
            now = time.time()
            with self._lock:
                sandbox = self._sandboxes.get(sandbox_id)
                info = self._sandbox_infos.get(sandbox_id)
            # A concurrent caller may have healed the handle while we waited.
            if sandbox is not None and self._probe_result_is_fresh(sandbox_id, now):
                return sandbox
            if sandbox is not None and info is not None and self._probe_sandbox_handle(sandbox_id, info):
                with self._lock:
                    self._mark_probe_ok_locked(sandbox_id, now)
                return sandbox

            thread_id = self._thread_id_for_sandbox(sandbox_id)
            owner_user_id = self._sandbox_owner(sandbox_id)
            logger.warning(
                "Rebuilding unusable sandbox handle",
                extra={"sandbox_id": sandbox_id, "thread_id": thread_id, "reason": reason},
            )
            # Keep the thread mapping during the rebuild so concurrent callers
            # wait on the rebuild lock instead of observing a missing handle.
            self._invalidate_sandbox_handle(sandbox_id, reason=reason, keep_thread_mapping=True)
            if thread_id is None:
                logger.warning(
                    "Cannot rebuild sandbox without a thread mapping",
                    extra={"sandbox_id": sandbox_id, "reason": reason},
                )
                return None
            if owner_user_id is None:
                with self._lock:
                    owner_user_id = self._thread_owners.get(thread_id)
            try:
                rebuilt_id = self._acquire_internal(thread_id, user_id=owner_user_id)
            except SandboxQuotaExceededError:
                self._forget_thread_mapping(sandbox_id)
                raise
            except Exception as exc:
                adopted_id = self._adopt_sandbox_for_recovery(
                    thread_id,
                    sandbox_id,
                    owner_user_id=owner_user_id,
                )
                if adopted_id is not None:
                    self._clear_restart_failures(sandbox_id)
                    return self._sandboxes.get(adopted_id)
                self._forget_thread_mapping(sandbox_id)
                logger.error(
                    "Sandbox rebuild failed",
                    extra={"sandbox_id": sandbox_id, "thread_id": thread_id, "reason": str(exc)},
                )
                if self._record_restart_failure(sandbox_id):
                    self._trip_restart_circuit(sandbox_id, reason="rebuild_failed")
                    raise SandboxRestartCircuitOpenError(
                        f"Sandbox {sandbox_id} failed to rebuild repeatedly and is cooling down",
                        sandbox_id,
                        cooldown_seconds=self._restart_cooldown_seconds(),
                    ) from exc
                return None
            if rebuilt_id != sandbox_id:
                self._forget_thread_mapping(sandbox_id)
                logger.error(
                    "Sandbox rebuild produced an unexpected sandbox id",
                    extra={
                        "sandbox_id": sandbox_id,
                        "thread_id": thread_id,
                        "reason": f"rebuilt_as:{rebuilt_id}",
                    },
                )
                self._record_restart_failure(sandbox_id)
                return None
            self._clear_restart_failures(sandbox_id)
            with self._lock:
                return self._sandboxes.get(rebuilt_id)
        finally:
            rebuild_lock.release()

    def recover(self, sandbox_id: str) -> Sandbox | None:
        """Rebuild a sandbox after a connection-level tool failure.

        Never raises: a failed rebuild yields ``None`` so callers can report a
        structured "sandbox unavailable" error. A tripped restart circuit is
        reported the same way, which stops the rebuild storm.
        """
        cooldown_remaining = self._restart_circuit_open(sandbox_id)
        if cooldown_remaining > 0:
            logger.warning(
                "Sandbox recovery skipped: restart circuit is open",
                extra={
                    "sandbox_id": sandbox_id,
                    "cooldown_seconds": int(cooldown_remaining),
                    "error_code": "sandbox_restart_circuit_open",
                },
            )
            return None
        with self._lock:
            known = sandbox_id in self._sandboxes or sandbox_id in self._sandbox_infos
        if not known:
            return None
        try:
            return self._rebuild_sandbox_handle(sandbox_id, reason="tool_connection_error")
        except SandboxRestartCircuitOpenError as exc:
            logger.warning(
                "Sandbox rebuild refused by the restart circuit",
                extra={"sandbox_id": sandbox_id, "reason": str(exc)},
            )
            return None
        except Exception as exc:
            logger.error(
                "Unhandled error while rebuilding sandbox",
                extra={"sandbox_id": sandbox_id, "reason": str(exc)},
            )
            return None

    def _reconcile_cached_sandboxes(self) -> None:
        """Periodically probe cached handles and heal/drop the unusable ones."""
        with self._lock:
            candidates = [(sid, info) for sid, info in self._sandbox_infos.items() if sid in self._sandboxes]
        now = time.time()
        for sandbox_id, info in candidates:
            if self._probe_result_is_fresh(sandbox_id, now):
                continue
            if self._probe_sandbox_handle(sandbox_id, info):
                with self._lock:
                    self._mark_probe_ok_locked(sandbox_id)
                self._clear_restart_failures(sandbox_id)
                continue
            thread_id = self._thread_id_for_sandbox(sandbox_id)
            with self._lock:
                pinned = self._is_run_lease_active_locked(sandbox_id, now)
            logger.warning(
                "Periodic probe found an unusable sandbox handle",
                extra={"sandbox_id": sandbox_id, "thread_id": thread_id, "reason": "periodic_probe_failed"},
            )
            if self._record_restart_failure(sandbox_id):
                # Repeated probe failures: destroy once and cool down instead
                # of rebuilding on every tick.
                self._trip_restart_circuit(sandbox_id, reason="periodic_probe_failed")
                continue
            if pinned and thread_id is not None:
                try:
                    self._rebuild_sandbox_handle(sandbox_id, reason="periodic_probe_failed")
                except SandboxRestartCircuitOpenError:
                    logger.warning(
                        "Periodic sandbox rebuild skipped: restart circuit is open",
                        extra={"sandbox_id": sandbox_id},
                    )
            else:
                self._invalidate_sandbox_handle(sandbox_id, reason="periodic_probe_failed")

    # ── Disk governance ──────────────────────────────────────────────────

    def _sample_sandbox_disk_usage(self) -> None:
        """Warn / reclaim sandboxes whose writable layer grows without bound.

        Both thresholds default to 0 (disabled). A container is only destroyed
        when it exceeds the hard limit *and* holds no run lease, so an active
        run is never interrupted.
        """
        warn_bytes = int(self._config.get("disk_usage_warn_bytes") or 0)
        hard_bytes = int(self._config.get("disk_usage_hard_limit_bytes") or 0)
        if warn_bytes <= 0 and hard_bytes <= 0:
            return
        try:
            usage = self._backend.writable_layer_bytes()
        except Exception as exc:
            logger.debug("Sandbox writable layer sampling failed: %s", exc)
            return
        if not usage:
            return

        prefix = f"{self._config.get('container_prefix', DEFAULT_CONTAINER_PREFIX)}-"
        now = time.time()
        for container_name, size in usage.items():
            if not container_name.startswith(prefix):
                continue
            sandbox_id = container_name[len(prefix) :]
            if warn_bytes > 0 and size >= warn_bytes:
                logger.warning(
                    "Sandbox writable layer is large",
                    extra={
                        "sandbox_id": sandbox_id,
                        "container_name": container_name,
                        "size_bytes": size,
                        "warn_bytes": warn_bytes,
                        "hard_limit_bytes": hard_bytes,
                    },
                )
            if hard_bytes <= 0 or size < hard_bytes:
                continue
            with self._lock:
                pinned = self._is_run_lease_active_locked(sandbox_id, now)
            durable_pinned = False
            if not pinned:
                try:
                    durable_pinned = self._is_run_lease_live(sandbox_id, now)
                except Exception:
                    durable_pinned = False
            if pinned or durable_pinned:
                logger.warning(
                    "Sandbox writable layer exceeds the hard limit but the sandbox has an active run lease; not reclaiming",
                    extra={
                        "sandbox_id": sandbox_id,
                        "size_bytes": size,
                        "hard_limit_bytes": hard_bytes,
                    },
                )
                continue
            logger.error(
                "Reclaiming sandbox whose writable layer exceeds the hard limit",
                extra={
                    "sandbox_id": sandbox_id,
                    "container_name": container_name,
                    "size_bytes": size,
                    "hard_limit_bytes": hard_bytes,
                },
            )
            try:
                self.destroy(sandbox_id)
            except Exception:
                logger.exception("Failed to reclaim oversized sandbox %s", sandbox_id)

    @staticmethod
    def _cleanup_browser_metrics_best_effort(sandbox: Sandbox | None) -> None:
        """Delete the container's browser metrics directory; never fail a cold start."""
        if sandbox is None:
            return
        sandbox_id = getattr(sandbox, "id", None)
        try:
            output = sandbox.execute_command(BROWSER_METRICS_CLEANUP_COMMAND)
        except Exception:
            logger.warning(
                "Browser metrics cleanup command failed after sandbox cold start",
                extra={"sandbox_id": sandbox_id},
                exc_info=True,
            )
            return
        if BROWSER_METRICS_CLEANUP_MARKER not in (output or ""):
            logger.warning(
                "Browser metrics cleanup did not succeed after sandbox cold start",
                extra={"sandbox_id": sandbox_id, "command_output": (output or "")[-500:]},
            )
            return
        logger.info("Cleaned browser metrics after sandbox cold start", extra={"sandbox_id": sandbox_id})

    # ── Crash circuit breaker ────────────────────────────────────────────

    def _restart_failure_window(self) -> float:
        return float(self._config.get("restart_failure_window_seconds") or DEFAULT_RESTART_FAILURE_WINDOW_SECONDS)

    def _restart_cooldown_seconds(self) -> int:
        return int(self._config.get("restart_cooldown_seconds") or DEFAULT_RESTART_COOLDOWN_SECONDS)

    def _restart_circuit_open(self, sandbox_id: str, now: float | None = None) -> float:
        """Return remaining cooldown seconds, or 0 when rebuilds are allowed."""
        now = time.time() if now is None else now
        with self._lock:
            until = self._restart_cooldown_until.get(sandbox_id)
            if until is None:
                return 0.0
            if now >= until:
                self._restart_cooldown_until.pop(sandbox_id, None)
                self._restart_failures.pop(sandbox_id, None)
                return 0.0
            return until - now

    def _record_restart_failure(self, sandbox_id: str) -> bool:
        """Record one failure; return True when the breaker just tripped."""
        threshold = int(self._config.get("restart_failure_threshold") or 0)
        if threshold <= 0:
            return False
        now = time.time()
        window = self._restart_failure_window()
        with self._lock:
            failures = [stamp for stamp in self._restart_failures.get(sandbox_id, []) if now - stamp <= window]
            failures.append(now)
            if len(failures) < threshold:
                self._restart_failures[sandbox_id] = failures
                return False
            self._restart_failures[sandbox_id] = []
            self._restart_cooldown_until[sandbox_id] = now + self._restart_cooldown_seconds()
        return True

    def _clear_restart_failures(self, sandbox_id: str) -> None:
        with self._lock:
            self._restart_failures.pop(sandbox_id, None)
            self._restart_cooldown_until.pop(sandbox_id, None)

    def _trip_restart_circuit(self, sandbox_id: str, *, reason: str) -> None:
        """Destroy a sandbox that keeps failing and start its cooldown."""
        cooldown = self._restart_cooldown_seconds()
        logger.error(
            "Sandbox restart circuit open: destroying sandbox and refusing rebuilds during cooldown",
            extra={
                "sandbox_id": sandbox_id,
                "reason": reason,
                "cooldown_seconds": cooldown,
                "error_code": "sandbox_restart_circuit_open",
            },
        )
        try:
            self.destroy(sandbox_id)
        except Exception:
            logger.exception("Failed to destroy sandbox %s while tripping its restart circuit", sandbox_id)

    # ── Capacity: per-user quota + global protection line ────────────────

    def _per_user_sandbox_limit(self) -> int:
        configured = self._config.get("max_sandboxes_per_user")
        return int(configured) if configured else DEFAULT_MAX_SANDBOXES_PER_USER

    def _global_container_limit(self) -> int:
        configured = self._config.get("max_containers")
        if configured:
            return int(configured)
        replicas = self._config.get("replicas", DEFAULT_REPLICAS)
        return max(int(replicas) * 2, 8)

    def _tracked_sandbox_count(self) -> int:
        with self._lock:
            return len(self._sandboxes) + len(self._warm_pool)

    def _current_container_count(self) -> int:
        """Best-effort host-wide container count, falling back to the local view."""
        local = self._tracked_sandbox_count()
        if not isinstance(self._backend, LocalContainerBackend):
            return local
        try:
            return max(local, len(self._backend.list_running()))
        except Exception as exc:
            logger.warning("Failed to count host sandbox containers: %s", exc)
            return local

    def _count_user_sandboxes(self, user_id: str) -> int:
        """Count the sandboxes of *user_id* that this process knows about.

        The ownership map lives in the provider instance, so the quota is
        counted per gateway process: with several worker processes the
        effective allowance is the configured value per process.  This is
        documented on ``max_sandboxes_per_user``.
        """
        with self._lock:
            return sum(1 for sandbox_id, owner in self._sandbox_owners.items() if owner == user_id)

    def _idle_candidates_for_user(self, user_id: str) -> list[tuple[float, str]]:
        """Return (idle_since, sandbox_id) for reclaimable sandboxes of a user."""
        now = time.time()
        candidates: list[tuple[float, str]] = []
        with self._lock:
            for sandbox_id, (_, released_at) in self._warm_pool.items():
                if self._sandbox_owners.get(sandbox_id) == user_id:
                    candidates.append((released_at, sandbox_id))
            for sandbox_id, last_activity in self._last_activity.items():
                if self._sandbox_owners.get(sandbox_id) != user_id:
                    continue
                if self._is_run_lease_active_locked(sandbox_id, now):
                    continue
                candidates.append((last_activity, sandbox_id))
        return sorted(candidates)

    def _idle_candidates_global(self) -> list[tuple[float, str]]:
        now = time.time()
        candidates: list[tuple[float, str]] = []
        with self._lock:
            for sandbox_id, (_, released_at) in self._warm_pool.items():
                candidates.append((released_at, sandbox_id))
            for sandbox_id, last_activity in self._last_activity.items():
                if self._is_run_lease_active_locked(sandbox_id, now):
                    continue
                candidates.append((last_activity, sandbox_id))
        return sorted(candidates)

    def _reclaim_sandbox_for_capacity(self, sandbox_id: str, *, reason: str) -> bool:
        with self._lock:
            parked = sandbox_id in self._warm_pool
        try:
            if parked:
                with self._lock:
                    entry = self._warm_pool.pop(sandbox_id, None)
                if entry is None:
                    return False
                info, _ = entry
                destroyed = self._destroy_backend_info_if_owned(sandbox_id, info)
            else:
                self.destroy(sandbox_id)
                destroyed = True
        except Exception as exc:
            logger.warning(
                "Failed to reclaim sandbox for capacity",
                extra={"sandbox_id": sandbox_id, "reason": f"{reason}:{exc}"},
            )
            return False
        if destroyed:
            logger.warning(
                "Reclaimed idle sandbox to free capacity",
                extra={"sandbox_id": sandbox_id, "reason": reason},
            )
        return destroyed

    def _enforce_container_capacity(self, sandbox_id: str, *, owner_user_id: str) -> None:
        """Enforce the per-user quota and the global protection line.

        Per-user: reclaim that user's oldest idle sandboxes first; if the user
        still holds the limit, only that user's new sandbox is rejected.

        Global: run reconciliation first (host containers, expired leases),
        then reclaim idle sandboxes; only if capacity is still exhausted is the
        new creation rejected. Running runs are never interrupted.
        """
        user_limit = self._per_user_sandbox_limit()
        if self._count_user_sandboxes(owner_user_id) >= user_limit:
            for _, candidate in self._idle_candidates_for_user(owner_user_id):
                if candidate == sandbox_id:
                    continue
                if self._count_user_sandboxes(owner_user_id) < user_limit:
                    break
                self._reclaim_sandbox_for_capacity(candidate, reason="per_user_quota")
            if self._count_user_sandboxes(owner_user_id) >= user_limit:
                logger.error(
                    "Sandbox per-user quota reached; rejecting new sandbox",
                    extra={
                        "sandbox_id": sandbox_id,
                        "user_id": owner_user_id,
                        "reason": f"per_user_quota:{user_limit}",
                    },
                )
                raise SandboxQuotaExceededError(
                    f"Sandbox quota exceeded for the current user ({user_limit} sandboxes in use). "
                    "Reuse an existing conversation or wait for idle sandboxes to be reclaimed.",
                    user_id=owner_user_id,
                    limit=user_limit,
                )

        global_limit = self._global_container_limit()
        if self._current_container_count() < global_limit:
            return

        # Protection line: heal before rejecting. Reconciliation uses the host
        # container list, so leaked dictionary entries cannot permanently
        # consume capacity.
        logger.warning(
            "Sandbox container count reached the global threshold; forcing reconciliation",
            extra={"sandbox_id": sandbox_id, "reason": f"global_threshold:{global_limit}"},
        )
        self._reconcile_orphans()
        try:
            self._backend.prune_dead_containers()
        except Exception as exc:
            logger.warning("Failed to prune dead containers during capacity pressure: %s", exc)
        self._scavenge_untracked_containers()

        while self._current_container_count() >= global_limit:
            candidates = [candidate for candidate in self._idle_candidates_global() if candidate[1] != sandbox_id]
            if not candidates:
                break
            if not self._reclaim_sandbox_for_capacity(candidates[0][1], reason="global_capacity"):
                break

        if self._current_container_count() >= global_limit:
            active = self._current_container_count()
            logger.error(
                "Sandbox capacity exhausted after reconciliation; rejecting new sandbox creation",
                extra={"sandbox_id": sandbox_id, "reason": f"global_capacity:{active}/{global_limit}"},
            )
            raise SandboxCapacityError(
                f"Sandbox capacity is exhausted ({active}/{global_limit}) and all remaining sandboxes are in use. "
                "Running conversations are unaffected; retry when an idle sandbox is reclaimed.",
                active=active,
                limit=global_limit,
            )

    def _scavenge_untracked_containers(self) -> int:
        """Reclaim host containers that no process tracks anymore.

        This path deliberately uses the host container list instead of local
        dictionaries, so a leaked local cache can never hold capacity forever.
        Conservative guards: only local containers, never a peer-owned sandbox,
        never a container inside the creation grace window, and healthy recent
        containers are left alone.
        """
        if not isinstance(self._backend, LocalContainerBackend):
            return 0
        with self._lock:
            foreign_owned = self._foreign_owned_sandbox_ids
            known = set(self._sandboxes) | set(self._warm_pool) | set(self._sandbox_infos)
        if foreign_owned is None:
            logger.debug("Skipping orphan scavenging until reconciliation reports ownership state")
            return 0
        try:
            running = self._backend.list_running()
        except Exception as exc:
            logger.warning("Failed to enumerate containers while scavenging: %s", exc)
            return 0
        now = time.time()
        reclaimed = 0
        for info in running:
            if info.sandbox_id in known or info.sandbox_id in foreign_owned:
                continue
            age = now - info.created_at if info.created_at else 0.0
            if age < AIO_ORPHAN_CONTAINER_GRACE_SECONDS:
                continue
            if self._probe_sandbox_handle(info.sandbox_id, info) and age < AIO_ORPHAN_CONTAINER_RECLAIM_SECONDS:
                continue
            logger.warning(
                "Reclaiming untracked sandbox container",
                extra={
                    "sandbox_id": info.sandbox_id,
                    "reason": f"untracked_container_age:{int(age)}s",
                },
            )
            try:
                self._backend.destroy(info)
                reclaimed += 1
            except Exception as exc:
                logger.warning(
                    "Failed to reclaim untracked sandbox container",
                    extra={"sandbox_id": info.sandbox_id, "reason": str(exc)},
                )
        if reclaimed:
            logger.warning("Scavenger reclaimed %s untracked sandbox container(s)", reclaimed)
        return reclaimed

    # ── Startup reconciliation ────────────────────────────────────────────

    def _reconcile_orphans(self) -> None:
        """Destroy only sandboxes whose durable owner lease permits cleanup.

        Backend discovery is observational: it never grants ownership. Live
        records are left alone. Expired ``creating``/``active`` records are
        fenced to ``cleanup_pending`` under the sandbox lock before destroy.
        """
        try:
            running = self._backend.list_running()
        except Exception as e:
            logger.warning(f"Failed to enumerate running containers during startup reconciliation: {e}")
            with self._lock:
                self._foreign_owned_sandbox_ids = None
            return

        lifecycle_records: dict[str, Path] = {}
        records_scanned = True
        try:
            for path in get_paths().base_dir.rglob(".*.lifecycle.json"):
                state = _read_sandbox_lifecycle_state(path)
                sandbox_id = state.get("sandbox_id") if state is not None else None
                if state is not None and isinstance(sandbox_id, str):
                    lifecycle_records[sandbox_id] = path
        except OSError as exc:
            records_scanned = False
            logger.warning("Failed to scan durable sandbox cleanup records: %s", exc)

        current_time = time.time()
        running_ids = {info.sandbox_id for info in running}
        foreign_owned: set[str] = set()
        with self._lock:
            locally_tracked = set(self._sandboxes) | set(self._warm_pool)
            creating_locally = {operation.sandbox_id for operation in self._backend_create_operations.values()}

        for info in running:
            lifecycle_path = lifecycle_records.get(info.sandbox_id)
            if lifecycle_path is not None:
                lock_file: TextIO | None = None
                try:
                    lock_file = _open_and_lock_file(lifecycle_path.parent / f"{info.sandbox_id}.lock")
                    state = _read_sandbox_lifecycle_state(lifecycle_path)
                    if state is None or state.get("sandbox_id") != info.sandbox_id:
                        foreign_owned.add(info.sandbox_id)
                        continue
                    lifecycle_state = state.get("state")
                    lease_expires_at = state.get("lease_expires_at")
                    if lifecycle_state in {"creating", "active", "adopted"}:
                        if isinstance(lease_expires_at, (int, float)) and lease_expires_at > current_time:
                            foreign_owned.add(info.sandbox_id)
                            continue
                        if lease_expires_at is None:
                            created_at = state.get("created_at")
                            if isinstance(created_at, (int, float)) and (created_at + AIO_LIFECYCLE_LEASE_SECONDS > current_time):
                                foreign_owned.add(info.sandbox_id)
                                continue
                        # A live run lease means the run is still executing (for
                        # example a long LLM turn with no tool calls). Renew the
                        # lifecycle lease instead of fencing the container.
                        if self._has_in_process_run_lease(info.sandbox_id, current_time) or self._is_run_lease_live(info.sandbox_id, current_time):
                            _write_sandbox_lifecycle_state(
                                lifecycle_path,
                                {
                                    **state,
                                    "lease_expires_at": current_time + AIO_LIFECYCLE_LEASE_SECONDS,
                                },
                            )
                            foreign_owned.add(info.sandbox_id)
                            logger.info(
                                "Kept sandbox with a live run lease during reconciliation",
                                extra={
                                    "sandbox_id": info.sandbox_id,
                                    "thread_id": state.get("thread_id"),
                                    "reason": "live_run_lease",
                                },
                            )
                            continue
                        # A live sibling worker owns the record; it renews its own
                        # leases. Do not fence it just because its renewal tick
                        # was delayed.
                        if self._is_peer_instance_alive(state, current_time):
                            foreign_owned.add(info.sandbox_id)
                            logger.info(
                                "Kept sandbox owned by a live peer provider",
                                extra={
                                    "sandbox_id": info.sandbox_id,
                                    "thread_id": state.get("thread_id"),
                                    "reason": "live_peer_instance",
                                },
                            )
                            continue
                        state = {
                            **state,
                            "state": "cleanup_pending",
                            "cleanup_not_before": current_time,
                        }
                        _write_sandbox_lifecycle_state(lifecycle_path, state)
                        lifecycle_state = "cleanup_pending"
                    if lifecycle_state == "cleanup_pending":
                        pending_since = state.get("cleanup_not_before") or state.get("created_at")
                        if isinstance(pending_since, (int, float)) and (current_time - pending_since) > AIO_CLEANUP_PENDING_ALERT_SECONDS:
                            logger.error(
                                "Sandbox cleanup has been pending for too long; retrying destroy",
                                extra={"sandbox_id": info.sandbox_id, "reason": "cleanup_pending_timeout"},
                            )
                        self._backend.destroy(info)
                        lifecycle_path.unlink(missing_ok=True)
                        logger.info("Recovered fenced sandbox cleanup for %s", info.sandbox_id)
                        continue
                except Exception as exc:
                    foreign_owned.add(info.sandbox_id)
                    logger.warning("Failed to recover durable sandbox cleanup for %s: %s", info.sandbox_id, exc)
                    continue
                finally:
                    if lock_file is not None:
                        _unlock_and_close_file(lock_file)
                continue
            logger.debug("Observed unowned sandbox %s; leaving it to its owner", info.sandbox_id)

        # Converge records whose container no longer exists. Previously these
        # lingered forever (some since months), permanently poisoning every
        # future reconciliation pass.
        for sandbox_id, lifecycle_path in lifecycle_records.items():
            if sandbox_id in running_ids:
                continue
            if sandbox_id in locally_tracked or sandbox_id in creating_locally:
                continue
            state = _read_sandbox_lifecycle_state(lifecycle_path)
            if state is None:
                continue
            lifecycle_state = state.get("state")
            lease_expires_at = state.get("lease_expires_at")
            if lifecycle_state == "cleanup_pending":
                lifecycle_path.unlink(missing_ok=True)
                logger.info(
                    "Removed completed sandbox cleanup record",
                    extra={"sandbox_id": sandbox_id, "reason": "cleanup_completed"},
                )
                continue
            if lifecycle_state not in {"creating", "active", "adopted"}:
                continue
            if isinstance(lease_expires_at, (int, float)) and lease_expires_at > current_time:
                continue
            if self._has_in_process_run_lease(sandbox_id, current_time) or self._is_run_lease_live(sandbox_id, current_time):
                continue
            if self._is_peer_instance_alive(state, current_time):
                continue
            if lifecycle_state == "creating":
                created_at = state.get("created_at")
                if isinstance(created_at, (int, float)) and (
                    current_time - created_at < AIO_LATE_CREATE_COMPENSATION_TIMEOUT_SECONDS + AIO_CLEANUP_PENDING_MATERIALIZATION_GRACE_SECONDS
                ):
                    continue
            lifecycle_path.unlink(missing_ok=True)
            logger.info(
                "Removed stale sandbox lifecycle record for a missing container",
                extra={"sandbox_id": sandbox_id, "reason": "container_missing"},
            )

        with self._lock:
            self._foreign_owned_sandbox_ids = foreign_owned if records_scanned else None

        logger.info("Lifecycle reconciliation complete: %s backend sandbox(es) observed", len(running))

    # ── Deterministic ID ─────────────────────────────────────────────────

    @staticmethod
    def _deterministic_sandbox_id(thread_id: str) -> str:
        """Generate a deterministic sandbox ID from a thread ID.

        Ensures all processes derive the same sandbox_id for a given thread,
        enabling cross-process sandbox discovery without shared memory.
        """
        return hashlib.sha256(thread_id.encode()).hexdigest()[:8]

    # ── Mount helpers ────────────────────────────────────────────────────

    def _get_extra_mounts(
        self,
        thread_id: str | None,
        *,
        user_id: str | None = None,
    ) -> list[tuple[str, str, bool]]:
        """Collect all extra mounts for a sandbox (thread-specific + skills)."""
        mounts: list[tuple[str, str, bool]] = []

        if thread_id:
            mounts.extend(self._get_thread_mounts(thread_id, user_id=user_id))
            logger.info(f"Adding thread mounts for thread {thread_id}: {mounts}")

        skills_mount = self._get_skills_mount()
        if skills_mount:
            mounts.append(skills_mount)
            logger.info(f"Adding skills mount: {skills_mount}")

        return mounts

    @staticmethod
    def _get_thread_mounts(
        thread_id: str,
        *,
        user_id: str | None = None,
    ) -> list[tuple[str, str, bool]]:
        """Get volume mounts for a thread's data directories.

        Creates directories if they don't exist (lazy initialization).
        Mount sources use host_base_dir so that when running inside Docker with a
        mounted Docker socket (DooD), the host Docker daemon can resolve the paths.
        """
        paths = get_paths()
        resolved_user_id = user_id if user_id is not None else get_effective_user_id()
        paths.ensure_thread_dirs(thread_id, user_id=resolved_user_id)

        return [
            (paths.host_sandbox_work_dir(thread_id, user_id=resolved_user_id), f"{VIRTUAL_PATH_PREFIX}/workspace", False),
            (paths.host_sandbox_uploads_dir(thread_id, user_id=resolved_user_id), f"{VIRTUAL_PATH_PREFIX}/uploads", False),
            (paths.host_sandbox_outputs_dir(thread_id, user_id=resolved_user_id), f"{VIRTUAL_PATH_PREFIX}/outputs", False),
            # ACP workspace: read-only inside the sandbox (lead agent reads results;
            # the ACP subprocess writes from the host side, not from within the container).
            (paths.host_acp_workspace_dir(thread_id, user_id=resolved_user_id), "/mnt/acp-workspace", True),
        ]

    @staticmethod
    def _get_skills_mount() -> tuple[str, str, bool] | None:
        """Get the skills directory mount configuration.

        Mount source uses DEER_FLOW_HOST_SKILLS_PATH when running inside Docker (DooD)
        so the host Docker daemon can resolve the path.
        """
        try:
            config = get_app_config()
            skills_path = config.skills.get_skills_path()
            container_path = config.skills.container_path

            if skills_path.exists():
                # When running inside Docker with DooD, use host-side skills path.
                host_skills = os.environ.get("DEER_FLOW_HOST_SKILLS_PATH") or str(skills_path)
                return (host_skills, container_path, True)  # Read-only for security
        except Exception as e:
            logger.warning(f"Could not setup skills mount: {e}")
        return None

    # ── Idle timeout management ──────────────────────────────────────────

    def _start_idle_checker(self) -> None:
        """Start the background thread that checks for idle sandboxes."""
        self._idle_checker_thread = threading.Thread(
            target=self._idle_checker_loop,
            name="sandbox-idle-checker",
            daemon=True,
        )
        self._idle_checker_thread.start()
        logger.info(f"Started idle checker thread (timeout: {self._config.get('idle_timeout', DEFAULT_IDLE_TIMEOUT)}s)")

    def _idle_checker_loop(self) -> None:
        idle_timeout = self._config.get("idle_timeout", DEFAULT_IDLE_TIMEOUT)
        while not self._idle_checker_stop.wait(timeout=IDLE_CHECK_INTERVAL):
            try:
                # Renew before reconciling so this same thread always observes a
                # fresh lease for sandboxes it owns (belt and braces alongside
                # the independent heartbeat thread).
                self._renew_owned_lifecycle_leases()
                self._reconcile_orphans()
                self._reconcile_cached_sandboxes()
                if idle_timeout > 0:
                    self._cleanup_idle_sandboxes(idle_timeout)
                # Containers that died on their own (crash, OOM kill, failed
                # --rm) are invisible to every path above, which only looks at
                # running containers, yet still hold their writable layer.
                self._backend.prune_dead_containers()
                # Independent scavenger: reconcile against the host container
                # list so leaked dictionaries cannot hold capacity forever.
                self._scavenge_untracked_containers()
                # Disk governance runs on the same tick: sampling is cheap
                # (one docker ps -s) and both thresholds are opt-in.
                self._sample_sandbox_disk_usage()
            except Exception as e:
                logger.error(f"Error in idle checker loop: {e}")

    def _renew_owned_lifecycle_leases(self) -> int:
        """Renew durable records still owned by this provider instance."""
        renewed = 0
        with self._lock:
            paths = set(getattr(self, "_sandbox_lifecycle_paths", {}).values())
            paths.update(operation.lifecycle_state_path for operation in getattr(self, "_backend_create_operations", {}).values() if operation.lifecycle_state_path is not None)
        for path in paths:
            state = _read_sandbox_lifecycle_state(path)
            sandbox_id = state.get("sandbox_id") if state is not None else None
            if not isinstance(sandbox_id, str):
                continue
            lock_file: TextIO | None = None
            try:
                lock_file = _open_and_lock_file(path.parent / f"{sandbox_id}.lock")
                state = _read_sandbox_lifecycle_state(path)
                if state is None or state.get("owner_instance_id") != self._provider_instance_id() or state.get("state") not in {"creating", "active", "adopted"}:
                    continue
                _write_sandbox_lifecycle_state(
                    path,
                    {
                        **state,
                        "lease_expires_at": time.time() + AIO_LIFECYCLE_LEASE_SECONDS,
                    },
                )
                renewed += 1
            except OSError as exc:
                logger.warning("Failed to renew sandbox lifecycle lease for %s: %s", sandbox_id, exc)
            finally:
                if lock_file is not None:
                    _unlock_and_close_file(lock_file)
        return renewed

    # ── Cross-process heartbeat (run leases and instance liveness) ────────

    @staticmethod
    def _sandbox_state_dir(kind: str) -> Path:
        directory = get_paths().base_dir / "sandbox-state" / kind
        directory.mkdir(parents=True, exist_ok=True)
        return directory

    @classmethod
    def _run_lease_path(cls, sandbox_id: str) -> Path:
        return cls._sandbox_state_dir("runs") / f"{sandbox_id}.json"

    def _instance_heartbeat_path(self, instance_id: str | None = None) -> Path:
        return self._sandbox_state_dir("instances") / f"{instance_id or self._provider_instance_id()}.json"

    @staticmethod
    def _write_json_atomic(path: Path, payload: dict) -> None:
        tmp_path = path.with_name(f".{path.name}.{uuid.uuid4().hex}.tmp")
        tmp_path.write_text(json.dumps(payload, sort_keys=True), encoding="utf-8")
        os.replace(tmp_path, path)

    @staticmethod
    def _read_json_file(path: Path) -> dict | None:
        try:
            raw = path.read_text(encoding="utf-8")
        except OSError:
            return None
        try:
            parsed = json.loads(raw)
        except (TypeError, ValueError):
            return None
        return parsed if isinstance(parsed, dict) else None

    def _write_instance_heartbeat(self) -> None:
        try:
            self._write_json_atomic(
                self._instance_heartbeat_path(),
                {
                    "instance_id": self._provider_instance_id(),
                    "pid": os.getpid(),
                    "heartbeat_at": time.time(),
                },
            )
        except OSError as exc:
            logger.warning("Failed to write sandbox instance heartbeat: %s", exc)

    def _is_peer_instance_alive(self, state: dict, now: float) -> bool:
        """Whether the lifecycle owner is a live sibling process.

        When GATEWAY_WORKERS > 1 each worker renews leases independently. A
        worker whose renewal is delayed (busy event loop, blocked IO) must not
        be treated as dead, otherwise another worker fences its running
        container. The shared instance heartbeat is the cross-process signal.
        """
        owner = state.get("owner_instance_id")
        if not isinstance(owner, str) or owner == self._provider_instance_id():
            return False
        record = self._read_json_file(self._instance_heartbeat_path(owner))
        heartbeat_at = record.get("heartbeat_at") if record is not None else None
        return isinstance(heartbeat_at, (int, float)) and (now - heartbeat_at) <= AIO_INSTANCE_HEARTBEAT_TTL_SECONDS

    def _is_run_lease_live(self, sandbox_id: str, now: float) -> bool:
        """Whether any process currently has an in-flight run on the sandbox."""
        record = self._read_json_file(self._run_lease_path(sandbox_id))
        heartbeat_at = record.get("heartbeat_at") if record is not None else None
        return isinstance(heartbeat_at, (int, float)) and (now - heartbeat_at) <= AIO_RUN_LEASE_TTL_SECONDS

    def _has_in_process_run_lease(self, sandbox_id: str, now: float) -> bool:
        """In-memory run lease check, independent of the shared lease file."""
        with self._lock:
            lease = self._run_leases.get(sandbox_id)
            return lease is not None and (now - lease.acquired_at) <= AIO_RUN_LEASE_MAX_SECONDS

    def _write_run_lease(self, sandbox_id: str, thread_id: str | None, count: int, acquired_at: float, heartbeat_at: float) -> None:
        try:
            self._write_json_atomic(
                self._run_lease_path(sandbox_id),
                {
                    "sandbox_id": sandbox_id,
                    "thread_id": thread_id,
                    "owner_instance_id": self._provider_instance_id(),
                    "count": count,
                    "acquired_at": acquired_at,
                    "heartbeat_at": heartbeat_at,
                },
            )
        except OSError as exc:
            logger.warning(
                "Failed to persist sandbox run lease",
                extra={"sandbox_id": sandbox_id, "thread_id": thread_id, "reason": str(exc)},
            )

    def _delete_run_lease(self, sandbox_id: str) -> None:
        try:
            self._run_lease_path(sandbox_id).unlink(missing_ok=True)
        except OSError as exc:
            logger.warning(
                "Failed to remove sandbox run lease",
                extra={"sandbox_id": sandbox_id, "reason": str(exc)},
            )
    def _start_heartbeat(self) -> None:
        """Start the independent heartbeat that keeps in-flight runs alive."""
        self._heartbeat_thread = threading.Thread(
            target=self._heartbeat_loop,
            name="sandbox-heartbeat",
            daemon=True,
        )
        self._heartbeat_thread.start()
        logger.info(
            "Started sandbox heartbeat thread",
            extra={
                "interval_seconds": AIO_SANDBOX_HEARTBEAT_INTERVAL_SECONDS,
                "lease_ttl_seconds": AIO_RUN_LEASE_TTL_SECONDS,
                "lifecycle_lease_seconds": AIO_LIFECYCLE_LEASE_SECONDS,
            },
        )

    def _heartbeat_loop(self) -> None:
        while not self._heartbeat_stop.wait(AIO_SANDBOX_HEARTBEAT_INTERVAL_SECONDS):
            try:
                self._write_instance_heartbeat()
                self._heartbeat_run_leases()
                # Keep the durable lifecycle lease fresh while runs are in
                # flight, independently of tool calls.
                renewed = self._renew_owned_lifecycle_leases()
                self._cleanup_stale_run_leases()
                with self._lock:
                    run_leases = len(self._run_leases)
                if run_leases:
                    logger.info(
                        "Sandbox heartbeat renewed sandbox lifecycle lease",
                        extra={
                            "instance_id": self._provider_instance_id(),
                            "renewed_records": renewed,
                            "run_leases": run_leases,
                            "reason": "heartbeat",
                        },
                    )
                else:
                    logger.debug("Sandbox heartbeat renewed %s lifecycle record(s)", renewed)
            except Exception as exc:
                logger.error("Error in sandbox heartbeat loop: %s", exc)

    def _heartbeat_run_leases(self) -> None:
        now = time.time()
        with self._lock:
            leases = [
                (
                    sandbox_id,
                    lease,
                    next((tid for tid, sid in self._thread_sandboxes.items() if sid == sandbox_id), None),
                )
                for sandbox_id, lease in self._run_leases.items()
            ]
        for sandbox_id, lease, thread_id in leases:
            if now - lease.acquired_at > AIO_RUN_LEASE_MAX_SECONDS:
                with self._lock:
                    if self._run_leases.get(sandbox_id) is lease:
                        self._run_leases.pop(sandbox_id, None)
                self._delete_run_lease(sandbox_id)
                logger.warning(
                    "Sandbox run lease exceeded its maximum hold; stopping heartbeats",
                    extra={"sandbox_id": sandbox_id, "thread_id": thread_id, "reason": "run_lease_expired"},
                )
                continue
            lease.last_renewed_at = now
            with self._lock:
                # A release may have popped the lease while we were iterating.
                if self._run_leases.get(sandbox_id) is not lease:
                    continue
            self._write_run_lease(sandbox_id, thread_id, lease.count, lease.acquired_at, now)

    def _cleanup_stale_run_leases(self) -> None:
        """Remove run-lease files left behind by crashed processes."""
        now = time.time()
        with self._lock:
            local_ids = set(self._run_leases)
        try:
            entries = list(self._sandbox_state_dir("runs").glob("*.json"))
        except OSError:
            return
        for path in entries:
            if path.stem in local_ids:
                continue
            record = self._read_json_file(path)
            heartbeat_at = record.get("heartbeat_at") if record is not None else None
            if not isinstance(heartbeat_at, (int, float)) or (now - heartbeat_at) <= AIO_RUN_LEASE_STALE_CLEANUP_SECONDS:
                continue
            try:
                path.unlink(missing_ok=True)
                logger.warning(
                    "Removed stale sandbox run lease file",
                    extra={"sandbox_id": path.stem, "reason": "stale_run_lease_file"},
                )
            except OSError:
                continue

    def _destroy_backend_info_if_owned(self, sandbox_id: str, info: SandboxInfo) -> bool:
        """Destroy while holding the durable owner fence, or forget stale local state."""
        with self._lock:
            lifecycle_path = getattr(self, "_sandbox_lifecycle_paths", {}).get(sandbox_id)
        if lifecycle_path is None:
            self._backend.destroy(info)
            return True

        lock_file: TextIO | None = None
        try:
            lock_file = _open_and_lock_file(lifecycle_path.parent / f"{sandbox_id}.lock")
            state = _read_sandbox_lifecycle_state(lifecycle_path)
            if state is None or state.get("sandbox_id") != sandbox_id or state.get("owner_instance_id") != self._provider_instance_id() or state.get("state") not in {"active", "adopted", "cleanup_pending"}:
                logger.info(
                    "Skipping sandbox destroy after lifecycle ownership transfer",
                    extra={"sandbox_id": sandbox_id},
                )
                return False
            _write_sandbox_lifecycle_state(
                lifecycle_path,
                {
                    **state,
                    "state": "cleanup_pending",
                    "cleanup_not_before": time.time(),
                },
            )
            self._backend.destroy(info)
            lifecycle_path.unlink(missing_ok=True)
            return True
        finally:
            if lock_file is not None:
                _unlock_and_close_file(lock_file)
            with self._lock:
                paths = getattr(self, "_sandbox_lifecycle_paths", {})
                if paths.get(sandbox_id) == lifecycle_path:
                    paths.pop(sandbox_id, None)

    def _cleanup_idle_sandboxes(self, idle_timeout: float) -> None:
        current_time = time.time()
        active_to_destroy = []
        warm_to_destroy: list[tuple[str, SandboxInfo]] = []

        with self._lock:
            # Active sandboxes: tracked via _last_activity. In-flight runs hold a
            # bounded run lease and must never be reclaimed while it is fresh.
            for sandbox_id, last_activity in self._last_activity.items():
                if self._is_run_lease_active_locked(sandbox_id, current_time):
                    continue
                idle_duration = current_time - last_activity
                if idle_duration > idle_timeout:
                    active_to_destroy.append(sandbox_id)
                    logger.info(f"Sandbox {sandbox_id} idle for {idle_duration:.1f}s, marking for destroy")

            # Warm pool: tracked via release_timestamp stored in _warm_pool
            for sandbox_id, (info, release_ts) in list(self._warm_pool.items()):
                warm_duration = current_time - release_ts
                if warm_duration > idle_timeout:
                    warm_to_destroy.append((sandbox_id, info))
                    del self._warm_pool[sandbox_id]
                    logger.info(f"Warm-pool sandbox {sandbox_id} idle for {warm_duration:.1f}s, marking for destroy")

        # Destroy active sandboxes (re-verify still idle before acting)
        for sandbox_id in active_to_destroy:
            try:
                # Re-verify the sandbox is still idle under the lock before destroying.
                # Between the snapshot above and here, the sandbox may have been
                # re-acquired (last_activity updated) or already released/destroyed.
                with self._lock:
                    last_activity = self._last_activity.get(sandbox_id)
                    if last_activity is None:
                        # Already released or destroyed by another path — skip.
                        logger.info(f"Sandbox {sandbox_id} already gone before idle destroy, skipping")
                        continue
                    if self._is_run_lease_active_locked(sandbox_id, time.time()):
                        logger.info(f"Sandbox {sandbox_id} gained an in-flight run lease before idle destroy, skipping")
                        continue
                    if (time.time() - last_activity) < idle_timeout:
                        # Re-acquired (activity updated) since the snapshot — skip.
                        logger.info(f"Sandbox {sandbox_id} was re-acquired before idle destroy, skipping")
                        continue
                logger.info(f"Destroying idle sandbox {sandbox_id}")
                self.destroy(sandbox_id)
            except Exception as e:
                logger.error(f"Failed to destroy idle sandbox {sandbox_id}: {e}")

        # Destroy warm-pool sandboxes (already removed from _warm_pool under lock above)
        for sandbox_id, info in warm_to_destroy:
            try:
                if self._destroy_backend_info_if_owned(sandbox_id, info):
                    with self._lock:
                        self._probe_ok_at.pop(sandbox_id, None)
                        self._sandbox_owners.pop(sandbox_id, None)
                    logger.info(f"Destroyed idle warm-pool sandbox {sandbox_id}")
            except Exception as e:
                logger.error(f"Failed to destroy idle warm-pool sandbox {sandbox_id}: {e}")

    # ── Signal handling ──────────────────────────────────────────────────

    def _register_signal_handlers(self) -> None:
        """Register signal handlers for graceful shutdown.

        Handles SIGTERM, SIGINT, and SIGHUP (terminal close) to ensure
        sandbox containers are cleaned up even when the user closes the terminal.
        """
        self._original_sigterm = signal.getsignal(signal.SIGTERM)
        self._original_sigint = signal.getsignal(signal.SIGINT)
        self._original_sighup = signal.getsignal(signal.SIGHUP) if hasattr(signal, "SIGHUP") else None

        def signal_handler(signum, frame):
            self.shutdown()
            if signum == signal.SIGTERM:
                original = self._original_sigterm
            elif hasattr(signal, "SIGHUP") and signum == signal.SIGHUP:
                original = self._original_sighup
            else:
                original = self._original_sigint
            if callable(original):
                original(signum, frame)
            elif original == signal.SIG_DFL:
                signal.signal(signum, signal.SIG_DFL)
                signal.raise_signal(signum)

        try:
            signal.signal(signal.SIGTERM, signal_handler)
            signal.signal(signal.SIGINT, signal_handler)
            if hasattr(signal, "SIGHUP"):
                signal.signal(signal.SIGHUP, signal_handler)
        except ValueError:
            logger.debug("Could not register signal handlers (not main thread)")

    # ── Thread locking (in-process) ──────────────────────────────────────

    def _get_thread_lock(self, thread_id: str) -> threading.Lock:
        """Get or create an in-process lock for a specific thread_id."""
        with self._lock:
            thread_locks = getattr(self, "_thread_locks", None)
            if thread_locks is None:
                thread_locks = {}
                self._thread_locks = thread_locks
            if thread_id not in thread_locks:
                thread_locks[thread_id] = threading.Lock()
            return thread_locks[thread_id]

    def _mark_sandbox_use_accepted(self, sandbox_id: str) -> None:
        with self._lock:
            versions = getattr(self, "_sandbox_use_versions", None)
            if versions is None:
                versions = {}
                self._sandbox_use_versions = versions
            versions[sandbox_id] = versions.get(sandbox_id, 0) + 1

    def _managed_acquisition_snapshot(self, thread_id: str | None) -> tuple[bool, int]:
        with self._lock:
            existing_id = self._thread_sandboxes.get(thread_id) if thread_id is not None else None
            active_before = existing_id is not None and existing_id in self._sandboxes
            versions = getattr(self, "_sandbox_use_versions", {})
            return active_before, versions.get(existing_id, 0) if existing_id is not None else 0

    def _bind_thread_owner(self, thread_id: str, owner_user_id: str) -> None:
        """Bind one thread cache entry to an owner, failing closed on conflict."""
        with self._lock:
            owners = getattr(self, "_thread_owners", None)
            if owners is None:
                owners = {}
                self._thread_owners = owners
            cached_owner = owners.get(thread_id)
            if cached_owner is not None and cached_owner != owner_user_id:
                raise PermissionError(f"sandbox thread {thread_id!r} is already bound to a different owner")
            owners[thread_id] = owner_user_id

    def _sandbox_id_for_thread(
        self,
        thread_id: str | None,
        *,
        user_id: str | None = None,
    ) -> str:
        """Return deterministic IDs for thread sandboxes and random IDs otherwise."""
        if thread_id is None:
            return str(uuid.uuid4())[:8]
        owner_user_id = user_id if user_id is not None else get_effective_user_id()
        return self._deterministic_sandbox_id(f"{owner_user_id}\0{thread_id}")

    def _reuse_in_process_sandbox(self, thread_id: str | None, *, post_lock: bool = False) -> str | None:
        """Reuse an active in-process sandbox for a thread if one is still tracked.

        Reuse is guarded by a cached liveness probe: a container removed by
        another worker, the daemon, or an OOM kill is invalidated here so the
        caller falls through to discovery/creation instead of returning a dead
        handle.
        """
        if thread_id is None:
            return None

        with self._lock:
            existing_id = self._thread_sandboxes.get(thread_id)
            if existing_id is None:
                return None
            sandbox = self._sandboxes.get(existing_id)
            info = self._sandbox_infos.get(existing_id)
            now = time.time()
            probed_at = self._probe_ok_at.get(existing_id)

        if sandbox is None:
            # Do not drop the thread mapping here: a concurrent rebuild may be
            # in progress and other callers rely on it to find the replacement.
            return None

        needs_probe = probed_at is None or (now - probed_at) >= AIO_SANDBOX_PROBE_TTL_SECONDS
        if needs_probe and (info is None or not self._probe_sandbox_handle(existing_id, info)):
            logger.warning(
                "Cached sandbox failed its liveness probe; dropping the handle before reuse",
                extra={"sandbox_id": existing_id, "thread_id": thread_id, "reason": "cached_probe_failed"},
            )
            self._invalidate_sandbox_handle(existing_id, reason="cached_probe_failed")
            return None

        with self._lock:
            if self._thread_sandboxes.get(thread_id) != existing_id or existing_id not in self._sandboxes:
                return None
            self._last_activity[existing_id] = time.time()
            self._mark_probe_ok_locked(existing_id)
            suffix = " (post-lock check)" if post_lock else ""
            logger.info(f"Reusing in-process sandbox {existing_id} for thread {thread_id}{suffix}")
            return existing_id

    def _reclaim_warm_pool_sandbox(self, thread_id: str | None, sandbox_id: str, *, post_lock: bool = False) -> str | None:
        """Promote a warm-pool sandbox back to active tracking if available.

        The container is probed before reuse; a dead warm-pool entry is
        destroyed and treated as a cache miss so a fresh sandbox is created.
        """
        if thread_id is None:
            return None

        with self._lock:
            entry = self._warm_pool.pop(sandbox_id, None)
        if entry is None:
            return None
        info, _ = entry
        if not self._probe_sandbox_handle(sandbox_id, info):
            logger.warning(
                "Warm-pool sandbox failed its liveness probe; destroying before reuse",
                extra={"sandbox_id": sandbox_id, "thread_id": thread_id, "reason": "warm_pool_probe_failed"},
            )
            try:
                self._destroy_backend_info_if_owned(sandbox_id, info)
            except Exception as exc:
                logger.warning(
                    "Failed to destroy unusable warm-pool sandbox",
                    extra={"sandbox_id": sandbox_id, "reason": str(exc)},
                )
            return None

        sandbox = AioSandbox(id=sandbox_id, base_url=_normalize_sandbox_access_url(info.sandbox_url))
        with self._lock:
            if self._shutdown_called:
                return None
            self._sandboxes[sandbox_id] = sandbox
            self._sandbox_infos[sandbox_id] = info
            self._last_activity[sandbox_id] = time.time()
            self._thread_sandboxes[thread_id] = sandbox_id
            self._mark_probe_ok_locked(sandbox_id)

        suffix = " (post-lock check)" if post_lock else f" at {info.sandbox_url}"
        logger.info(f"Reclaimed warm-pool sandbox {sandbox_id} for thread {thread_id}{suffix}")
        return sandbox_id

    def _recheck_cached_sandbox(self, thread_id: str, sandbox_id: str) -> str | None:
        """Re-check in-memory caches after acquiring the cross-process file lock."""
        return self._reuse_in_process_sandbox(thread_id, post_lock=True) or self._reclaim_warm_pool_sandbox(thread_id, sandbox_id, post_lock=True)

    def _register_discovered_sandbox(
        self,
        thread_id: str,
        info: SandboxInfo,
        *,
        owner_user_id: str | None = None,
    ) -> str:
        """Track a sandbox discovered through the backend."""
        sandbox = AioSandbox(id=info.sandbox_id, base_url=_normalize_sandbox_access_url(info.sandbox_url))
        resolved_owner = owner_user_id if owner_user_id is not None else get_effective_user_id()
        with self._lock:
            self._sandboxes[info.sandbox_id] = sandbox
            self._sandbox_infos[info.sandbox_id] = info
            self._last_activity[info.sandbox_id] = time.time()
            self._thread_sandboxes[thread_id] = info.sandbox_id
            self._sandbox_owners[info.sandbox_id] = resolved_owner
            self._mark_probe_ok_locked(info.sandbox_id)

        logger.info(f"Discovered existing sandbox {info.sandbox_id} for thread {thread_id} at {info.sandbox_url}")
        return info.sandbox_id

    def _register_created_sandbox(
        self,
        thread_id: str | None,
        sandbox_id: str,
        info: SandboxInfo,
        *,
        owner_user_id: str | None = None,
    ) -> str:
        """Track a newly-created sandbox in the active maps."""
        sandbox = AioSandbox(id=sandbox_id, base_url=_normalize_sandbox_access_url(info.sandbox_url))
        resolved_owner = owner_user_id if owner_user_id is not None else get_effective_user_id()
        with self._lock:
            if getattr(self, "_shutdown_called", False):
                raise RuntimeError("AIO sandbox provider has shut down")
            self._sandboxes[sandbox_id] = sandbox
            self._sandbox_infos[sandbox_id] = info
            self._last_activity[sandbox_id] = time.time()
            self._sandbox_owners[sandbox_id] = resolved_owner
            self._mark_probe_ok_locked(sandbox_id)
            if thread_id:
                self._thread_sandboxes[thread_id] = sandbox_id

        logger.info(f"Created sandbox {sandbox_id} for thread {thread_id} at {info.sandbox_url}")
        return sandbox_id

    def _replica_count(self) -> tuple[int, int]:
        """Return configured replicas and currently tracked sandbox count."""
        replicas = self._config.get("replicas", DEFAULT_REPLICAS)
        with self._lock:
            total = len(self._sandboxes) + len(self._warm_pool)
        return replicas, total

    def _log_replicas_soft_cap(self, replicas: int, sandbox_id: str, evicted: str | None) -> None:
        """Log the result of enforcing the warm-pool replica budget."""
        if evicted:
            logger.info(f"Evicted warm-pool sandbox {evicted} to stay within replicas={replicas}")
            return

        # All slots are occupied by active sandboxes — proceed anyway and log.
        # The replicas limit is a soft cap; we never forcibly stop a container
        # that is actively serving a thread.
        logger.warning(f"All {replicas} replica slots are in active use; creating sandbox {sandbox_id} beyond the soft limit")

    # ── Core: acquire / get / release / shutdown ─────────────────────────

    def _accept_and_pin(self, sandbox_id: str) -> None:
        """Accept an acquisition and register its in-flight run lease."""
        self._mark_sandbox_use_accepted(sandbox_id)
        self._pin_sandbox_run(sandbox_id)

    def acquire(self, thread_id: str | None = None, *, user_id: str | None = None) -> str:
        """Acquire a sandbox environment and return its ID.

        For the same thread_id, this method will return the same sandbox_id
        across multiple turns, multiple processes, and (with shared storage)
        multiple pods.

        Thread-safe with both in-process and cross-process locking.

        Args:
            thread_id: Optional thread ID for thread-specific configurations.

        Returns:
            The ID of the acquired sandbox environment.
        """
        owner_user_id = user_id if user_id is not None else get_effective_user_id()
        if not isinstance(owner_user_id, str) or not owner_user_id.strip():
            raise ValueError("sandbox user_id must be a non-empty string")
        if thread_id:
            thread_lock = self._get_thread_lock(thread_id)
            with thread_lock:
                self._bind_thread_owner(thread_id, owner_user_id)
                if user_id is None:
                    sandbox_id = self._acquire_internal(thread_id)
                else:
                    sandbox_id = self._acquire_internal(thread_id, user_id=owner_user_id)
                self._accept_and_pin(sandbox_id)
                return sandbox_id
        else:
            if user_id is None:
                sandbox_id = self._acquire_internal(thread_id)
            else:
                sandbox_id = self._acquire_internal(thread_id, user_id=owner_user_id)
        self._accept_and_pin(sandbox_id)
        return sandbox_id

    async def acquire_async(self, thread_id: str | None = None, *, user_id: str | None = None) -> str:
        """Acquire a sandbox environment without blocking the event loop.

        Mirrors ``acquire()`` while keeping blocking backend operations off the
        event loop and using async-native readiness polling for newly created
        sandboxes.
        """
        owner_user_id = user_id if user_id is not None else get_effective_user_id()
        if not isinstance(owner_user_id, str) or not owner_user_id.strip():
            raise ValueError("sandbox user_id must be a non-empty string")
        if thread_id:
            thread_lock = self._get_thread_lock(thread_id)
            await _acquire_thread_lock_async(thread_lock)
            try:
                self._bind_thread_owner(thread_id, owner_user_id)
                if user_id is None:
                    sandbox_id = await self._acquire_internal_async(thread_id)
                else:
                    sandbox_id = await self._acquire_internal_async(thread_id, user_id=owner_user_id)
                self._accept_and_pin(sandbox_id)
                return sandbox_id
            finally:
                thread_lock.release()
        elif user_id is None:
            sandbox_id = await self._acquire_internal_async(thread_id)
        else:
            sandbox_id = await self._acquire_internal_async(thread_id, user_id=owner_user_id)
        self._accept_and_pin(sandbox_id)
        return sandbox_id

    async def acquire_with_lease_async(
        self,
        thread_id: str | None = None,
        *,
        user_id: str | None = None,
    ) -> SandboxAcquisition:
        """Acquire without accepting ownership until the caller commits it."""
        owner_user_id = user_id if user_id is not None else get_effective_user_id()
        if not isinstance(owner_user_id, str) or not owner_user_id.strip():
            raise ValueError("sandbox user_id must be a non-empty string")
        if thread_id:
            thread_lock = self._get_thread_lock(thread_id)
            await _acquire_thread_lock_async(thread_lock)
            try:
                self._bind_thread_owner(thread_id, owner_user_id)
                active_before, _ = self._managed_acquisition_snapshot(thread_id)
                sandbox_id = await self._acquire_internal_async(
                    thread_id,
                    **({} if user_id is None else {"user_id": owner_user_id}),
                )
                with self._lock:
                    observed_version = getattr(self, "_sandbox_use_versions", {}).get(sandbox_id, 0)
            finally:
                thread_lock.release()
        else:
            active_before = False
            sandbox_id = await self._acquire_internal_async(
                thread_id,
                **({} if user_id is None else {"user_id": owner_user_id}),
            )
            with self._lock:
                observed_version = getattr(self, "_sandbox_use_versions", {}).get(sandbox_id, 0)
        self._pin_sandbox_run(sandbox_id)
        return SandboxAcquisition(
            sandbox_id=sandbox_id,
            acquisition_token=uuid.uuid4().hex,
            thread_id=thread_id,
            release_on_abandon=not active_before,
            observed_use_version=observed_version,
        )

    def accept_acquisition(self, acquisition: SandboxAcquisition) -> None:
        """Commit a managed acquisition so an older waiter cannot release it."""
        thread_lock = self._get_thread_lock(acquisition.thread_id) if acquisition.thread_id else None
        if thread_lock is not None:
            thread_lock.acquire()
        try:
            self._mark_sandbox_use_accepted(acquisition.sandbox_id)
        finally:
            if thread_lock is not None:
                thread_lock.release()

    def abandon_acquisition(self, acquisition: SandboxAcquisition) -> None:
        """Release only capacity exclusively introduced by this operation."""
        self._unpin_sandbox_run(acquisition.sandbox_id)
        if not acquisition.release_on_abandon:
            return
        thread_lock = self._get_thread_lock(acquisition.thread_id) if acquisition.thread_id else None
        if thread_lock is not None:
            thread_lock.acquire()
        try:
            with self._lock:
                versions = getattr(self, "_sandbox_use_versions", {})
                unchanged = versions.get(acquisition.sandbox_id, 0) == acquisition.observed_use_version
                mapped = acquisition.thread_id is None or self._thread_sandboxes.get(acquisition.thread_id) == acquisition.sandbox_id
            if unchanged and mapped:
                self.release(acquisition.sandbox_id)
        finally:
            if thread_lock is not None:
                thread_lock.release()

    def _acquire_internal(self, thread_id: str | None, *, user_id: str | None = None) -> str:
        """Internal sandbox acquisition with two-layer consistency.

        Layer 1: In-process cache (fastest, covers same-process repeated access)
        Layer 2: Backend discovery (covers containers started by other processes;
                 sandbox_id is deterministic from thread_id so no shared state file
                 is needed — any process can derive the same container name)
        """
        cached_id = self._reuse_in_process_sandbox(thread_id)
        if cached_id is not None:
            return cached_id

        # Deterministic ID for thread-specific, random for anonymous
        sandbox_id = self._sandbox_id_for_thread(thread_id, user_id=user_id)

        # ── Layer 1.5: Warm pool (container still running, no cold-start) ──
        reclaimed_id = self._reclaim_warm_pool_sandbox(thread_id, sandbox_id)
        if reclaimed_id is not None:
            return reclaimed_id

        # ── Layer 2: Backend discovery + create (protected by cross-process lock) ──
        # Use a file lock so that two processes racing to create the same sandbox
        # for the same thread_id serialize here: the second process will discover
        # the container started by the first instead of hitting a name-conflict.
        if thread_id:
            try:
                return self._discover_or_create_with_lock(
                    thread_id,
                    sandbox_id,
                    user_id=user_id,
                )
            except SandboxQuotaExceededError:
                raise
            except RuntimeError as exc:
                if "owned by another live provider" not in str(exc):
                    raise
                adopted_id = self._adopt_sandbox_for_recovery(
                    thread_id,
                    sandbox_id,
                    owner_user_id=user_id,
                )
                if adopted_id is None:
                    raise
                return adopted_id

        return self._create_sandbox(thread_id, sandbox_id, user_id=user_id)

    async def _acquire_internal_async(
        self,
        thread_id: str | None,
        *,
        user_id: str | None = None,
    ) -> str:
        """Async counterpart to ``_acquire_internal``."""
        cached_id = self._reuse_in_process_sandbox(thread_id)
        if cached_id is not None:
            return cached_id

        # Deterministic ID for thread-specific, random for anonymous
        sandbox_id = self._sandbox_id_for_thread(thread_id, user_id=user_id)

        # ── Layer 1.5: Warm pool (container still running, no cold-start) ──
        reclaimed_id = self._reclaim_warm_pool_sandbox(thread_id, sandbox_id)
        if reclaimed_id is not None:
            return reclaimed_id

        # ── Layer 2: Backend discovery + create (protected by cross-process lock) ──
        if thread_id:
            try:
                return await self._discover_or_create_with_lock_async(
                    thread_id,
                    sandbox_id,
                    user_id=user_id,
                )
            except SandboxQuotaExceededError:
                raise
            except RuntimeError as exc:
                if "owned by another live provider" not in str(exc):
                    raise
                adopted_id = await asyncio.to_thread(
                    self._adopt_sandbox_for_recovery,
                    thread_id,
                    sandbox_id,
                    owner_user_id=user_id,
                )
                if adopted_id is None:
                    raise
                return adopted_id

        return await self._create_sandbox_async(thread_id, sandbox_id, user_id=user_id)

    def _discover_or_create_with_lock(
        self,
        thread_id: str,
        sandbox_id: str,
        *,
        user_id: str | None = None,
    ) -> str:
        """Discover an existing sandbox or create a new one under a cross-process file lock.

        The file lock serializes concurrent sandbox creation for the same thread_id
        across multiple processes, preventing container-name conflicts.
        """
        paths = get_paths()
        owner_user_id = user_id if user_id is not None else get_effective_user_id()
        paths.ensure_thread_dirs(thread_id, user_id=owner_user_id)
        lock_path = paths.thread_dir(thread_id, user_id=owner_user_id) / f"{sandbox_id}.lock"

        with open(lock_path, "a", encoding="utf-8") as lock_file:
            locked = False
            try:
                _lock_file_exclusive(lock_file)
                locked = True
                # Re-check in-process caches under the file lock in case another
                # thread in this process won the race while we were waiting.
                cached_id = self._recheck_cached_sandbox(thread_id, sandbox_id)
                if cached_id is not None:
                    return cached_id

                # Backend discovery: another process may have created the container.
                discovered = self._backend.discover(sandbox_id)
                if discovered is not None:
                    self._mark_durable_sandbox_adopted(
                        thread_id,
                        sandbox_id,
                        owner_user_id=owner_user_id,
                    )
                    return self._register_discovered_sandbox(thread_id, discovered, owner_user_id=owner_user_id)

                return self._create_sandbox(
                    thread_id,
                    sandbox_id,
                    user_id=owner_user_id,
                )
            finally:
                if locked:
                    _unlock_file(lock_file)

    async def _discover_or_create_with_lock_async(
        self,
        thread_id: str,
        sandbox_id: str,
        *,
        user_id: str | None = None,
    ) -> str:
        """Async counterpart to ``_discover_or_create_with_lock``."""
        paths = get_paths()
        owner_user_id = user_id if user_id is not None else get_effective_user_id()
        await asyncio.to_thread(paths.ensure_thread_dirs, thread_id, user_id=owner_user_id)
        lock_path = paths.thread_dir(thread_id, user_id=owner_user_id) / f"{sandbox_id}.lock"

        lock_file = await _acquire_file_lock_async(lock_path)
        try:
            # Re-check in-process caches under the file lock in case another
            # thread in this process won the race while we were waiting.
            cached_id = self._recheck_cached_sandbox(thread_id, sandbox_id)
            if cached_id is not None:
                return cached_id

            # Backend discovery is sync because local discovery may inspect
            # Docker and perform a health check; keep it off the event loop.
            discovered = await asyncio.to_thread(self._backend.discover, sandbox_id)
            if discovered is not None:
                self._mark_durable_sandbox_adopted(
                    thread_id,
                    sandbox_id,
                    owner_user_id=owner_user_id,
                )
                return self._register_discovered_sandbox(thread_id, discovered, owner_user_id=owner_user_id)

            return await self._create_sandbox_async(
                thread_id,
                sandbox_id,
                user_id=owner_user_id,
            )
        finally:
            await asyncio.to_thread(_unlock_and_close_file, lock_file)

    def _evict_oldest_warm(self) -> str | None:
        """Destroy the oldest container in the warm pool to free capacity.

        Returns:
            The evicted sandbox_id, or None if warm pool is empty.
        """
        with self._lock:
            if not self._warm_pool:
                return None
            oldest_id = min(self._warm_pool, key=lambda sid: self._warm_pool[sid][1])
            info, _ = self._warm_pool.pop(oldest_id)

        try:
            if not self._destroy_backend_info_if_owned(oldest_id, info):
                return None
            with self._lock:
                self._probe_ok_at.pop(oldest_id, None)
                self._sandbox_owners.pop(oldest_id, None)
            logger.info(f"Destroyed warm-pool sandbox {oldest_id}")
        except Exception as e:
            logger.error(f"Failed to destroy warm-pool sandbox {oldest_id}: {e}")
            return None
        return oldest_id

    def _create_sandbox(
        self,
        thread_id: str | None,
        sandbox_id: str,
        *,
        user_id: str | None = None,
    ) -> str:
        """Create a new sandbox via the backend.

        Args:
            thread_id: Optional thread ID.
            sandbox_id: The sandbox ID to use.

        Returns:
            The sandbox_id.

        Raises:
            RuntimeError: If sandbox creation or readiness check fails.
        """
        extra_mounts = self._get_extra_mounts(thread_id, user_id=user_id)

        # Enforce replicas: only warm-pool containers count toward eviction budget.
        # Active sandboxes are in use by live threads and must not be forcibly stopped.
        replicas, total = self._replica_count()
        if total >= replicas:
            evicted = self._evict_oldest_warm()
            self._log_replicas_soft_cap(replicas, sandbox_id, evicted)

        # Per-user quota + global protection line. Reconciliation runs before
        # any rejection; running sandboxes are never interrupted.
        self._enforce_container_capacity(
            sandbox_id,
            owner_user_id=user_id if user_id is not None else get_effective_user_id(),
        )

        with self._lock:
            if getattr(self, "_shutdown_called", False):
                raise RuntimeError("AIO sandbox provider has shut down")
        operation = self._begin_backend_create_operation(
            thread_id,
            sandbox_id,
            owner_user_id=user_id,
        )
        try:
            info = self._backend.create(thread_id, sandbox_id, extra_mounts=extra_mounts or None)
        except BaseException:
            self._finish_backend_create_operation(operation)
            raise

        # Wait for sandbox to be ready
        if not wait_for_sandbox_ready(info.sandbox_url, timeout=60):
            try:
                self._backend.destroy(info)
            finally:
                self._finish_backend_create_operation(operation)
            raise RuntimeError(f"Sandbox {sandbox_id} failed to become ready within timeout at {info.sandbox_url}")

        try:
            registered_id = self._register_created_sandbox(
                thread_id,
                sandbox_id,
                info,
                owner_user_id=user_id if user_id is not None else get_effective_user_id(),
            )
        except BaseException:
            try:
                self._backend.destroy(info)
            finally:
                self._finish_backend_create_operation(operation)
            raise
        self._mark_durable_sandbox_active(operation)
        self._finish_backend_create_operation(operation, remove_lifecycle_state=False)
        self._cleanup_browser_metrics_best_effort(self._sandboxes.get(registered_id))
        return registered_id

    async def _create_sandbox_async(
        self,
        thread_id: str | None,
        sandbox_id: str,
        *,
        user_id: str | None = None,
    ) -> str:
        """Async counterpart to ``_create_sandbox``."""
        extra_mounts = await asyncio.to_thread(
            self._get_extra_mounts,
            thread_id,
            user_id=user_id,
        )

        # Enforce replicas: only warm-pool containers count toward eviction budget.
        # Active sandboxes are in use by live threads and must not be forcibly stopped.
        replicas, total = self._replica_count()
        if total >= replicas:
            evicted = await asyncio.to_thread(self._evict_oldest_warm)
            self._log_replicas_soft_cap(replicas, sandbox_id, evicted)

        await asyncio.to_thread(
            self._enforce_container_capacity,
            sandbox_id,
            owner_user_id=user_id if user_id is not None else get_effective_user_id(),
        )

        operation = self._begin_backend_create_operation(
            thread_id,
            sandbox_id,
            owner_user_id=user_id,
        )

        def create_backend() -> SandboxInfo:
            info = self._backend.create(
                thread_id,
                sandbox_id,
                extra_mounts=extra_mounts or None,
            )
            if self._publish_backend_create_result(operation, info):
                self._run_worker_create_compensation(operation, info)
            return info

        create_task = asyncio.create_task(asyncio.to_thread(create_backend))
        try:
            info = await asyncio.shield(create_task)
        except asyncio.CancelledError:
            self._track_late_create_cleanup(create_task, operation)
            raise
        except BaseException:
            self._finish_backend_create_operation(operation)
            raise

        # Wait for sandbox to be ready without blocking the event loop.
        try:
            ready = await wait_for_sandbox_ready_async(info.sandbox_url, timeout=60)
        except asyncio.CancelledError:
            self._track_late_create_cleanup(
                asyncio.create_task(asyncio.sleep(0, result=info)),
                operation,
            )
            raise
        except BaseException:
            try:
                await asyncio.to_thread(self._backend.destroy, info)
            finally:
                self._finish_backend_create_operation(operation)
            raise
        if not ready:
            try:
                await asyncio.to_thread(self._backend.destroy, info)
            finally:
                self._finish_backend_create_operation(operation)
            raise RuntimeError(f"Sandbox {sandbox_id} failed to become ready within timeout at {info.sandbox_url}")

        try:
            registered_id = self._register_created_sandbox(
                thread_id,
                sandbox_id,
                info,
                owner_user_id=user_id if user_id is not None else get_effective_user_id(),
            )
        except BaseException:
            try:
                await asyncio.to_thread(self._backend.destroy, info)
            finally:
                self._finish_backend_create_operation(operation)
            raise
        self._mark_durable_sandbox_active(operation)
        self._finish_backend_create_operation(operation, remove_lifecycle_state=False)
        await asyncio.to_thread(self._cleanup_browser_metrics_best_effort, self._sandboxes.get(registered_id))
        return registered_id

    def _begin_backend_create_operation(
        self,
        thread_id: str | None,
        sandbox_id: str,
        *,
        owner_user_id: str | None,
    ) -> _BackendCreateOperation:
        with self._lock:
            if getattr(self, "_shutdown_called", False):
                raise RuntimeError("AIO sandbox provider has shut down")
            versions = getattr(self, "_sandbox_use_versions", {})
            lifecycle_state_path: Path | None = None
            durable_generation = 0
            token = uuid.uuid4().hex
            if thread_id is not None:
                resolved_owner = owner_user_id if owner_user_id is not None else get_effective_user_id()
                lifecycle_state_path = get_paths().thread_dir(thread_id, user_id=resolved_owner) / f".{sandbox_id}.lifecycle.json"
                previous_state = _read_sandbox_lifecycle_state(lifecycle_state_path)
                previous_generation = previous_state.get("generation", 0) if previous_state is not None else 0
                durable_generation = int(previous_generation) + 1 if isinstance(previous_generation, int) else 1
                _write_sandbox_lifecycle_state(
                    lifecycle_state_path,
                    {
                        "sandbox_id": sandbox_id,
                        "thread_id": thread_id,
                        "owner_user_id": resolved_owner,
                        "owner_instance_id": self._provider_instance_id(),
                        "operation_token": token,
                        "generation": durable_generation,
                        "state": "creating",
                        "created_at": time.time(),
                        "lease_expires_at": time.time() + AIO_LIFECYCLE_LEASE_SECONDS,
                    },
                )
            operation = _BackendCreateOperation(
                token=token,
                thread_id=thread_id,
                sandbox_id=sandbox_id,
                owner_user_id=(resolved_owner if thread_id is not None else owner_user_id),
                observed_use_version=versions.get(sandbox_id, 0),
                durable_generation=durable_generation,
                lifecycle_state_path=lifecycle_state_path,
                fallback=_BackendCreateFallback(lock=threading.Lock()),
            )
            operations = getattr(self, "_backend_create_operations", None)
            if operations is None:
                operations = {}
                self._backend_create_operations = operations
            operations[operation.token] = operation
            return operation

    def _finish_backend_create_operation(
        self,
        operation: _BackendCreateOperation,
        *,
        remove_lifecycle_state: bool = True,
    ) -> None:
        with self._lock:
            operations = getattr(self, "_backend_create_operations", {})
            if operations.get(operation.token) is operation:
                operations.pop(operation.token, None)
        if remove_lifecycle_state:
            self._remove_owned_sandbox_lifecycle_state(operation)

    def _mark_durable_sandbox_active(self, operation: _BackendCreateOperation) -> None:
        """Transfer a successful create from operation ownership to instance ownership."""
        path = operation.lifecycle_state_path
        if path is None or not self._operation_owns_durable_state(operation):
            return
        previous = _read_sandbox_lifecycle_state(path)
        now = time.time()
        _write_sandbox_lifecycle_state(
            path,
            {
                "sandbox_id": operation.sandbox_id,
                "thread_id": operation.thread_id,
                "owner_user_id": operation.owner_user_id,
                "owner_instance_id": self._provider_instance_id(),
                "operation_token": operation.token,
                "generation": operation.durable_generation,
                "state": "active",
                "created_at": (previous.get("created_at") if previous is not None and isinstance(previous.get("created_at"), (int, float)) else now),
                "lease_expires_at": now + AIO_LIFECYCLE_LEASE_SECONDS,
            },
        )
        with self._lock:
            lifecycle_paths = getattr(self, "_sandbox_lifecycle_paths", None)
            if lifecycle_paths is None:
                lifecycle_paths = {}
                self._sandbox_lifecycle_paths = lifecycle_paths
            lifecycle_paths[operation.sandbox_id] = path

    def _mark_durable_sandbox_adopted(
        self,
        thread_id: str,
        sandbox_id: str,
        *,
        owner_user_id: str,
    ) -> None:
        """Publish adoption only when no other provider has a live owner lease."""
        path = get_paths().thread_dir(thread_id, user_id=owner_user_id) / f".{sandbox_id}.lifecycle.json"
        previous = _read_sandbox_lifecycle_state(path)
        now = time.time()
        if previous is not None:
            previous_owner = previous.get("owner_instance_id")
            previous_state = previous.get("state")
            previous_expiry = previous.get("lease_expires_at")
            live_state = previous_state in {"creating", "active", "adopted"}
            live_lease = not isinstance(previous_expiry, (int, float)) or previous_expiry > now
            if previous_owner != self._provider_instance_id() and live_state and live_lease:
                raise RuntimeError("sandbox is owned by another live provider")
        previous_generation = previous.get("generation", 0) if previous is not None else 0
        generation = int(previous_generation) + 1 if isinstance(previous_generation, int) else 1
        _write_sandbox_lifecycle_state(
            path,
            {
                "sandbox_id": sandbox_id,
                "thread_id": thread_id,
                "owner_user_id": owner_user_id,
                "owner_instance_id": self._provider_instance_id(),
                "operation_token": uuid.uuid4().hex,
                "generation": generation,
                "state": "active",
                "created_at": now,
                "lease_expires_at": now + AIO_LIFECYCLE_LEASE_SECONDS,
            },
        )
        with self._lock:
            lifecycle_paths = getattr(self, "_sandbox_lifecycle_paths", None)
            if lifecycle_paths is None:
                lifecycle_paths = {}
                self._sandbox_lifecycle_paths = lifecycle_paths
            lifecycle_paths[sandbox_id] = path

    @staticmethod
    def _operation_owns_durable_state(operation: _BackendCreateOperation) -> bool:
        path = operation.lifecycle_state_path
        if path is None:
            return True
        state = _read_sandbox_lifecycle_state(path)
        return state is not None and state.get("operation_token") == operation.token and state.get("generation") == operation.durable_generation

    def _mark_sandbox_cleanup_pending(self, operation: _BackendCreateOperation) -> None:
        """Persist cancellation intent before background ownership is handed off."""
        path = operation.lifecycle_state_path
        if path is None or not self._operation_owns_durable_state(operation):
            return
        previous = _read_sandbox_lifecycle_state(path)
        created_at = previous.get("created_at") if previous is not None else None
        now = time.time()
        _write_sandbox_lifecycle_state(
            path,
            {
                "sandbox_id": operation.sandbox_id,
                "thread_id": operation.thread_id,
                "owner_user_id": operation.owner_user_id,
                "owner_instance_id": self._provider_instance_id(),
                "operation_token": operation.token,
                "generation": operation.durable_generation,
                "state": "cleanup_pending",
                "created_at": created_at if isinstance(created_at, (int, float)) else now,
                "cleanup_not_before": now + AIO_CLEANUP_PENDING_MATERIALIZATION_GRACE_SECONDS,
            },
        )

    @classmethod
    def _remove_owned_sandbox_lifecycle_state(cls, operation: _BackendCreateOperation) -> None:
        path = operation.lifecycle_state_path
        if path is not None and cls._operation_owns_durable_state(operation):
            path.unlink(missing_ok=True)

    def _track_late_create_cleanup(
        self,
        create_task: asyncio.Task[SandboxInfo],
        operation: _BackendCreateOperation,
    ) -> None:
        """Keep cancellation compensation alive until backend capacity is known."""
        self._mark_sandbox_cleanup_pending(operation)
        cleanup_task = asyncio.create_task(self._destroy_late_created_sandbox(create_task, operation))
        tasks = getattr(self, "_late_create_cleanup_tasks", None)
        if tasks is None:
            tasks = set()
            self._late_create_cleanup_tasks = tasks
        tasks.add(cleanup_task)
        cleanup_task.add_done_callback(tasks.discard)

    @staticmethod
    def _publish_backend_create_result(
        operation: _BackendCreateOperation,
        info: SandboxInfo,
    ) -> bool:
        """Return whether the backend worker owns cancelled cleanup fallback."""
        fallback = operation.fallback
        with fallback.lock:
            fallback.info = info
            if not fallback.requested or fallback.claimed:
                return False
            fallback.claimed = True
            return True

    @staticmethod
    def _request_worker_create_compensation(
        operation: _BackendCreateOperation,
    ) -> SandboxInfo | None:
        """Atomically hand a cancelled cleanup to the worker or a daemon."""
        fallback = operation.fallback
        with fallback.lock:
            fallback.requested = True
            if fallback.info is None or fallback.claimed:
                return None
            fallback.claimed = True
            return fallback.info

    def _run_worker_create_compensation(
        self,
        operation: _BackendCreateOperation,
        info: SandboxInfo,
    ) -> None:
        succeeded = False
        try:
            self._compensate_late_created_sandbox_sync(operation, info)
            succeeded = True
        except Exception:
            logger.exception("Backend worker failed to compensate late-created sandbox capacity")
        finally:
            if succeeded:
                self._finish_backend_create_operation(operation)

    async def _destroy_late_created_sandbox(
        self,
        create_task: asyncio.Task[SandboxInfo],
        operation: _BackendCreateOperation,
    ) -> None:
        try:
            done, _pending = await asyncio.wait(
                {create_task},
                timeout=AIO_LATE_CREATE_COMPENSATION_TIMEOUT_SECONDS,
            )
            if not done:
                logger.error("Sandbox backend create exceeded the compensation deadline; ownership remains tracked until the backend call finishes")
            info = await asyncio.shield(create_task)
        except asyncio.CancelledError:
            fallback_info = self._request_worker_create_compensation(operation)
            if fallback_info is not None:
                threading.Thread(
                    target=self._run_worker_create_compensation,
                    args=(operation, fallback_info),
                    name="sandbox-create-compensation",
                    daemon=True,
                ).start()
            raise
        except Exception:
            self._finish_backend_create_operation(operation)
            return
        if not isinstance(info, SandboxInfo):
            self._finish_backend_create_operation(operation)
            return
        try:
            await self._compensate_late_created_sandbox(operation, info)
        except asyncio.CancelledError:
            # Compensation defers cancellation until its sole fenced worker
            # exits; a second fallback here would duplicate backend.destroy.
            self._finish_backend_create_operation(operation)
            raise
        except Exception:
            logger.exception("Failed to destroy sandbox capacity created after acquisition cancellation")
            return
        self._finish_backend_create_operation(operation)

    async def _compensate_late_created_sandbox(
        self,
        operation: _BackendCreateOperation,
        info: SandboxInfo,
    ) -> None:
        """Await the sole fenced compensation worker, even when cancelled."""
        worker = asyncio.create_task(
            asyncio.to_thread(
                self._compensate_late_created_sandbox_sync,
                operation,
                info,
            )
        )
        try:
            await asyncio.shield(worker)
        except asyncio.CancelledError:
            # ``to_thread`` cannot interrupt the backend call. Continue
            # awaiting this same worker so it retains the thread/file locks
            # until destroy really returns, then deliver cancellation.
            await asyncio.shield(worker)
            raise

    def _compensate_late_created_sandbox_sync(
        self,
        operation: _BackendCreateOperation,
        info: SandboxInfo,
    ) -> None:
        """Synchronous fallback when an event loop can no longer own cleanup."""
        thread_lock = self._get_thread_lock(operation.thread_id) if operation.thread_id else None
        if thread_lock is not None:
            thread_lock.acquire()
        lock_file: TextIO | None = None
        try:
            if operation.thread_id is not None:
                paths = get_paths()
                owner_user_id = operation.owner_user_id if operation.owner_user_id is not None else get_effective_user_id()
                paths.ensure_thread_dirs(operation.thread_id, user_id=owner_user_id)
                lock_path = paths.thread_dir(operation.thread_id, user_id=owner_user_id) / f"{operation.sandbox_id}.lock"
                lock_file = _open_and_lock_file(lock_path)
            with self._lock:
                operations = getattr(self, "_backend_create_operations", {})
                if operations.get(operation.token) is not operation:
                    return
                mapped_id = self._thread_sandboxes.get(operation.thread_id) if operation.thread_id else None
                versions = getattr(self, "_sandbox_use_versions", {})
                adopted = mapped_id == info.sandbox_id and (info.sandbox_id in self._sandboxes or info.sandbox_id in self._sandbox_infos or info.sandbox_id in self._warm_pool)
                accepted_after_start = versions.get(info.sandbox_id, 0) != operation.observed_use_version
            if adopted or accepted_after_start or not self._operation_owns_durable_state(operation):
                logger.info(
                    "Preserving worker-completed sandbox adopted by a successor",
                    extra={"sandbox_id": info.sandbox_id, "operation_token": operation.token},
                )
                return
            self._backend.destroy(info)
            self._remove_owned_sandbox_lifecycle_state(operation)
        finally:
            if lock_file is not None:
                _unlock_and_close_file(lock_file)
            if thread_lock is not None:
                thread_lock.release()

    def get(self, sandbox_id: str) -> Sandbox | None:
        """Get a sandbox by ID. Updates last activity timestamp.

        Reuse is guarded by a cached liveness probe (``State.Running`` plus a
        ``/v1/sandbox`` request). A dead handle is destroyed, rebuilt once, and
        replaced; rebuild failures return ``None`` so callers surface a
        structured "sandbox unavailable" error instead of continuing blindly.

        Args:
            sandbox_id: The ID of the sandbox.

        Returns:
            The sandbox instance if found, None otherwise.
        """
        now = time.time()
        with self._lock:
            sandbox = self._sandboxes.get(sandbox_id)
            info = self._sandbox_infos.get(sandbox_id)
            thread_id = next((tid for tid, sid in self._thread_sandboxes.items() if sid == sandbox_id), None)
            if sandbox is not None:
                self._last_activity[sandbox_id] = now
                self._renew_run_lease_locked(sandbox_id, now)
        if sandbox is None:
            # A concurrent rebuild temporarily removes the handle; wait on the
            # rebuild lock and return the replacement instead of reporting a
            # missing sandbox to the tool.
            if thread_id is not None:
                return self._rebuild_sandbox_handle(sandbox_id, reason="missing_cached_handle")
            return None

        if self._probe_result_is_fresh(sandbox_id, now):
            return sandbox
        if info is not None and self._probe_sandbox_handle(sandbox_id, info):
            with self._lock:
                self._mark_probe_ok_locked(sandbox_id, now)
            return sandbox

        logger.warning(
            "Sandbox handle failed its liveness probe on get; rebuilding",
            extra={
                "sandbox_id": sandbox_id,
                "thread_id": self._thread_id_for_sandbox(sandbox_id),
                "reason": "get_probe_failed",
            },
        )
        return self._rebuild_sandbox_handle(sandbox_id, reason="get_probe_failed")

    def release(self, sandbox_id: str) -> None:
        """Release a sandbox from active use into the warm pool.

        The container is kept running so it can be reclaimed quickly by the same
        thread on its next turn without a cold-start.  The container will only be
        stopped when the replicas limit forces eviction or during shutdown.

        Args:
            sandbox_id: The ID of the sandbox to release.
        """
        info = None
        thread_ids_to_remove: list[str] = []

        self._unpin_sandbox_run(sandbox_id)
        with self._lock:
            self._sandboxes.pop(sandbox_id, None)
            info = self._sandbox_infos.pop(sandbox_id, None)
            thread_ids_to_remove = [tid for tid, sid in self._thread_sandboxes.items() if sid == sandbox_id]
            for tid in thread_ids_to_remove:
                del self._thread_sandboxes[tid]
            self._last_activity.pop(sandbox_id, None)
            self._probe_ok_at.pop(sandbox_id, None)
            # Park in warm pool — container keeps running
            if info and sandbox_id not in self._warm_pool:
                self._warm_pool[sandbox_id] = (info, time.time())

        logger.info(f"Released sandbox {sandbox_id} to warm pool (container still running)")

    def destroy(self, sandbox_id: str) -> None:
        """Destroy a sandbox: stop the container and free all resources.

        Unlike release(), this actually stops the container.  Use this for
        explicit cleanup, capacity-driven eviction, or shutdown.

        Args:
            sandbox_id: The ID of the sandbox to destroy.
        """
        info = None
        thread_ids_to_remove: list[str] = []

        self._unpin_sandbox_run(sandbox_id)
        with self._lock:
            self._sandboxes.pop(sandbox_id, None)
            info = self._sandbox_infos.pop(sandbox_id, None)
            thread_ids_to_remove = [tid for tid, sid in self._thread_sandboxes.items() if sid == sandbox_id]
            for tid in thread_ids_to_remove:
                del self._thread_sandboxes[tid]
            self._last_activity.pop(sandbox_id, None)
            self._probe_ok_at.pop(sandbox_id, None)
            self._probe_locks.pop(sandbox_id, None)
            self._sandbox_owners.pop(sandbox_id, None)
            # Also pull from warm pool if it was parked there
            if info is None and sandbox_id in self._warm_pool:
                info, _ = self._warm_pool.pop(sandbox_id)
            else:
                self._warm_pool.pop(sandbox_id, None)

        if info:
            if self._destroy_backend_info_if_owned(sandbox_id, info):
                logger.info(f"Destroyed sandbox {sandbox_id}")

    def shutdown(self) -> None:
        """Shutdown all sandboxes. Thread-safe and idempotent."""
        with self._lock:
            if self._shutdown_called:
                return
            self._shutdown_called = True
            sandbox_ids = list(self._sandboxes.keys())
            warm_items = list(self._warm_pool.items())
            run_lease_ids = list(self._run_leases.keys())
            self._warm_pool.clear()
            self._run_leases.clear()
            self._probe_ok_at.clear()
            self._probe_locks.clear()
            self._sandbox_owners.clear()

        # Stop idle checker and heartbeat
        self._idle_checker_stop.set()
        if self._idle_checker_thread is not None and self._idle_checker_thread.is_alive():
            self._idle_checker_thread.join(timeout=5)
            logger.info("Stopped idle checker thread")
        self._heartbeat_stop.set()
        if self._heartbeat_thread is not None and self._heartbeat_thread.is_alive():
            self._heartbeat_thread.join(timeout=5)
            logger.info("Stopped sandbox heartbeat thread")

        for sandbox_id in run_lease_ids:
            self._delete_run_lease(sandbox_id)
        try:
            self._instance_heartbeat_path().unlink(missing_ok=True)
        except OSError:
            pass

        logger.info(f"Shutting down {len(sandbox_ids)} active + {len(warm_items)} warm-pool sandbox(es)")
        pending_creates = len(getattr(self, "_backend_create_operations", {}))
        if pending_creates:
            logger.warning(
                "Shutdown observed %s unfinished sandbox backend create operation(s); their completion callbacks retain compensation ownership",
                pending_creates,
            )

        for sandbox_id in sandbox_ids:
            try:
                self.destroy(sandbox_id)
            except Exception as e:
                logger.error(f"Failed to destroy sandbox {sandbox_id} during shutdown: {e}")

        for sandbox_id, (info, _) in warm_items:
            try:
                if self._destroy_backend_info_if_owned(sandbox_id, info):
                    logger.info(f"Destroyed warm-pool sandbox {sandbox_id} during shutdown")
            except Exception as e:
                logger.error(f"Failed to destroy warm-pool sandbox {sandbox_id} during shutdown: {e}")
