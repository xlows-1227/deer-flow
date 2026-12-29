"""Lenient handling of numeric configuration values.

A mistyped size, limit or budget in ``config.yaml`` must not make the whole
gateway unbootable: the offending key falls back to its default and the
problem is logged, so the deployment stays up with a safe value.
"""

from __future__ import annotations

import logging
from typing import Any

from pydantic import BaseModel

logger = logging.getLogger(__name__)


def numeric_floor(field: Any) -> int | None:
    """Lower bound declared on *field*, or ``None`` when it has none."""
    for constraint in field.metadata:
        ge = getattr(constraint, "ge", None)
        if ge is not None:
            return int(ge)
    return None


def coerce_numeric(value: Any) -> int | None:
    """Return *value* as an int, or ``None`` when it is not a whole number."""
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        return int(value) if value.is_integer() else None
    if isinstance(value, str):
        try:
            return int(value.strip())
        except ValueError:
            return None
    return None


def _is_numeric_field(field: Any) -> bool:
    import typing

    annotation = field.annotation
    args = typing.get_args(annotation) or (annotation,)
    return int in args


def apply_numeric_fallback(model_cls: type[BaseModel], data: Any, *, label: str) -> Any:
    """Replace invalid numeric values in *data* with the field defaults."""
    if not isinstance(data, dict):
        return data
    cleaned = dict(data)
    for name, field in model_cls.model_fields.items():
        if name not in cleaned:
            continue
        value = cleaned[name]
        if value is None or not _is_numeric_field(field):
            continue
        number = coerce_numeric(value)
        floor = numeric_floor(field)
        if number is not None and (floor is None or number >= floor):
            cleaned[name] = number
            continue
        default = field.get_default(call_default_factory=True)
        cleaned[name] = default
        logger.warning(
            "Invalid value %r for %s config key %r; falling back to %r.",
            value,
            label,
            name,
            default,
        )
    return cleaned


__all__ = ["apply_numeric_fallback", "coerce_numeric", "numeric_floor"]
