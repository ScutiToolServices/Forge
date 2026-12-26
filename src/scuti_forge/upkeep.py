"""Slow work on a whole sandbox: rebuild, backup and restore, one at a time for each."""

from __future__ import annotations

import asyncio
import logging
import re
import time
from collections.abc import Awaitable, Callable
from contextlib import suppress
from dataclasses import dataclass, replace

from .checks import check_name
from .mounts import check_mount, overlaps
from .runner import Runner
from .types import Backup, Busy, ForgeError, Invalid, Sandbox

logger = logging.getLogger(__name__)
BACKUP_RE = re.compile(r"^[0-9]{8}-[0-9]{6}\.tar\.gz$")
RETRY_SECONDS = 3600.0


@dataclass(frozen=True)
class BackupPlan:
    folder: str = ""   # on the server; empty turns backups off
    hours: int = 0     # 0: only by hand
    keep: int = 7


@dataclass
class Work:
    action: str        # rebuild | backup | restore
    running: bool = True
    error: str = ""


class Upkeep:
    def __init__(self, runner: Runner, lock: asyncio.Lock) -> None:
        self._runner = runner
        self._lock = lock
        self._work: dict[str, Work] = {}
        self._tasks: set[asyncio.Task] = set()
        self._retry_at: dict[str, float] = {}
        self.plan: Callable[[], BackupPlan] = BackupPlan

    def work(self, name: str) -> Work | None:
        return self._work.get(name)

    def check_idle(self, name: str) -> None:
        work = self._work.get(name)
        if work is not None and work.running:
            raise Busy(f"sandbox {name} is busy: {work.action}")

    def forget(self, name: str) -> None:
        self._work.pop(name, None)
        self._retry_at.pop(name, None)

    async def close(self) -> None:
        for task in self._tasks:
            task.cancel()
        await asyncio.gather(*self._tasks, return_exceptions=True)

    def _begin(self, name: str, action: str, run: Callable[[], Awaitable[None]], *, close: bool) -> None:
        self.check_idle(name)
        work = self._work[name] = Work(action)
        if close:
            self._runner.closed[name] = action

        async def follow() -> None:
            try:
                await run()
            except ForgeError as error:
                work.error = str(error)
            except asyncio.CancelledError:
                work.error = "Forge stopped before it was done"
                raise
            except Exception:
                logger.exception("%s of a sandbox failed", action)
                work.error = f"The {action} failed"
            finally:
                work.running = False
                self._runner.closed.pop(name, None)

        task = asyncio.create_task(follow())
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    async def _pause(self, name: str) -> bool:
        """Stop the sandbox; answers whether it ran."""
        running = await self._runner.backend.state(name) == "running"
        if running:
            await self._runner.backend.stop(name)
        return running

    async def _resume(self, name: str) -> None:
        await self._runner.backend.start(name)
        self._runner.touch(name)

    async def rebuild(self, name: str, network: bool | None = None, lan: bool | None = None) -> None:
        """Make the container again from the current image. Files, home and record stay."""
        await self._runner.record(name)
        backend = self._runner.backend

        async def run() -> None:
            record = await self._runner.record(name)
            wanted = replace(
                record,
                network=record.network if network is None else network,
                lan=record.lan if lan is None else lan,
            )
            running = await self._pause(name)
            try:
                await backend.rebuild(wanted)
                async with self._lock:
                    now = await self._runner.record(name)
                    await self._runner.store.update(replace(now, network=wanted.network, lan=wanted.lan))
            finally:
                if running:
                    await self._resume(name)

        self._begin(name, "rebuild", run, close=True)

    def _folder(self, record: Sandbox) -> str:
        folder = self.plan().folder.strip()
        if not folder:
            raise Invalid("Backups are off. Turn them on in Settings")
        folder = check_mount(folder, [folder])
        if record.mount is not None and overlaps(folder, record.mount):
            raise Invalid("The backup folder and the folder of the sandbox must not contain each other")
        return folder

    async def _save(self, record: Sandbox, folder: str, keep: int) -> None:
        now = time.time()
        file = time.strftime("%Y%m%d-%H%M%S", time.gmtime(now)) + ".tar.gz"
        await self._runner.backend.backup(record, folder, file, keep)
        async with self._lock:
            latest = await self._runner.record(record.name)
            await self._runner.store.update(replace(latest, backed_up=now))

    async def backup(self, name: str) -> None:
        record = await self._runner.record(name)
        folder, keep = self._folder(record), self.plan().keep
        self._begin(name, "backup", lambda: self._save(record, folder, keep), close=False)

    async def backups(self, name: str) -> list[Backup]:
        record = await self._runner.record(name)
        found = await self._runner.backend.backups(record.name, self._folder(record))
        return sorted((one for one in found if BACKUP_RE.fullmatch(one.file)), key=lambda one: one.file, reverse=True)

    async def restore(self, name: str, file: str) -> None:
        """Put the files of a backup back. The state before it is saved first."""
        check_name(name)
        if not isinstance(file, str) or BACKUP_RE.fullmatch(file) is None:
            raise Invalid("invalid backup")
        record = await self._runner.record(name)
        folder = self._folder(record)

        async def run() -> None:
            running = await self._pause(name)
            try:
                await self._save(record, folder, keep=0)
                await self._runner.backend.restore(record, folder, file)
            finally:
                if running:
                    await self._resume(name)

        self._begin(name, "restore", run, close=True)

    async def run_due(self) -> None:
        """Start the next scheduled backup, one at a time for the whole server."""
        plan = self.plan()
        if not plan.folder.strip() or plan.hours <= 0 or any(work.running for work in self._work.values()):
            return
        now = time.time()
        for record in await self._runner.store.list_all():
            name = record.name
            if now - record.backed_up < plan.hours * 3600 or now < self._retry_at.get(name, 0):
                continue
            self._retry_at[name] = now + RETRY_SECONDS
            with suppress(Busy):
                try:
                    await self.backup(name)
                except Invalid as error:
                    self._work[name] = Work("backup", running=False, error=str(error))
                    continue
                return
