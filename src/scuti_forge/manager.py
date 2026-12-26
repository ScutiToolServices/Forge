"""Sandbox manager: records, lifecycle and idle stopping. Jobs, files and upkeep have their own parts."""

from __future__ import annotations

import asyncio
import logging
import time
from contextlib import suppress
from dataclasses import replace
from pathlib import Path
from typing import Any, AsyncContextManager, Sequence

from .backend import Backend, Stream
from .checks import check_idle_minutes, check_limits, check_name, check_owner
from .files import SandboxFiles
from .jobs import SandboxJobs
from .mounts import check_mount
from .phone import Phone
from .runner import Runner
from .store import Store
from .types import Exists, Invalid, JobStatus, LimitReached, Limits, NotFound, Sandbox
from .upkeep import Upkeep
from .watch import SandboxWatch

logger = logging.getLogger(__name__)
REAPER_INTERVAL = 30.0


class Forge:
    def __init__(
        self,
        backend: Backend | None = None,
        data_dir: str | Path = ".data",
        max_sandboxes: int = 10,
        mount_roots: Sequence[str] = (),
    ) -> None:
        if backend is None:
            from .docker_backend import DockerBackend

            backend = DockerBackend()
        self.backend = backend
        self.data_dir = Path(data_dir)
        self.max_sandboxes = max_sandboxes
        self.mount_roots = mount_roots
        self._store = Store(self.data_dir / "forge.db")
        self._lock = asyncio.Lock()
        self._open_lock = asyncio.Lock()
        self._runner = Runner(backend, self._store)
        self._jobs = SandboxJobs(self._runner)
        self._files = SandboxFiles(self._runner)
        self._watch = SandboxWatch(self._runner)
        self.upkeep = Upkeep(self._runner, self._lock)
        self.phone = Phone(self._runner, self._jobs, self._lock)
        self._reaper_task: asyncio.Task | None = None
        self._opened = False

    async def open(self) -> None:
        async with self._open_lock:
            if self._opened:
                return
            await self._store.open()
            now = time.time()
            for record in await self._store.list_all():
                self._runner.last_active.setdefault(record.name, now)
            self._opened = True
            self._reaper_task = asyncio.create_task(self._reaper_loop())

    async def close(self) -> None:
        self._opened = False
        if self._reaper_task is not None:
            self._reaper_task.cancel()
            with suppress(asyncio.CancelledError):
                await self._reaper_task
            self._reaper_task = None
        await self.upkeep.close()
        try:
            await self._store.close()
        finally:
            await self.backend.close()

    async def _with_state(self, record: Sandbox) -> Sandbox:
        state = await self.backend.state(record.name)
        return replace(record, state=state)

    async def create(
        self,
        name: str,
        owner: str,
        network: bool = True,
        limits: Limits | None = None,
        idle_minutes: int = 30,
        mount: str | None = None,
        lan: bool = True,
    ) -> Sandbox:
        check_name(name)
        owner = check_owner(owner)
        if not isinstance(network, bool) or not isinstance(lan, bool):
            raise Invalid("invalid network setting")
        limits = check_limits(limits)
        idle_minutes = check_idle_minutes(idle_minutes)
        mount_path = None if mount is None else check_mount(mount, self.mount_roots)
        async with self._lock:
            records = await self._store.list_all()
            if any(record.name == name for record in records):
                raise Exists(f"sandbox {name} already exists")
            if len(records) >= self.max_sandboxes:
                raise LimitReached("maximum number of sandboxes reached")
            sandbox = Sandbox(
                name=name,
                owner=owner,
                created=time.time(),
                network=network,
                limits=limits,
                idle_minutes=idle_minutes,
                mount=mount_path,
                lan=lan,
            )
            await self.backend.create(sandbox)
            try:
                await self._store.add(sandbox)
            except BaseException:
                with suppress(Exception):
                    await self.backend.delete(name)
                raise
            self._runner.touch(name)
            return sandbox

    async def get(self, name: str) -> Sandbox:
        return await self._with_state(await self._runner.record(name))

    async def list(self) -> list[Sandbox]:
        records = await self._store.list_all()
        return [*await asyncio.gather(*(self._with_state(record) for record in records))]

    async def update(
        self,
        name: str,
        *,
        idle_minutes: int | None = None,
        owner: str | None = None,
        grants: tuple[str, ...] | None = None,
        limits: Limits | None = None,
        network: bool | None = None,
        lan: bool | None = None,
    ) -> Sandbox:
        """Another network needs a new container: that part goes on as a rebuild."""
        check_name(name)
        changes: dict[str, Any] = {}
        if idle_minutes is not None:
            changes["idle_minutes"] = check_idle_minutes(idle_minutes)
        if owner is not None:
            changes["owner"] = check_owner(owner)
        if grants is not None:
            changes["grants"] = _check_grants(grants)
        if limits is not None:
            changes["limits"] = check_limits(limits)
        if any(value is not None and not isinstance(value, bool) for value in (network, lan)):
            raise Invalid("invalid network setting")
        async with self._lock:
            record = await self._runner.record(name)
            updated = replace(record, **changes)
            moves = (network is not None and network != record.network) or (lan is not None and lan != record.lan)
            resized = updated.limits != record.limits
            if moves or resized:
                self.upkeep.check_idle(name)
            if resized:
                await self.backend.set_limits(name, updated.limits)
            await self._store.update(updated)
        self._runner.touch(name)
        if moves:
            await self.upkeep.rebuild(name, network, lan)
        return await self._with_state(updated)

    async def start(self, name: str) -> None:
        await self._runner.record(name)
        self._runner.check_open(name)
        await self.backend.start(name)
        self.phone.retry_now(name)
        self._runner.touch(name)

    async def restart(self, name: str) -> None:
        await self.stop(name)
        await self.start(name)

    async def stop(self, name: str) -> None:
        await self._runner.record(name)
        self._runner.check_open(name)
        await self.backend.stop(name)

    async def delete(self, name: str) -> None:
        check_name(name)
        async with self._lock:
            await self._runner.record(name)
            self.upkeep.check_idle(name)
            with suppress(NotFound):
                await self.backend.delete(name)
            await self._store.delete(name)
            self._runner.forget(name)
            self.upkeep.forget(name)
            self._watch.forget(name)

    async def look(self, name: str) -> dict[str, Any]:
        """Live use, disk use and whether a rebuild would change something."""
        await self._runner.record(name)
        return await self._watch.look(name)

    async def run(self, name: str, command: str, timeout: float = 60, cwd: str = "/workspace") -> JobStatus:
        return await self._jobs.run(name, command, timeout, cwd)

    async def job(self, name: str, job: str, offset: int = 0) -> JobStatus:
        return await self._jobs.job(name, job, offset)

    async def kill(self, name: str, job: str) -> None:
        await self._jobs.kill(name, job)

    async def read_file(self, name: str, path: str, offset: int = 0, limit: int = 100_000) -> bytes:
        return await self._files.read_file(name, path, offset, limit)

    async def write_file(self, name: str, path: str, data: bytes) -> None:
        await self._files.write_file(name, path, data)

    async def list_files(self, name: str, path: str = ".") -> list[dict]:
        return await self._files.list_files(name, path)

    async def upload_zip(self, name: str, data: bytes, dest: str = ".") -> int:
        return await self._files.upload_zip(name, data, dest)

    async def download_zip(self, name: str, path: str = ".") -> bytes:
        return await self._files.download_zip(name, path)

    async def open_stream(self, name: str, argv: list[str], tty: bool = False) -> Stream:
        check_name(name)
        if not isinstance(argv, (list, tuple)) or not argv or not all(isinstance(arg, str) for arg in argv):
            raise Invalid("invalid argv")
        if not isinstance(tty, bool):
            raise Invalid("invalid tty setting")
        await self._runner.ensure_started(name)
        return await self.backend.open_stream(name, list(argv), tty=tty)

    async def connect(self, name: str, port: int) -> Stream:
        check_name(name)
        if isinstance(port, bool) or not isinstance(port, int) or not 1 <= port <= 65535:
            raise Invalid("invalid port")
        await self._runner.ensure_started(name)
        return await self.backend.open_stream(
            name,
            ["/bin/sh", "-c", 'exec socat - "TCP:127.0.0.1:$1" 2>/dev/null', "forge-connect", str(port)],
            tty=False,
        )

    def hold(self, name: str) -> AsyncContextManager[None]:
        check_name(name)
        return self._runner.hold(name)

    async def _reap_once(self) -> None:
        records = await self._store.list_all()
        now = time.time()
        for record in records:
            if record.idle_minutes <= 0:
                continue
            last = self._runner.last_active.get(record.name)
            if last is None:
                self._runner.last_active[record.name] = now
                continue
            if now - last < record.idle_minutes * 60:
                continue
            if self._runner.holds.get(record.name, 0) > 0 or record.name in self._runner.closed:
                continue
            try:
                state = await self.backend.state(record.name)
                if state != "running":
                    continue
                if await self._jobs.has_unfinished(record.name):
                    self._runner.last_active[record.name] = now
                    continue
                await self.backend.stop(record.name)
            except Exception:
                continue

    async def _reaper_loop(self) -> None:
        while True:
            await asyncio.sleep(REAPER_INTERVAL)
            for step in (self._reap_once, self.upkeep.run_due, self.phone.run_due):
                try:
                    await step()
                except Exception:
                    logger.exception("Sandbox upkeep failed")


def _check_grants(grants: Any) -> tuple[str, ...]:
    if not isinstance(grants, (list, tuple)) or not all(isinstance(grant, str) and grant for grant in grants):
        raise Invalid("invalid grants")
    return tuple(dict.fromkeys(grants))
