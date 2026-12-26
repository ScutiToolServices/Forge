"""SQLite persistence for sandbox records, run work off the event loop."""

from __future__ import annotations

import asyncio
import json
import sqlite3
from pathlib import Path

from .types import Exists, Limits, Sandbox

_SCHEMA = """
CREATE TABLE IF NOT EXISTS sandboxes (
    name TEXT PRIMARY KEY,
    owner TEXT NOT NULL,
    created REAL NOT NULL,
    network INTEGER NOT NULL,
    cpus REAL NOT NULL,
    memory_mb INTEGER NOT NULL,
    pids INTEGER NOT NULL,
    idle_minutes INTEGER NOT NULL,
    mount TEXT,
    grants TEXT NOT NULL,
    lan INTEGER NOT NULL DEFAULT 1,
    backed_up REAL NOT NULL DEFAULT 0,
    phone TEXT NOT NULL DEFAULT '[]'
)
"""
# Columns that a data folder of an older version does not have yet.
_ADDED = {"lan": "INTEGER NOT NULL DEFAULT 1", "backed_up": "REAL NOT NULL DEFAULT 0", "phone": "TEXT NOT NULL DEFAULT '[]'"}


def _row_to_sandbox(row: sqlite3.Row) -> Sandbox:
    return Sandbox(
        name=row["name"],
        owner=row["owner"],
        created=float(row["created"]),
        network=bool(row["network"]),
        limits=Limits(
            cpus=float(row["cpus"]),
            memory_mb=int(row["memory_mb"]),
            pids=int(row["pids"]),
        ),
        idle_minutes=int(row["idle_minutes"]),
        mount=row["mount"],
        grants=tuple(json.loads(row["grants"])),
        lan=bool(row["lan"]),
        backed_up=float(row["backed_up"]),
        phone=tuple(json.loads(row["phone"])),
    )


class Store:
    """Sandbox records in SQLite; every call runs in a worker thread."""

    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)
        self._conn: sqlite3.Connection | None = None
        self._lock = asyncio.Lock()

    def _open_sync(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(self.path, check_same_thread=False, timeout=30.0)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA busy_timeout=30000")
        conn.execute(_SCHEMA)
        have = {row["name"] for row in conn.execute("PRAGMA table_info(sandboxes)")}
        for column, kind in _ADDED.items():
            if column not in have:
                conn.execute(f"ALTER TABLE sandboxes ADD COLUMN {column} {kind}")
        conn.commit()
        self._conn = conn

    async def open(self) -> None:
        async with self._lock:
            if self._conn is not None:
                return
            await asyncio.to_thread(self._open_sync)

    async def close(self) -> None:
        async with self._lock:
            conn = self._conn
            self._conn = None
            if conn is not None:
                await asyncio.to_thread(conn.close)

    async def _run(self, fn, *args):
        async with self._lock:
            conn = self._conn
            if conn is None:
                raise RuntimeError("store is not open")
            return await asyncio.to_thread(fn, conn, *args)

    def _list_sync(self, conn: sqlite3.Connection) -> list[Sandbox]:
        rows = conn.execute(
            "SELECT name, owner, created, network, cpus, memory_mb, pids, "
            "idle_minutes, mount, grants, lan, backed_up, phone FROM sandboxes ORDER BY rowid"
        ).fetchall()
        return [_row_to_sandbox(row) for row in rows]

    def _get_sync(self, conn: sqlite3.Connection, name: str) -> Sandbox | None:
        row = conn.execute(
            "SELECT name, owner, created, network, cpus, memory_mb, pids, "
            "idle_minutes, mount, grants, lan, backed_up, phone FROM sandboxes WHERE name = ?",
            (name,),
        ).fetchone()
        return None if row is None else _row_to_sandbox(row)

    def _add_sync(self, conn: sqlite3.Connection, sandbox: Sandbox) -> None:
        try:
            conn.execute(
                "INSERT INTO sandboxes (name, owner, created, network, cpus, memory_mb, "
                "pids, idle_minutes, mount, grants, lan, backed_up, phone) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    sandbox.name,
                    sandbox.owner,
                    sandbox.created,
                    int(sandbox.network),
                    sandbox.limits.cpus,
                    sandbox.limits.memory_mb,
                    sandbox.limits.pids,
                    sandbox.idle_minutes,
                    sandbox.mount,
                    json.dumps(list(sandbox.grants)),
                    int(sandbox.lan),
                    sandbox.backed_up,
                    json.dumps(list(sandbox.phone)),
                ),
            )
            conn.commit()
        except sqlite3.IntegrityError as exc:
            conn.rollback()
            raise Exists(f"sandbox {sandbox.name} already exists") from exc

    def _update_sync(self, conn: sqlite3.Connection, sandbox: Sandbox) -> None:
        cursor = conn.execute(
            "UPDATE sandboxes SET owner = ?, network = ?, cpus = ?, memory_mb = ?, pids = ?, "
            "idle_minutes = ?, grants = ?, lan = ?, backed_up = ?, phone = ? WHERE name = ?",
            (
                sandbox.owner,
                int(sandbox.network),
                sandbox.limits.cpus,
                sandbox.limits.memory_mb,
                sandbox.limits.pids,
                sandbox.idle_minutes,
                json.dumps(list(sandbox.grants)),
                int(sandbox.lan),
                sandbox.backed_up,
                json.dumps(list(sandbox.phone)),
                sandbox.name,
            ),
        )
        conn.commit()
        if cursor.rowcount == 0:
            raise KeyError(sandbox.name)

    def _delete_sync(self, conn: sqlite3.Connection, name: str) -> bool:
        cursor = conn.execute("DELETE FROM sandboxes WHERE name = ?", (name,))
        conn.commit()
        return cursor.rowcount > 0

    async def list_all(self) -> list[Sandbox]:
        return await self._run(self._list_sync)

    async def get(self, name: str) -> Sandbox | None:
        return await self._run(self._get_sync, name)

    async def add(self, sandbox: Sandbox) -> None:
        await self._run(self._add_sync, sandbox)

    async def update(self, sandbox: Sandbox) -> None:
        await self._run(self._update_sync, sandbox)

    async def delete(self, name: str) -> bool:
        return await self._run(self._delete_sync, name)
