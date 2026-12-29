"""Upload router for handling file uploads."""

import logging
import os
import stat
from dataclasses import dataclass
from pathlib import Path

from fastapi import APIRouter, Depends, File, HTTPException, Request, UploadFile
from pydantic import BaseModel, Field

from typing import Any

from app.gateway.authz import require_permission
from app.gateway.deps import get_config
from deerflow.config.app_config import AppConfig
from deerflow.config.paths import get_paths
from deerflow.runtime.user_context import get_effective_user_id
from deerflow.sandbox.sandbox_provider import SandboxProvider, get_sandbox_provider
from deerflow.uploads.manager import (
    PathTraversalError,
    UnsafeUploadPathError,
    claim_unique_filename,
    delete_file_safe,
    enrich_file_listing,
    ensure_uploads_dir,
    get_uploads_dir,
    list_files_in_dir,
    normalize_filename,
    open_upload_file_no_symlink,
    upload_artifact_url,
    upload_virtual_path,
)
from deerflow.utils.file_conversion import CONVERTIBLE_EXTENSIONS, convert_file_to_markdown

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/threads/{thread_id}/uploads", tags=["uploads"])

UPLOAD_CHUNK_SIZE = 8192
DEFAULT_MAX_FILES = 10
DEFAULT_MAX_FILE_SIZE = 100 * 1024 * 1024
DEFAULT_MAX_TOTAL_SIZE = 300 * 1024 * 1024
# Image extensions that can be inlined for a vision model at run time.
IMAGE_UPLOAD_EXTENSIONS = frozenset({".jpg", ".jpeg", ".png", ".webp"})
# Same value as ``app.gateway.external.attachments.MAX_INLINE_IMAGE_BYTES``
# (the run-time inline ceiling). A bigger image could never reach the model, so
# it is rejected at the upload boundary instead of failing later on the run.
MAX_IMAGE_UPLOAD_BYTES = 20 * 1024 * 1024
IMAGE_TOO_LARGE_MESSAGE = "单图最大支持20MB，请重新上传"


class UploadResponse(BaseModel):
    """Response model for file upload."""

    success: bool
    files: list[dict[str, str]]
    message: str
    skipped_files: list[str] = Field(default_factory=list)


class UploadLimits(BaseModel):
    """Application-level upload limits exposed to clients."""

    max_files: int
    max_file_size: int
    max_total_size: int


def _make_file_sandbox_writable(file_path: os.PathLike[str] | str) -> None:
    """Ensure uploaded files remain writable when mounted into non-local sandboxes.

    In AIO sandbox mode, the gateway writes the authoritative host-side file
    first, then the sandbox runtime may rewrite the same mounted path. Granting
    world-writable access here prevents permission mismatches between the
    gateway user and the sandbox runtime user.
    """
    file_stat = os.lstat(file_path)
    if stat.S_ISLNK(file_stat.st_mode):
        logger.warning("Skipping sandbox chmod for symlinked upload path: %s", file_path)
        return

    writable_mode = stat.S_IMODE(file_stat.st_mode) | stat.S_IWUSR | stat.S_IWGRP | stat.S_IWOTH | stat.S_IRGRP | stat.S_IROTH
    chmod_kwargs = {"follow_symlinks": False} if os.chmod in os.supports_follow_symlinks else {}
    os.chmod(file_path, writable_mode, **chmod_kwargs)


def _make_file_sandbox_readable(file_path: os.PathLike[str] | str) -> None:
    """Ensure uploaded files are readable by the sandbox process.

    For Docker sandboxes (AIO), the gateway writes files as root with 0o600
    permissions, then bind-mounts the host directory into the container. The
    sandbox process inside the container runs as a non-root user and cannot
    read those files without group/other read bits. This function adds
    ``S_IRGRP | S_IROTH`` so the sandbox can read the uploaded content.
    """
    file_stat = os.lstat(file_path)
    if stat.S_ISLNK(file_stat.st_mode):
        logger.warning("Skipping sandbox chmod for symlinked upload path: %s", file_path)
        return

    readable_mode = stat.S_IMODE(file_stat.st_mode) | stat.S_IRGRP | stat.S_IROTH
    chmod_kwargs = {"follow_symlinks": False} if os.chmod in os.supports_follow_symlinks else {}
    os.chmod(file_path, readable_mode, **chmod_kwargs)


def _uses_thread_data_mounts(sandbox_provider: SandboxProvider) -> bool:
    return bool(getattr(sandbox_provider, "uses_thread_data_mounts", False))


