"""Unified log formatting for the DeerFlow backends.

Every record is rendered with an ISO 8601 timestamp as the first token of the
line, using the process's real local UTC offset (``+00:00`` inside a UTC
container, ``+08:00`` on an Asia/Shanghai host) and millisecond precision::

    2026-12-16T15:54:07.123+08:00 INFO  [deerflow.runtime.runs.manager] Run ... -> success

The timestamp is prepended, never inserted, so message-level markers such as
``[SandboxAudit]``, ``[LLM_ERROR_MATCH]``, ``Sandbox container startup
options`` and ``Run ... -> success`` stay intact for existing greps.
"""

from __future__ import annotations

import logging
import re
from datetime import datetime

# Same body as Alembic's generic formatter, so adding the timestamp does not
# change any of the existing line shapes.
LOG_FORMAT = "%(asctime)s %(levelname)-5.5s [%(name)s] %(message)s"

_TIMESTAMP_AT_LINE_START = re.compile(r"^\d{4}-\d{2}-\d{2}[ T]\d{2}:\d{2}:\d{2}")


def format_timestamp(created: float) -> str:
    """Render *created* (epoch seconds) as ISO 8601 with the real local offset."""
    return datetime.fromtimestamp(created).astimezone().isoformat(timespec="milliseconds")


class TimestampedFormatter(logging.Formatter):
    """Formatter whose ``%(asctime)s`` is the unified ISO 8601 timestamp."""

    def formatTime(self, record: logging.LogRecord, datefmt: str | None = None) -> str:  # noqa: N802 - stdlib API
        return format_timestamp(record.created)


class PrefixedFormatter(logging.Formatter):
    """Prefix another formatter's output with the unified timestamp.

    Used for uvicorn's ``DefaultFormatter`` / ``AccessFormatter``, which carry
    fields (``levelprefix``, ``client_addr``, ...) a plain format string cannot
    reproduce. Only the first line is prefixed; traceback continuation lines
    come from the wrapped formatter and stay unprefixed. Output that already
    starts with a timestamp is passed through unchanged so a custom uvicorn
    log config cannot produce two timestamps on one line.
    """

    def __init__(self, inner: logging.Formatter | None = None) -> None:
        super().__init__()
        self._inner = inner or logging.Formatter()

    def format(self, record: logging.LogRecord) -> str:
        rendered = self._inner.format(record)
        if _TIMESTAMP_AT_LINE_START.match(rendered):
            return rendered
        return f"{format_timestamp(record.created)} {rendered}"


def configure_root_logging(level: int = logging.INFO) -> None:
    """Install the unified handler on the root logger.

    Mirrors ``logging.basicConfig``: pre-installed root handlers (pytest,
    embedded hosts, coloredlogs) are left untouched.
    """
    root = logging.getLogger()
    if root.handlers:
        return
    handler = logging.StreamHandler()
    handler.setFormatter(TimestampedFormatter(LOG_FORMAT))
    root.addHandler(handler)
    root.setLevel(level)


def apply_unified_formatter() -> None:
    """Re-apply the unified formatter to the current root handlers.

    Alembic's ``fileConfig`` (run by startup migrations) replaces the root
    handler with its ini-configured formatter, which has no timestamp. Calling
    this afterwards keeps the timestamp without changing the levels that
    ``alembic.ini`` deliberately sets (e.g. ``sqlalchemy.engine`` = WARN).
    """
    formatter = TimestampedFormatter(LOG_FORMAT)
    for handler in logging.getLogger().handlers:
        handler.setFormatter(formatter)


def apply_formatter_to_uvicorn() -> None:
    """Prefix timestamps onto uvicorn's own (already installed) handlers.

    uvicorn configures logging before importing the ASGI app, so its handlers
    exist by the time this module runs. Handlers that already emit a
    timestamp are skipped to avoid stacked prefixes.
    """
    for name in ("uvicorn", "uvicorn.error", "uvicorn.access"):
        for handler in logging.getLogger(name).handlers:
            formatter = handler.formatter
            if isinstance(formatter, PrefixedFormatter):
                continue
            # A custom formatter may not call ``Formatter.__init__``, so ``_fmt``
            # can be missing. This runs at import time, where an AttributeError
            # would abort startup — probe defensively instead.
            fmt = getattr(formatter, "_fmt", None)
            if isinstance(fmt, str) and "asctime" in fmt:
                continue
            handler.setFormatter(PrefixedFormatter(formatter))
