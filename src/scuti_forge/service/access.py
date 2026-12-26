"""Sandbox access checks and the SSH public-key store."""
from __future__ import annotations

import asyncio
import secrets
import sqlite3
import time
from contextlib import closing
from pathlib import Path
from typing import Any, Callable, TypeVar

from scuti_forge.types import Invalid, Sandbox

_T = TypeVar("_T")

_SCHEMA = """
CREATE TABLE IF NOT EXISTS keys (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    public_key TEXT NOT NULL,
    key_type TEXT NOT NULL,
    key_data TEXT NOT NULL,
    owner TEXT NOT NULL,
    created REAL NOT NULL
)
"""


def can_use(owner: str, sandbox: Sandbox) -> bool:
    """The admin may use every sandbox; others need ownership or a grant."""
    return owner == "admin" or sandbox.owner == owner or owner in sandbox.grants


def can_manage(owner: str, sandbox: Sandbox) -> bool:
    """A grant lets a token use a sandbox, not delete it."""
    return owner == "admin" or sandbox.owner == owner


def _check_text(value: Any, label: str, limit: int) -> str:
    if not isinstance(value, str):
        raise Invalid(f"invalid {label}")
    value = value.strip()
    if not value or len(value) > limit or any(ord(char) < 32 for char in value):
        raise Invalid(f"invalid {label}")
    return value


def _parse_public_key(public_key: Any) -> tuple[str, str, str] | None:
    """Return (type, key data, cleaned line). The comment is ignored for matching."""
    if not isinstance(public_key, str):
        return None
    text = public_key.strip()
    if not text or "\x00" in text or "\n" in text or "\r" in text:
        return None
    parts = text.split()
    if len(parts) < 2:
        return None
    key_type, key_data = parts[0], parts[1]
    if len(key_type) > 64 or len(key_data) > 16384:
        return None
    if any(not 32 <= ord(char) < 127 for char in key_type + key_data):
        return None
    return key_type, key_data, " ".join(parts)


def _row(row: sqlite3.Row) -> dict[str, Any]:
    return {
        "id": row["id"],
        "name": row["name"],
        "public_key": row["public_key"],
        "owner": row["owner"],
        "created": float(row["created"]),
    }


class KeyStore:
    """SSH public keys in SQLite in the data folder; every call runs in a worker thread."""

    def __init__(self, data_dir: Path) -> None:
        self._path = Path(data_dir) / "keys.db"
        self._lock = asyncio.Lock()

    def _run_sync(self, fn: Callable[..., _T], *args: Any) -> _T:
        self._path.parent.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(self._path, timeout=10.0)) as db:
            db.row_factory = sqlite3.Row
            db.execute(_SCHEMA)
            result = fn(db, *args)
            db.commit()
            return result

    async def _run(self, fn: Callable[..., _T], *args: Any) -> _T:
        async with self._lock:
            return await asyncio.to_thread(self._run_sync, fn, *args)

    async def list(self) -> list[dict[str, Any]]:
        def run(db: sqlite3.Connection) -> list[dict[str, Any]]:
            rows = db.execute(
                "SELECT id, name, public_key, owner, created FROM keys ORDER BY rowid"
            ).fetchall()
            return [_row(row) for row in rows]

        return await self._run(run)

    async def add(self, name: str, public_key: str, owner: str) -> dict[str, Any]:
        clean_name = _check_text(name, "name", 128)
        clean_owner = _check_text(owner, "owner", 128)
        parsed = _parse_public_key(public_key)
        if parsed is None:
            raise Invalid("invalid public key")
        key_type, key_data, cleaned_key = parsed
        row = {
            "id": secrets.token_hex(8),
            "name": clean_name,
            "public_key": cleaned_key,
            "owner": clean_owner,
            "created": time.time(),
        }

        def run(db: sqlite3.Connection) -> None:
            db.execute(
                "INSERT INTO keys (id, name, public_key, key_type, key_data, owner, created) "
                "VALUES (?, ?, ?, ?, ?, ?, ?)",
                (row["id"], row["name"], row["public_key"], key_type, key_data, row["owner"], row["created"]),
            )

        await self._run(run)
        return dict(row)

    async def delete(self, key_id: str) -> bool:
        if not isinstance(key_id, str) or not key_id:
            return False

        def run(db: sqlite3.Connection) -> bool:
            cursor = db.execute("DELETE FROM keys WHERE id = ?", (key_id,))
            return cursor.rowcount > 0

        return await self._run(run)

    async def find(self, public_key: str) -> dict[str, Any] | None:
        parsed = _parse_public_key(public_key)
        if parsed is None:
            return None
        key_type, key_data, _ = parsed

        def run(db: sqlite3.Connection) -> dict[str, Any] | None:
            row = db.execute(
                "SELECT id, name, public_key, owner, created FROM keys WHERE key_type = ? AND key_data = ? LIMIT 1",
                (key_type, key_data),
            ).fetchone()
            return None if row is None else _row(row)

        return await self._run(run)