def _get_uploads_config_value(app_config: AppConfig, key: str, default: object) -> object:
    """Read a value from the uploads config, supporting dict and attribute access."""
    uploads_cfg = getattr(app_config, "uploads", None)
    if isinstance(uploads_cfg, dict):
        return uploads_cfg.get(key, default)
    return getattr(uploads_cfg, key, default)


def _get_upload_limit(app_config: AppConfig, key: str, default: int, *, legacy_key: str | None = None) -> int:
    try:
        value = _get_uploads_config_value(app_config, key, None)
        if value is None and legacy_key is not None:
            value = _get_uploads_config_value(app_config, legacy_key, None)
        if value is None:
            value = default
        limit = int(value)
        if limit <= 0:
            raise ValueError
        return limit
    except Exception:
        logger.warning("Invalid uploads.%s value; falling back to %d", key, default)
        return default


def _get_upload_limits(app_config: AppConfig) -> UploadLimits:
    return UploadLimits(
        max_files=_get_upload_limit(app_config, "max_files", DEFAULT_MAX_FILES, legacy_key="max_file_count"),
        max_file_size=_get_upload_limit(app_config, "max_file_size", DEFAULT_MAX_FILE_SIZE, legacy_key="max_single_file_size"),
        max_total_size=_get_upload_limit(app_config, "max_total_size", DEFAULT_MAX_TOTAL_SIZE),
    )


def _cleanup_uploaded_paths(paths: list[os.PathLike[str] | str]) -> None:
    for path in reversed(paths):
        try:
            os.unlink(path)
        except FileNotFoundError:
            pass
        except Exception:
            logger.warning("Failed to clean up upload path after rejected request: %s", path, exc_info=True)


async def _upload_size(file: UploadFile) -> int | None:
    """Return the byte size of an incoming part without buffering its content."""
    size = getattr(file, "size", None)
    if isinstance(size, int) and size >= 0:
        return size
    # Starlette only accepts a single argument in ``UploadFile.seek``, so the
    # underlying spooled file is queried directly and reset afterwards.
    stream = getattr(file, "file", None)
    if stream is None:
        return None
    try:
        stream.seek(0, os.SEEK_END)
        size = stream.tell()
    except Exception:
        logger.debug("Could not determine the size of an uploaded part", exc_info=True)
        return None
    try:
        stream.seek(0)
    except Exception:
        logger.warning("Failed to rewind an uploaded part after sizing it", exc_info=True)
    return int(size)


async def _reject_oversized_image(file: UploadFile, display_filename: str) -> None:
    """Reject an image above the inline ceiling before anything is written.

    Only the four inlinable image extensions are gated; documents keep the
    configured ``uploads.max_file_size`` ceiling (a 50MB xlsx stays accepted).
    """
    if Path(display_filename).suffix.lower() not in IMAGE_UPLOAD_EXTENSIONS:
        return
    size = await _upload_size(file)
    if size is None or size <= MAX_IMAGE_UPLOAD_BYTES:
        return
    raise HTTPException(
        status_code=413,
        detail={
            "code": "image_too_large",
            "message": (
                f"{IMAGE_TOO_LARGE_MESSAGE}：{display_filename} 实际 {size} 字节，"
                f"单图上限 {MAX_IMAGE_UPLOAD_BYTES} 字节"
            ),
            "filename": display_filename,
            "size": size,
            "max_size": MAX_IMAGE_UPLOAD_BYTES,
        },
    )


async def _write_upload_file_with_limits(
    file: UploadFile,
    *,
    uploads_dir: os.PathLike[str] | str,
    display_filename: str,
    max_single_file_size: int,
    max_total_size: int,
    total_size: int,
) -> tuple[os.PathLike[str] | str, int, int]:
    await _reject_oversized_image(file, display_filename)
    file_size = 0
    file_path, fh = open_upload_file_no_symlink(uploads_dir, display_filename)
    try:
        while chunk := await file.read(UPLOAD_CHUNK_SIZE):
            file_size += len(chunk)
            total_size += len(chunk)
            if file_size > max_single_file_size:
                raise HTTPException(status_code=413, detail=f"File too large: {display_filename}")
            if total_size > max_total_size:
                raise HTTPException(status_code=413, detail="Total upload size too large")
            fh.write(chunk)
    except Exception:
        fh.close()
        try:
            os.unlink(file_path)
        except FileNotFoundError:
            pass
        raise
    else:
        fh.close()
    return file_path, file_size, total_size


