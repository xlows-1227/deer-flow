from typing import Any

from pydantic import BaseModel, ConfigDict, Field, model_validator

from deerflow.config.lenient_numeric import apply_numeric_fallback


class VolumeMountConfig(BaseModel):
    """Configuration for a volume mount."""

    host_path: str = Field(..., description="Path on the host machine")
    container_path: str = Field(..., description="Path inside the container")
    read_only: bool = Field(default=False, description="Whether the mount is read-only")


class SandboxConfig(BaseModel):
    """Config section for a sandbox.

    Common options:
        use: Class path of the sandbox provider (required)
        allow_host_bash: Enable host-side bash execution for LocalSandboxProvider.
            Dangerous and intended only for fully trusted local workflows.

    AioSandboxProvider specific options:
        image: Docker image to use (default: enterprise-public-cn-beijing.cr.volces.com/vefaas-public/all-in-one-sandbox:latest)
        port: Base port for sandbox containers (default: 8080)
        replicas: Maximum number of concurrent sandbox containers (default: 3). When the limit is reached the least-recently-used sandbox is evicted to make room.
        container_prefix: Prefix for container names (default: deer-flow-sandbox)
        idle_timeout: Idle timeout in seconds before sandbox is released (default: 600 = 10 minutes). Set to 0 to disable.
        max_sandboxes_per_user: Per-user concurrent sandbox quota (default: 3).
        max_containers: Global container protection line (default: max(2 * replicas, 8)).
        container_memory_limit / container_cpu_limit: Docker resource ceilings per sandbox (defaults: 4g / 2).
        shm_size: Docker --shm-size for sandbox containers (default: 2g; "0" or "" disables it).
        browser_metrics_tmpfs: Size cap for a tmpfs mounted only on the container's BrowserMetrics
            directory (disabled by default: needs an image that pre-creates the directory;
            "0" or "" keeps it disabled).
        tmpfs_mounts: Optional docker --tmpfs mounts (disabled by default; verify in-image paths first).
        disk_usage_warn_bytes / disk_usage_hard_limit_bytes: Writable-layer sampling thresholds
            (both default 0 = disabled, so a misconfigured limit cannot kill sandboxes).
        restart_failure_threshold / restart_failure_window_seconds / restart_cooldown_seconds:
            Crash circuit breaker that stops endless rebuild storms.
        mounts: List of volume mounts to share directories with the container
        environment: Environment variables to inject into the container (values starting with $ are resolved from host env)
    """

    use: str = Field(
        ...,
        description="Class path of the sandbox provider (e.g. deerflow.sandbox.local:LocalSandboxProvider)",
    )
    allow_host_bash: bool = Field(
        default=False,
        description="Allow the bash tool to execute directly on the host when using LocalSandboxProvider. Dangerous; intended only for fully trusted local environments.",
    )
    image: str | None = Field(
        default=None,
        description="Docker image to use for the sandbox container",
    )
    port: int | None = Field(
        default=None,
        description="Base port for sandbox containers",
    )
    replicas: int | None = Field(
        default=None,
        description="Maximum number of concurrent sandbox containers (default: 3). When the limit is reached the least-recently-used sandbox is evicted to make room.",
    )
    container_prefix: str | None = Field(
        default=None,
        description="Prefix for container names",
    )
    idle_timeout: int | None = Field(
        default=None,
        description="Idle timeout in seconds before sandbox is released (default: 600 = 10 minutes). Set to 0 to disable.",
    )
    max_sandboxes_per_user: int | None = Field(
        default=None,
        ge=1,
        description=(
            "Maximum sandboxes one user may occupy at the same time (default: 3). "
            "When reached, that user's oldest idle sandboxes are reclaimed first; "
            "only that user's new sandbox is rejected. Other users are unaffected. "
            "The count covers the sandboxes of the current gateway process, so a "
            "deployment with several worker processes allows the configured value "
            "per process."
        ),
    )
    max_containers: int | None = Field(
        default=None,
        ge=1,
        description=(
            "Global protection line for tracked sandbox containers "
            "(default: max(2 * replicas, 8)). Reaching it triggers forced reconciliation "
            "against the host container list, then idle LRU reclamation, and only then "
            "rejects new sandbox creation. Running runs are never interrupted."
        ),
    )
    container_memory_limit: str | None = Field(
        default=None,
        description="Docker memory ceiling per sandbox container (default: 4g; empty string disables the limit).",
    )
    container_cpu_limit: str | None = Field(
        default=None,
        description="Docker CPU ceiling per sandbox container (default: 2; empty string disables the limit).",
    )
    shm_size: str | None = Field(
        default=None,
        description=(
            "Docker --shm-size for sandbox containers (default: 2g). Chromium crashes when /dev/shm "
            "is left at the Docker default of 64m. Set to \"0\" or an empty string to omit the flag "
            "and keep the old behavior."
        ),
    )
    browser_metrics_tmpfs: str | None = Field(
        default=None,
        description=(
            "Size cap (e.g. \"64m\") for a tmpfs mounted on the container's "
            "/home/gem/.config/browser/BrowserMetrics directory, so runaway .pma files cannot fill "
            "the writable layer. Disabled by default: only that subdirectory is mounted (the "
            "browser profile stays on disk), and the mount only works on an image that already "
            "pre-creates /home/gem/.config/browser/BrowserMetrics with ownership 1000:1000 — "
            "otherwise Docker pre-creates /home/gem/.config as root and the entrypoint fails with "
            "\"Permission denied\". Set to \"0\" or an empty string to keep it disabled."
        ),
    )
    tmpfs_mounts: list[str] = Field(
        default_factory=list,
        description=(
            "Optional docker --tmpfs mounts (e.g. '/tmp:rw,size=512m'). Disabled by default. "
            "Before enabling, verify every path already exists inside the image with the expected "
            "ownership/mode: mounting tmpfs over a populated directory hides its contents and can "
            "break the sandbox runtime."
        ),
    )
    disk_usage_warn_bytes: int = Field(
        default=0,
        ge=0,
        description=(
            "Sample each sandbox container's writable layer size every idle tick and warn above this "
            "value. 0 (default) disables sampling entirely."
        ),
    )
    disk_usage_hard_limit_bytes: int = Field(
        default=0,
        ge=0,
        description=(
            "Destroy a sandbox container whose writable layer exceeds this value, but only when it "
            "has no run lease (a live run is never interrupted). 0 (default) disables the hard kill."
        ),
    )
    restart_failure_threshold: int = Field(
        default=5,
        ge=0,
        description=(
            "Circuit breaker: after this many rebuild/probe failures for the same sandbox inside "
            "restart_failure_window_seconds, destroy it and refuse rebuilds during the cooldown "
            "instead of retrying forever. 0 disables the breaker."
        ),
    )
    restart_failure_window_seconds: int = Field(
        default=600,
        ge=1,
        description="Sliding window for counting sandbox rebuild/probe failures.",
    )
    restart_cooldown_seconds: int = Field(
        default=300,
        ge=1,
        description="How long a tripped sandbox circuit stays open before a rebuild is attempted again.",
    )
    mounts: list[VolumeMountConfig] = Field(
        default_factory=list,
        description="List of volume mounts to share directories between host and container",
    )
    environment: dict[str, str] = Field(
        default_factory=dict,
        description="Environment variables to inject into the sandbox container. Values starting with $ will be resolved from host environment variables.",
    )

    bash_output_max_chars: int = Field(
        default=20000,
        ge=0,
        description="Maximum characters to keep from bash tool output. Output exceeding this limit is middle-truncated (head + tail), preserving the first and last half. Set to 0 to disable truncation.",
    )
    read_file_output_max_chars: int = Field(
        default=50000,
        ge=0,
        description="Maximum characters to keep from read_file tool output. Output exceeding this limit is head-truncated. Set to 0 to disable truncation.",
    )
    read_file_max_bytes: int = Field(
        default=5 * 1024 * 1024,
        ge=0,
        description=(
            "Files larger than this many bytes are rejected by the read_file tool before any content is loaded, "
            "with a hint to use bash/python or to split the file. Set to 0 to disable the guard."
        ),
    )
    write_file_max_bytes: int = Field(
        default=10 * 1024 * 1024,
        ge=0,
        description=(
            "Single files larger than this many bytes are rejected by the write_file tool before the write happens, "
            "so a runaway generation cannot fill the sandbox disk. Set to 0 to disable the guard."
        ),
    )
    ls_output_max_chars: int = Field(
        default=20000,
        ge=0,
        description="Maximum characters to keep from ls tool output. Output exceeding this limit is head-truncated. Set to 0 to disable truncation.",
    )

    @model_validator(mode="before")
    @classmethod
    def _fall_back_on_invalid_numbers(cls, data: Any) -> Any:
        """Keep an invalid numeric value from stopping the process at startup.

        A mistyped size or limit in ``config.yaml`` must not make the whole
        gateway unbootable: the key falls back to its default and the problem
        is logged, so the deployment stays up with a safe value.
        """
        return apply_numeric_fallback(cls, data, label="sandbox")

    model_config = ConfigDict(extra="allow")
