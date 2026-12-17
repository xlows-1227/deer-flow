from __future__ import annotations

import json
from collections.abc import Mapping
from datetime import UTC, datetime
from typing import Any
from uuid import uuid4

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from deerflow.persistence.user_model.model import UserModelRow


def _now() -> datetime:
    return datetime.now(UTC)


def _normalize_efforts(value: Any) -> list[str] | None:
    if value is None:
        return None
    if isinstance(value, str):
        text = value.strip()
        if not text:
            return None
        try:
            parsed: Any = json.loads(text)
        except (TypeError, ValueError):
            parsed = text.split(",")
    else:
        parsed = value
    if isinstance(parsed, str):
        parsed = [parsed]
    if not isinstance(parsed, (list, tuple)):
        return None
    normalized: list[str] = []
    seen: set[str] = set()
    for item in parsed:
        label = str(item).strip().lower()
        if label and label not in seen:
            seen.add(label)
            normalized.append(label)
    return normalized or None


def _encode_supported_efforts(value: Any) -> str | None:
    normalized = _normalize_efforts(value)
    if normalized is None:
        return None
    return json.dumps(normalized)


def _decode_supported_efforts(value: Any) -> list[str] | None:
    return _normalize_efforts(value)


def _row_to_dict(row: UserModelRow) -> dict[str, Any]:
    return {
        "id": row.id,
        "user_id": row.user_id,
        "name": row.name,
        "display_name": row.display_name,
        "provider": row.provider,
        "model": row.model,
        "base_url": row.base_url,
        "api_key_ref": row.api_key_ref,
        "api_key_last_four": row.api_key_last_four,
        "enabled": row.enabled,
        "supports_thinking": row.supports_thinking,
        "supports_reasoning_effort": row.supports_reasoning_effort,
        "supports_vision": row.supports_vision,
        "supported_reasoning_efforts": _decode_supported_efforts(row.supported_reasoning_efforts),
        "thinking_protocol": row.thinking_protocol,
        "created_at": row.created_at,
        "updated_at": row.updated_at,
    }


class UserModelRepository:
    def __init__(self, session_factory: async_sessionmaker[AsyncSession]) -> None:
        self._sf = session_factory

    async def _ensure_name_available(self, user_id: str, name: str, *, exclude_id: str | None = None) -> None:
        stmt = select(UserModelRow).where(
            UserModelRow.user_id == user_id,
            UserModelRow.name == name,
            UserModelRow.deleted_at.is_(None),
        )
        async with self._sf() as session:
            rows = (await session.execute(stmt)).scalars().all()
        if any(row.id != exclude_id for row in rows):
            raise ValueError(f"Model name already exists: {name}")

    async def create(self, values: Mapping[str, Any]) -> dict[str, Any]:
        user_id = str(values["user_id"])
        name = str(values["name"])
        await self._ensure_name_available(user_id, name)
        row = UserModelRow(
            id=str(values.get("id") or f"umodel_{uuid4().hex}"),
            user_id=user_id,
            name=name,
            display_name=values.get("display_name"),
            provider=str(values["provider"]),
            model=str(values["model"]),
            base_url=values.get("base_url"),
            api_key_ref=values.get("api_key_ref"),
            api_key_last_four=values.get("api_key_last_four"),
            enabled=bool(values.get("enabled", True)),
            supports_thinking=bool(values.get("supports_thinking", False)),
            supports_reasoning_effort=bool(values.get("supports_reasoning_effort", False)),
            supports_vision=bool(values.get("supports_vision", False)),
            supported_reasoning_efforts=_encode_supported_efforts(values.get("supported_reasoning_efforts")),
            thinking_protocol=str(values.get("thinking_protocol") or "none"),
        )
        async with self._sf() as session:
            session.add(row)
            await session.commit()
            await session.refresh(row)
            return _row_to_dict(row)

    async def get(self, model_id: str, *, user_id: str) -> dict[str, Any] | None:
        async with self._sf() as session:
            row = await session.get(UserModelRow, model_id)
            if row is None or row.deleted_at is not None or row.user_id != user_id:
                return None
            return _row_to_dict(row)

    async def list_for_user(self, user_id: str, *, include_disabled: bool = True) -> list[dict[str, Any]]:
        stmt = select(UserModelRow).where(UserModelRow.user_id == user_id, UserModelRow.deleted_at.is_(None))
        if not include_disabled:
            stmt = stmt.where(UserModelRow.enabled.is_(True))
        stmt = stmt.order_by(UserModelRow.created_at.desc())
        async with self._sf() as session:
            rows = (await session.execute(stmt)).scalars().all()
            return [_row_to_dict(row) for row in rows]

    async def update(self, model_id: str, values: Mapping[str, Any], *, user_id: str) -> dict[str, Any] | None:
        async with self._sf() as session:
            row = await session.get(UserModelRow, model_id)
            if row is None or row.deleted_at is not None or row.user_id != user_id:
                return None
            if "name" in values and values["name"] != row.name:
                await self._ensure_name_available(user_id, str(values["name"]), exclude_id=model_id)
                row.name = str(values["name"])
            if "supported_reasoning_efforts" in values:
                row.supported_reasoning_efforts = _encode_supported_efforts(values["supported_reasoning_efforts"])
            for field in (
                "display_name",
                "provider",
                "model",
                "base_url",
                "api_key_ref",
                "api_key_last_four",
                "enabled",
                "supports_thinking",
                "supports_reasoning_effort",
                "supports_vision",
                "thinking_protocol",
            ):
                if field in values:
                    setattr(row, field, values[field])
            row.updated_at = _now()
            await session.commit()
            await session.refresh(row)
            return _row_to_dict(row)

    async def delete(self, model_id: str, *, user_id: str) -> bool:
        async with self._sf() as session:
            row = await session.get(UserModelRow, model_id)
            if row is None or row.deleted_at is not None or row.user_id != user_id:
                return False
            row.deleted_at = _now()
            row.updated_at = _now()
            await session.commit()
            return True