def _auto_convert_documents_enabled(app_config: AppConfig) -> bool:
    """Return whether automatic host-side document conversion is enabled.

    The secure default is disabled unless an operator explicitly opts in via
    uploads.auto_convert_documents in config.yaml.
    """
    try:
        raw = _get_uploads_config_value(app_config, "auto_convert_documents", False)
        if isinstance(raw, str):
            return raw.strip().lower() in {"1", "true", "yes", "on"}
        return bool(raw)
    except Exception:
        return False


@router.post("", response_model=UploadResponse)
@require_permission("threads", "write", owner_check=True, require_existing=False)
async def upload_files(
    thread_id: str,
    request: Request,
    files: list[UploadFile] = File(...),
    config: AppConfig = Depends(get_config),
) -> UploadResponse:
    """Upload multiple files to a thread's uploads directory."""
    if not files:
        raise HTTPException(status_code=400, detail="No files provided")

    limits = _get_upload_limits(config)
    if len(files) > limits.max_files:
        raise HTTPException(status_code=413, detail=f"Too many files: maximum is {limits.max_files}")

    try:
        uploads_dir = ensure_uploads_dir(thread_id)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    sandbox_uploads = get_paths().sandbox_uploads_dir(thread_id, user_id=get_effective_user_id())
    uploaded_files = []
    written_paths = []
    sandbox_sync_targets = []
    skipped_files = []
    total_size = 0
    # Track filenames within this request so duplicate form parts do not
    # silently truncate each other. Existing uploads keep the historical
    # overwrite behavior for a single replacement upload.
    seen_filenames: set[str] = set()

    sandbox_provider = get_sandbox_provider()
    sync_to_sandbox = not _uses_thread_data_mounts(sandbox_provider)
    sandbox = None
    sandbox_id: str | None = None
    if sync_to_sandbox:
        sandbox_id = sandbox_provider.acquire(thread_id)
        sandbox = sandbox_provider.get(sandbox_id)
        if sandbox is None:
            raise HTTPException(status_code=500, detail="Failed to acquire sandbox")
    auto_convert_documents = _auto_convert_documents_enabled(config)

    def _release_sandbox() -> None:
        if sandbox_id is not None:
            try:
                sandbox_provider.release(sandbox_id)
            except Exception:
                logger.exception("Failed to release sandbox %s", sandbox_id)

    try:
        for file in files:
            if not file.filename:
                continue

            try:
                original_filename = normalize_filename(file.filename)
                safe_filename = claim_unique_filename(original_filename, seen_filenames)
            except ValueError:
                logger.warning(f"Skipping file with unsafe filename: {file.filename!r}")
                continue

            try:
                file_path, file_size, total_size = await _write_upload_file_with_limits(
                    file,
                    uploads_dir=uploads_dir,
                    display_filename=safe_filename,
                    max_single_file_size=limits.max_file_size,
                    max_total_size=limits.max_total_size,
                    total_size=total_size,
                )
                written_paths.append(file_path)

                virtual_path = upload_virtual_path(safe_filename)

                if sync_to_sandbox:
                    sandbox_sync_targets.append((file_path, virtual_path))

                file_info = {
                    "filename": safe_filename,
                    "size": str(file_size),
                    "path": str(sandbox_uploads / safe_filename),
                    "virtual_path": virtual_path,
                    "artifact_url": upload_artifact_url(thread_id, safe_filename),
                }
                if safe_filename != original_filename:
                    file_info["original_filename"] = original_filename

                logger.info(f"Saved file: {safe_filename} ({file_size} bytes) to {file_info['path']}")

                file_ext = file_path.suffix.lower()
                if auto_convert_documents and file_ext in CONVERTIBLE_EXTENSIONS:
                    md_path = await convert_file_to_markdown(file_path)
                    if md_path:
                        written_paths.append(md_path)
                        md_virtual_path = upload_virtual_path(md_path.name)

                        if sync_to_sandbox:
                            sandbox_sync_targets.append((md_path, md_virtual_path))

                        file_info["markdown_file"] = md_path.name
                        file_info["markdown_path"] = str(sandbox_uploads / md_path.name)
                        file_info["markdown_virtual_path"] = md_virtual_path
                        file_info["markdown_artifact_url"] = upload_artifact_url(thread_id, md_path.name)

                uploaded_files.append(file_info)

            except HTTPException as e:
                _cleanup_uploaded_paths(written_paths)
                raise e
            except UnsafeUploadPathError as e:
                logger.warning("Skipping upload with unsafe destination %s: %s", file.filename, e)
                skipped_files.append(safe_filename)
                continue
            except Exception as e:
                logger.error(f"Failed to upload {file.filename}: {e}")
                _cleanup_uploaded_paths(written_paths)
                raise HTTPException(status_code=500, detail=f"Failed to upload {file.filename}: {str(e)}")

        # Uploaded files are created with 0o600 permissions (owner read/write only).
        # In Docker sandbox deployments the gateway writes as root but the sandbox
        # process runs as a non-root user (typically UID 1000).  Without group/other
        # read bits the sandbox cannot access the files — whether the uploads
        # directory is bind-mounted into the container or synced via
        # sandbox.update_file.  Always add group/other read bits so every sandbox
        # configuration can read the uploaded content.
        for file_path in written_paths:
            _make_file_sandbox_readable(file_path)

        if sync_to_sandbox:
            for file_path, virtual_path in sandbox_sync_targets:
                _make_file_sandbox_writable(file_path)
                # Copy the uploaded file into the sandbox without loading the
                # entire file into memory. Local sandboxes override this with a
                # filesystem copy; other backends fall back to a chunked read.
                sandbox.update_file_from_path(virtual_path, str(file_path))
    finally:
        _release_sandbox()

    message = f"Successfully uploaded {len(uploaded_files)} file(s)"
    if skipped_files:
        message += f"; skipped {len(skipped_files)} unsafe file(s)"

    return UploadResponse(
        success=not skipped_files,
        files=uploaded_files,
        message=message,
        skipped_files=skipped_files,
    )


