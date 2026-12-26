"""Starts a sandbox on demand and keeps track of who uses it."""

from __future__ import annotations

import time
from contextlib import asynccontextmanager

from .backend import Backend
from .checks import check_name
from .store import Store
from .types import Busy, ExecResult, NotFound, Sandbox


class Runner:
    def __init__(self, backend: Backend, store: Store) -> None:
        self.backend = backend
        self.store = store
        self.last_active: dict[str, float] = {}
        self.holds: dict[str, int] = {}
        # Sandboxes that must stay stopped: name -> what is being done to them.
        self.closed: dict[str, str] = {}

    def touch(self, name: str) -> None:
        self.last_active[name] = time.time()

    def forget(self, name: str) -> None:
        self.last_active.pop(name, None)
        self.holds.pop(name, None)

    async def record(self, name: str) -> Sandbox:
        check_name(name)
        record = await self.store.get(name)
        if record is None:
            raise NotFound(f"sandbox {name} not found")
        return record

    def check_open(self, name: str) -> None:
        if (action := self.closed.get(name)) is not None:
            raise Busy(f"sandbox {name} is busy: {action}")

    async def ensure_started(self, name: str) -> Sandbox:
        record = await self.record(name)
        self.check_open(name)
        state = await self.backend.state(name)
        if state == "running":
            self.touch(name)
            return record
        if state != "stopped":
            raise NotFound(f"sandbox {name} is missing")
        self.check_open(name)
        await self.backend.start(name)
        self.touch(name)
        return record

    async def exec_py(
        self,
        name: str,
        script: str,
        *args: str,
        stdin: bytes = b"",
        timeout: float = 60.0,
    ) -> ExecResult:
        return await self.backend.exec(
            name,
            ["python3", "-I", "-c", script, *args],
            stdin=stdin,
            timeout=timeout,
        )

    @asynccontextmanager
    async def hold(self, name: str):
        await self.record(name)
        self.holds[name] = self.holds.get(name, 0) + 1
        self.touch(name)
        try:
            yield
        finally:
            count = self.holds.get(name, 0) - 1
            if count > 0:
                self.holds[name] = count
            else:
                self.holds.pop(name, None)
            if name in self.last_active:
                self.touch(name)