@router.get("/limits", response_model=UploadLimits)
@require_permission("threads", "read", owner_check=True)
async def get_upload_limits(
    thread_id: str,
    request: Request,
    config: AppConfig = Depends(get_config),
) -> UploadLimits:
    """Return upload limits used by the gateway for this thread."""
    return _get_upload_limits(config)


@router.get("/list", response_model=dict)
@require_permission("threads", "read", owner_check=True)
async def list_uploaded_files(thread_id: str, request: Request) -> dict:
    """List all files in a thread's uploads directory."""
    try:
        uploads_dir = get_uploads_dir(thread_id)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    result = list_files_in_dir(uploads_dir)
    enrich_file_listing(result, thread_id)

    # Gateway additionally includes the sandbox-relative path.
    sandbox_uploads = get_paths().sandbox_uploads_dir(thread_id, user_id=get_effective_user_id())
    for f in result["files"]:
        f["path"] = str(sandbox_uploads / f["filename"])

    return result


@router.delete("/{filename}")
@require_permission("threads", "delete", owner_check=True, require_existing=True)
async def delete_uploaded_file(thread_id: str, filename: str, request: Request) -> dict:
    """Delete a file from a thread's uploads directory."""
    try:
        uploads_dir = get_uploads_dir(thread_id)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    try:
        return delete_file_safe(uploads_dir, filename, convertible_extensions=CONVERTIBLE_EXTENSIONS)
    except FileNotFoundError:
        raise HTTPException(status_code=404, detail=f"File not found: {filename}")
    except PathTraversalError:
        raise HTTPException(status_code=400, detail="Invalid path")
    except Exception as e:
        logger.error(f"Failed to delete {filename}: {e}")
        raise HTTPException(status_code=500, detail=f"Failed to delete {filename}: {str(e)}")


# ---------------------------------------------------------------------------
# Reusable pure helper (no HTTP decorators) so scoped upload endpoints such
# as the published-agent /conversations/{id}/uploads path can share the same
# write / quota / conversion logic without copy/pasting route bodies.
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class UploadContext:
    """Everything ``perform_upload_for_thread`` needs outside HTTP."""

    thread_id: str
    effective_user_id: str
    app_config: AppConfig
    limits: UploadLimits | None = None


async def perform_upload_for_thread(
    *,
    ctx: UploadContext,
    files: list[UploadFile],
) -> UploadResponse:
    """Write a batch of uploads to ``ctx.thread_id`` and return their records.

    Identical behaviour to the route body of ``POST /api/threads/{id}/uploads``.
    Raises ``HTTPException`` on malformed input / quota exceeded / IO failure
    so route callers can propagate without further handling.
    """
    if not files:
        raise HTTPException(status_code=400, detail="No files provided")
    limits = ctx.limits if ctx.limits is not None else _get_upload_limits(ctx.app_config)
    if len(files) > limits.max_files:
        raise HTTPException(status_code=413, detail=f"Too many files: maximum is {limits.max_files}")
    try:
        # The owner scope must be the one the caller resolved: the ambient
        # user context can name a different owner (published / cross-owner
        # ingress), and the upload would then be written into a bucket the
        # sandbox sync below does not read.
        uploads_dir = ensure_uploads_dir(ctx.thread_id, user_id=ctx.effective_user_id)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    sandbox_uploads = get_paths().sandbox_uploads_dir(ctx.thread_id, user_id=ctx.effective_user_id)
    uploaded_files: list[dict[str, Any]] = []
    written_paths: list[Any] = []
    sandbox_sync_targets: list[tuple[Any, Any]] = []
    skipped_files: list[str] = []
    total_size = 0
    seen_filenames: set[str] = set()

    sandbox_provider = get_sandbox_provider()
    sync_to_sandbox = not _uses_thread_data_mounts(sandbox_provider)
    sandbox = None
    sandbox_id: str | None = None
    if sync_to_sandbox:
        sandbox_id = sandbox_provider.acquire(ctx.thread_id)
        sandbox = sandbox_provider.get(sandbox_id)
        if sandbox is None:
            raise HTTPException(status_code=500, detail="Failed to acquire sandbox")
    auto_convert_documents = _auto_convert_documents_enabled(ctx.app_config)

    def _release_sandbox() -> None:
        if sandbox_id is not None:
            try:
                sandbox_provider.release(sandbox_id)
            except Exception:
                logger.exception("Failed to release sandbox %s", sandbox_id)

    try:
        for file in files:
            if not file.filename:
                continue
            try:
                original_filename = normalize_filename(file.filename)
                safe_filename = claim_unique_filename(original_filename, seen_filenames)
            except ValueError:
                logger.warning("Skipping file with unsafe filename: %r", file.filename)
                continue
            try:
                file_path, file_size, total_size = await _write_upload_file_with_limits(
                    file,
                    uploads_dir=uploads_dir,
                    display_filename=safe_filename,
                    max_single_file_size=limits.max_file_size,
                    max_total_size=limits.max_total_size,
                    total_size=total_size,
                )
                written_paths.append(file_path)
                virtual_path = upload_virtual_path(safe_filename)
                if sync_to_sandbox:
                    sandbox_sync_targets.append((file_path, virtual_path))
                file_info: dict[str, Any] = {
                    "filename": safe_filename,
                    "size": str(file_size),
                    "path": str(sandbox_uploads / safe_filename),
                    "virtual_path": virtual_path,
                    "artifact_url": upload_artifact_url(ctx.thread_id, safe_filename),
                }
                if safe_filename != original_filename:
                    file_info["original_filename"] = original_filename
                logger.info(
                    "Saved file: %s (%d bytes) to %s (thread=%s user=%s)",
                    safe_filename,
                    file_size,
                    file_info["path"],
                    ctx.thread_id,
                    ctx.effective_user_id,
                )
                file_ext = Path(str(file_path)).suffix.lower()
                if auto_convert_documents and file_ext in CONVERTIBLE_EXTENSIONS:
                    md_path = await convert_file_to_markdown(file_path)
                    if md_path:
                        written_paths.append(md_path)
                        md_virtual_path = upload_virtual_path(md_path.name)
                        if sync_to_sandbox:
                            sandbox_sync_targets.append((md_path, md_virtual_path))
                        file_info["markdown_file"] = md_path.name
                        file_info["markdown_path"] = str(sandbox_uploads / md_path.name)
                        file_info["markdown_virtual_path"] = md_virtual_path
                        file_info["markdown_artifact_url"] = upload_artifact_url(ctx.thread_id, md_path.name)
                uploaded_files.append(file_info)
            except HTTPException as e:
                _cleanup_uploaded_paths(written_paths)
                raise e
            except UnsafeUploadPathError as e:
                logger.warning("Skipping upload with unsafe destination %s: %s", file.filename, e)
                skipped_files.append(safe_filename)
                continue
            except Exception as e:  # noqa: BLE001
                logger.error("Failed to upload %s: %s", file.filename, e)
                _cleanup_uploaded_paths(written_paths)
                raise HTTPException(status_code=500, detail=f"Failed to upload {file.filename}: {str(e)}")
        for file_path in written_paths:
            _make_file_sandbox_readable(file_path)
        if sync_to_sandbox:
            for file_path, virtual_path in sandbox_sync_targets:
                _make_file_sandbox_writable(file_path)
                sandbox.update_file_from_path(virtual_path, str(file_path))
    finally:
        _release_sandbox()

    message = f"Successfully uploaded {len(uploaded_files)} file(s)"
    if skipped_files:
        message += f"; skipped {len(skipped_files)} unsafe file(s)"
    return UploadResponse(
        success=not skipped_files,
        files=uploaded_files,
        message=message,
        skipped_files=skipped_files,
    )
