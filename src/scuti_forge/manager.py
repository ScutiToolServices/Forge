"""Sandbox manager: persistence, lifecycle, jobs, files and idle stopping."""

from __future__ import annotations

import asyncio
import io
import json
import math
import posixpath
import re
import secrets
import stat
import tarfile
import time
import zipfile
from contextlib import asynccontextmanager, suppress
from dataclasses import replace
from pathlib import Path
from typing import AsyncContextManager, Sequence

from .backend import Backend, Stream
from .mounts import check_mount
from .store import Store
from .types import (
    NAME_RE,
    BackendDown,
    ExecResult,
    Exists,
    ForgeError,
    Invalid,
    JobStatus,
    LimitReached,
    Limits,
    NotFound,
    Sandbox,
)

JOB_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$")
JOB_POLL_INTERVAL = 0.05
MAX_JOB_TIMEOUT = 600.0
MAX_JOB_OUTPUT = 100_000
MAX_ZIP_BYTES = 200 * 1024 * 1024
REAPER_INTERVAL = 30.0

_SKIP_ZIP_PARTS = frozenset({".secrets", "secrets", "node_modules", ".venv"})
_DRIVE_PREFIX = re.compile(r"^[A-Za-z]:")

_LAUNCH_SCRIPT = r'''
set -u
job="$1"
cwd="$2"
cmd="$3"
case "$job" in
  ''|*[!A-Za-z0-9_-]*) exit 1 ;;
esac
dir="/tmp/forge/jobs/$job"
mkdir -p -- "$dir" || exit 1
: > "$dir/log" || exit 1
rm -f -- "$dir/exit" "$dir/exit.tmp" "$dir/pid" "$dir/pid.tmp" || exit 1
case "$cwd" in
  /*) ;;
  *) cwd="/workspace/$cwd" ;;
esac
setsid /bin/sh -c '
jobdir="$1"
cwd="$2"
cmd="$3"
printf "%s\n" "$$" > "$jobdir/pid.tmp" && mv -f -- "$jobdir/pid.tmp" "$jobdir/pid"
if cd -- "$cwd"; then
  /bin/sh -c "$cmd"
  ec=$?
else
  ec=126
fi
printf "%s\n" "$ec" > "$jobdir/exit.tmp"
mv -f -- "$jobdir/exit.tmp" "$jobdir/exit"
' forge-job "$dir" "$cwd" "$cmd" </dev/null >>"$dir/log" 2>&1 &
exit 0
'''

_ALIVE_SCRIPT = r'''
import os

def alive(jobdir):
    try:
        with open(os.path.join(jobdir, "pid"), encoding="ascii") as handle:
            pid = int(handle.read().strip())
    except (OSError, ValueError):
        return True  # not written yet: the job is still launching
    try:
        with open("/proc/%d/cmdline" % pid, "rb") as handle:
            return os.fsencode(jobdir) in handle.read()  # a restart reuses PIDs, so match the job folder
    except OSError:
        return False
'''

_JOB_SCRIPT = _ALIVE_SCRIPT + r'''
import os
import sys

root = "/tmp/forge/jobs"
job = sys.argv[1]
offset = int(sys.argv[2])
if not job or job in (".", "..") or "/" in job or "\\" in job or "\x00" in job:
    sys.exit(3)
jobdir = os.path.join(root, job)
if not os.path.isdir(jobdir):
    sys.exit(3)
exit_path = os.path.join(jobdir, "exit")
log_path = os.path.join(jobdir, "log")
def exit_code():
    try:
        with open(exit_path, "r", encoding="ascii") as handle:
            return int(handle.read().strip())
    except (FileNotFoundError, ValueError):
        return None
    except OSError:
        sys.exit(1)
code = exit_code()
if code is None and not alive(jobdir):
    code = exit_code()  # it may have finished between the two checks
    if code is None:
        code = 137
done = code is not None
try:
    size = os.path.getsize(log_path)
except FileNotFoundError:
    size = 0
except OSError:
    sys.exit(1)
if offset < 0:
    offset = 0
if offset > size:
    offset = size
data = b""
if size > offset:
    try:
        with open(log_path, "rb") as handle:
            handle.seek(offset)
            data = handle.read(min(100000, size - offset))
    except OSError:
        sys.exit(1)
next_offset = offset + len(data)
header = ("%d %s %d\n" % (1 if done else 0, str(code) if done else "-", next_offset)).encode("ascii")
sys.stdout.buffer.write(header + data)
'''

_KILL_SCRIPT = _ALIVE_SCRIPT + r'''
import os
import signal
import sys
import time

root = "/tmp/forge/jobs"
job = sys.argv[1]
if not job or job in (".", "..") or "/" in job or "\\" in job or "\x00" in job:
    sys.exit(3)
jobdir = os.path.join(root, job)
if not os.path.isdir(jobdir):
    sys.exit(3)
exit_path = os.path.join(jobdir, "exit")
pid_path = os.path.join(jobdir, "pid")
if os.path.exists(exit_path):
    sys.exit(0)
pid = None
deadline = time.monotonic() + 2.5
while time.monotonic() < deadline:
    if os.path.exists(exit_path):
        sys.exit(0)
    try:
        with open(pid_path, "r", encoding="ascii") as handle:
            value = int(handle.read().strip())
        if value > 1:
            pid = value
            break
    except (FileNotFoundError, ValueError, OSError):
        pass
    time.sleep(0.05)
if pid is not None and alive(jobdir):
    try:
        os.killpg(pid, signal.SIGTERM)
    except ProcessLookupError:
        pass
    except PermissionError:
        sys.exit(1)
    deadline = time.monotonic() + 3.0
    alive = True
    while time.monotonic() < deadline:
        try:
            os.killpg(pid, 0)
        except (ProcessLookupError, PermissionError):
            alive = False
            break
        time.sleep(0.05)
    if alive:
        try:
            os.killpg(pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        except PermissionError:
            sys.exit(1)
if not os.path.exists(exit_path):
    try:
        tmp = exit_path + ".kill.tmp"
        with open(tmp, "w", encoding="ascii") as handle:
            handle.write("143\n")
        os.replace(tmp, exit_path)
    except OSError:
        pass
sys.exit(0)
'''

_SCAN_JOBS_SCRIPT = _ALIVE_SCRIPT + r'''
import os
import sys

root = sys.argv[1]
try:
    entries = list(os.scandir(root))
except FileNotFoundError:
    sys.exit(0)
except OSError:
    sys.exit(1)
for entry in entries:
    try:
        if entry.is_dir(follow_symlinks=False) and not os.path.exists(os.path.join(entry.path, "exit")) and alive(entry.path):
            sys.exit(3)
    except OSError:
        sys.exit(1)
sys.exit(0)
'''

_READ_SCRIPT = r'''
import errno
import os
import stat
import sys

root = os.path.realpath("/workspace")
path = sys.argv[1]
offset = int(sys.argv[2])
limit = int(sys.argv[3])
try:
    real = os.path.realpath(path)
    if os.path.commonpath([root, real]) != root:
        raise ValueError
except (ValueError, OSError):
    sys.exit(2)
try:
    info = os.stat(real)
    if not stat.S_ISREG(info.st_mode):
        sys.exit(2)
    with open(real, "rb") as handle:
        handle.seek(offset)
        data = handle.read(limit)
except OSError as exc:
    sys.exit(3 if exc.errno in (errno.ENOENT, errno.ENOTDIR) else 1)
sys.stdout.buffer.write(data)
'''

_WRITE_SCRIPT = r'''
import os
import stat
import sys

root = os.path.realpath("/workspace")
path = sys.argv[1]
try:
    real = os.path.realpath(path)
    if os.path.commonpath([root, real]) != root:
        raise ValueError
except (ValueError, OSError):
    sys.exit(2)
try:
    info = os.lstat(real)
    if not stat.S_ISREG(info.st_mode):
        sys.exit(2)
except FileNotFoundError:
    pass
except OSError:
    sys.exit(1)
data = sys.stdin.buffer.read(int(sys.argv[2]))
try:
    parent = os.path.dirname(real)
    os.makedirs(parent, exist_ok=True)
    if os.path.realpath(path) != real:
        sys.exit(2)
    with open(real, "wb") as handle:
        handle.write(data)
except OSError:
    sys.exit(1)
'''

_LIST_SCRIPT = r'''
import errno
import json
import os
import stat
import sys

root = os.path.realpath("/workspace")
path = sys.argv[1]
try:
    real = os.path.realpath(path)
    if os.path.commonpath([root, real]) != root:
        raise ValueError
except (ValueError, OSError):
    sys.exit(2)
try:
    info = os.stat(real)
except OSError as exc:
    sys.exit(3 if exc.errno in (errno.ENOENT, errno.ENOTDIR) else 1)
if not stat.S_ISDIR(info.st_mode):
    sys.exit(2)
try:
    entries = list(os.scandir(real))
except OSError:
    sys.exit(1)
out = []
for entry in sorted(entries, key=lambda item: item.name):
    try:
        info = entry.stat(follow_symlinks=False)
    except OSError:
        continue
    out.append({"name": entry.name, "dir": entry.is_dir(follow_symlinks=False), "size": int(info.st_size)})
sys.stdout.write(json.dumps(out, ensure_ascii=True))
'''

_RESOLVE_SCRIPT = r'''
import os
import sys

root = os.path.realpath("/workspace")
path = sys.argv[1]
try:
    real = os.path.realpath(path)
    if os.path.commonpath([root, real]) != root:
        sys.exit(2)
    if not os.path.exists(real):
        sys.exit(3)
except (ValueError, OSError):
    sys.exit(2)
sys.stdout.write(real)
'''

_PREPARE_DIR_SCRIPT = r'''
import os
import sys

root = os.path.realpath("/workspace")
path = sys.argv[1]
try:
    real = os.path.realpath(path)
    if os.path.commonpath([root, real]) != root:
        sys.exit(2)
    if os.path.exists(real):
        if not os.path.isdir(real):
            sys.exit(2)
    else:
        os.makedirs(real, exist_ok=True)
    final = os.path.realpath(path)
    if os.path.commonpath([root, final]) != root:
        sys.exit(2)
except ValueError:
    sys.exit(2)
except OSError:
    sys.exit(1)
sys.stdout.write(final)
'''

_CHECK_EXTRACT_SCRIPT = r'''
import json
import os
import stat
import sys

root = os.path.realpath("/workspace")
dest = sys.argv[1]
try:
    if os.path.commonpath([root, os.path.realpath(dest)]) != root:
        sys.exit(2)
    names = json.loads(sys.stdin.buffer.read(int(sys.argv[2])))
except (ValueError, OSError):
    sys.exit(2)
if not isinstance(names, list):
    sys.exit(2)
for name in names:
    if not isinstance(name, str) or not name:
        sys.exit(2)
    parts = name.split("/")
    if any(part in ("", ".", "..") for part in parts):
        sys.exit(2)
    cur = dest
    for part in parts:
        cur = os.path.join(cur, part)
        try:
            info = os.lstat(cur)
        except FileNotFoundError:
            break
        except OSError:
            sys.exit(2)
        if stat.S_ISLNK(info.st_mode):
            real = os.path.realpath(cur)
            if os.path.commonpath([root, real]) != root:
                sys.exit(2)
sys.exit(0)
'''


def _check_name(name: str) -> None:
    if not isinstance(name, str) or re.fullmatch(NAME_RE, name) is None:
        raise Invalid("invalid sandbox name")


def _check_owner(owner: str) -> str:
    if not isinstance(owner, str) or not owner or "\x00" in owner:
        raise Invalid("invalid owner")
    return owner


def _check_idle_minutes(value: int) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise Invalid("invalid idle_minutes")
    return value


def _check_limits(limits: Limits | None) -> Limits:
    if limits is None:
        return Limits()
    if not isinstance(limits, Limits):
        raise Invalid("invalid limits")
    cpus = limits.cpus
    if (
        isinstance(cpus, bool)
        or not isinstance(cpus, (int, float))
        or not math.isfinite(cpus)
        or cpus <= 0
    ):
        raise Invalid("invalid limits")
    if isinstance(limits.memory_mb, bool) or not isinstance(limits.memory_mb, int) or limits.memory_mb <= 0:
        raise Invalid("invalid limits")
    if isinstance(limits.pids, bool) or not isinstance(limits.pids, int) or limits.pids <= 0:
        raise Invalid("invalid limits")
    return Limits(cpus=float(cpus), memory_mb=int(limits.memory_mb), pids=int(limits.pids))


def _check_timeout(timeout: float) -> float:
    if (
        isinstance(timeout, bool)
        or not isinstance(timeout, (int, float))
        or not math.isfinite(timeout)
        or timeout < 0
        or timeout > MAX_JOB_TIMEOUT
    ):
        raise Invalid("invalid timeout")
    return float(timeout)


def _check_offset(offset: int) -> int:
    if isinstance(offset, bool) or not isinstance(offset, int) or offset < 0:
        raise Invalid("invalid offset")
    return offset


def _check_limit(limit: int) -> int:
    if isinstance(limit, bool) or not isinstance(limit, int) or limit < 0:
        raise Invalid("invalid limit")
    return limit


def _check_job(job: str) -> str:
    if not isinstance(job, str) or JOB_RE.fullmatch(job) is None:
        raise Invalid("invalid job id")
    return job


def _workspace_path(path: str) -> str:
    if (
        not isinstance(path, str)
        or not path
        or "\x00" in path
        or "\\" in path
        or _DRIVE_PREFIX.match(path)
    ):
        raise Invalid("invalid path")
    if path.startswith("/"):
        normalized = posixpath.normpath(path)
        if normalized == "/workspace":
            return normalized
        if not normalized.startswith("/workspace/"):
            raise Invalid("path is outside /workspace")
        return normalized
    normalized = posixpath.normpath(path)
    if normalized == "/" or normalized == ".." or normalized.startswith("../"):
        raise Invalid("path is outside /workspace")
    if normalized == ".":
        return "/workspace"
    return "/workspace/" + normalized


def _skip_zip_entry(name: str) -> bool:
    for part in name.split("/"):
        if part in _SKIP_ZIP_PARTS:
            return True
        if part == ".env" or (part.startswith(".env.") and part != ".env.example"):
            return True
    return False


class _ZipEntryReader:
    def __init__(self, source, limit: int) -> None:
        self._source = source
        self._limit = limit
        self.total = 0

    def read(self, size: int = -1) -> bytes:
        if size is None or size < 0:
            size = 65536
        chunk = self._source.read(size)
        if chunk:
            self.total += len(chunk)
            if self.total > self._limit:
                raise Invalid("zip archive is too large")
        return chunk


def _zip_entry_kind(info: zipfile.ZipInfo) -> tuple[bool, int]:
    mode = (info.external_attr >> 16) & 0xFFFF
    file_type = stat.S_IFMT(mode)
    if file_type == stat.S_IFLNK:
        raise Invalid("links are not allowed in zip uploads")
    if file_type not in (0, stat.S_IFREG, stat.S_IFDIR):
        raise Invalid("unsupported zip entry")
    is_dir = info.is_dir() or file_type == stat.S_IFDIR or info.filename.endswith("/")
    return is_dir, mode


def _zip_entry_name(raw: str, is_dir: bool) -> str | None:
    if not raw or "\x00" in raw or "\\" in raw:
        raise Invalid("invalid zip entry")
    if raw.startswith("/") or _DRIVE_PREFIX.match(raw):
        raise Invalid("invalid zip entry")
    parts = raw.split("/")
    if any(part == ".." for part in parts):
        raise Invalid("invalid zip entry")
    clean = [part for part in parts if part not in ("", ".")]
    if not clean:
        if is_dir:
            return None
        raise Invalid("invalid zip entry")
    return "/".join(clean)


def _tar_folder(name: str, mode: int) -> tarfile.TarInfo:
    member = tarfile.TarInfo(name)
    member.type = tarfile.DIRTYPE
    member.mode = mode
    member.uid = 1000
    member.gid = 1000
    return member


def _build_upload_tar(data: bytes) -> tuple[bytes, list[str], int]:
    tar_buffer = io.BytesIO()
    names: list[str] = []
    files = 0
    total_actual = 0
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            entries = []
            declared = 0
            for info in archive.infolist():
                is_dir, mode = _zip_entry_kind(info)
                raw_name = info.filename
                if raw_name is None:
                    raise Invalid("invalid zip entry")
                name = _zip_entry_name(raw_name, is_dir)
                size = info.file_size
                if isinstance(size, bool) or not isinstance(size, int) or size < 0:
                    raise Invalid("invalid zip entry")
                declared += size
                if declared > MAX_ZIP_BYTES:
                    raise Invalid("zip archive is too large")
                entries.append((info, name, is_dir, mode))
            with tarfile.open(fileobj=tar_buffer, mode="w", format=tarfile.PAX_FORMAT) as tar:
                folders: set[str] = set()
                for info, name, is_dir, mode in entries:
                    if name is None or _skip_zip_entry(name):
                        continue
                    parts = name.split("/")
                    for depth in range(1, len(parts)):
                        parent = "/".join(parts[:depth])
                        if parent not in folders:
                            tar.addfile(_tar_folder(parent, 0o755))
                            folders.add(parent)
                    if is_dir:
                        tar.addfile(_tar_folder(name, (mode & 0o777) or 0o755))
                        folders.add(name)
                        names.append(name)
                        continue
                    with archive.open(info) as source:
                        reader = _ZipEntryReader(source, MAX_ZIP_BYTES - total_actual)
                        member = tarfile.TarInfo(name)
                        member.type = tarfile.REGTYPE
                        member.size = info.file_size
                        member.mode = (mode & 0o777) or 0o644
                        member.uid = 1000
                        member.gid = 1000
                        member.uname = ""
                        member.gname = ""
                        member.mtime = 0
                        tar.addfile(member, reader)
                        if reader.total != info.file_size:
                            raise Invalid("invalid zip entry")
                        if source.read(1):
                            raise Invalid("invalid zip entry")
                    total_actual += reader.total
                    names.append(name)
                    files += 1
    except Invalid:
        raise
    except (
        zipfile.BadZipFile,
        zipfile.LargeZipFile,
        tarfile.TarError,
        RuntimeError,
        NotImplementedError,
        EOFError,
        OSError,
        ValueError,
    ) as exc:
        raise Invalid("invalid zip archive") from exc
    return tar_buffer.getvalue(), names, files


def _tar_entry_name(name: str) -> str | None:
    if not name or "\x00" in name or "\\" in name:
        raise Invalid("invalid archive entry")
    if name.startswith("/") or _DRIVE_PREFIX.match(name):
        raise Invalid("invalid archive entry")
    parts = name.split("/")
    if any(part == ".." for part in parts):
        raise Invalid("invalid archive entry")
    clean = [part for part in parts if part not in ("", ".")]
    if not clean:
        return None
    return "/".join(clean)


def _empty_zip() -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED):
        pass
    return buffer.getvalue()


def _tar_to_zip(tar_bytes: bytes) -> bytes:
    if not tar_bytes:
        return _empty_zip()
    if len(tar_bytes) > MAX_ZIP_BYTES:
        raise Invalid("download is too large")
    total = 0
    out = io.BytesIO()
    try:
        with tarfile.open(fileobj=io.BytesIO(tar_bytes), mode="r:") as archive:
            with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as zipped:
                for member in archive:
                    name = _tar_entry_name(member.name)
                    if name is None or member.isdir():
                        continue
                    if not member.isfile():
                        continue
                    if member.size < 0 or total + member.size > MAX_ZIP_BYTES:
                        raise Invalid("download is too large")
                    source = archive.extractfile(member)
                    if source is None:
                        continue
                    info = zipfile.ZipInfo(name)
                    info.compress_type = zipfile.ZIP_DEFLATED
                    mode = (member.mode & 0o777) or 0o644
                    info.external_attr = (stat.S_IFREG | mode) << 16
                    size = 0
                    with source, zipped.open(info, "w") as target:
                        while True:
                            chunk = source.read(65536)
                            if not chunk:
                                break
                            size += len(chunk)
                            if total + size > MAX_ZIP_BYTES:
                                raise Invalid("download is too large")
                            target.write(chunk)
                    if size != member.size:
                        raise Invalid("invalid archive entry")
                    total += size
    except Invalid:
        raise
    except (tarfile.TarError, zipfile.BadZipFile, EOFError, OSError, ValueError) as exc:
        raise Invalid("invalid archive") from exc
    return out.getvalue()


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
        self._last_active: dict[str, float] = {}
        self._holds: dict[str, int] = {}
        self._reaper_task: asyncio.Task | None = None
        self._opened = False

    async def open(self) -> None:
        async with self._open_lock:
            if self._opened:
                return
            await self._store.open()
            now = time.time()
            for record in await self._store.list_all():
                self._last_active.setdefault(record.name, now)
            self._opened = True
            self._reaper_task = asyncio.create_task(self._reaper_loop())

    async def close(self) -> None:
        self._opened = False
        if self._reaper_task is not None:
            self._reaper_task.cancel()
            with suppress(asyncio.CancelledError):
                await self._reaper_task
            self._reaper_task = None
        try:
            await self._store.close()
        finally:
            await self.backend.close()

    def _touch(self, name: str) -> None:
        self._last_active[name] = time.time()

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
    ) -> Sandbox:
        _check_name(name)
        owner = _check_owner(owner)
        if not isinstance(network, bool):
            raise Invalid("invalid network setting")
        limits = _check_limits(limits)
        idle_minutes = _check_idle_minutes(idle_minutes)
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
                grants=(),
                state="stopped",
            )
            await self.backend.create(sandbox)
            try:
                await self._store.add(sandbox)
            except BaseException:
                with suppress(Exception):
                    await self.backend.delete(name)
                raise
            self._touch(name)
            return sandbox

    async def get(self, name: str) -> Sandbox:
        _check_name(name)
        record = await self._store.get(name)
        if record is None:
            raise NotFound(f"sandbox {name} not found")
        return await self._with_state(record)

    async def list(self) -> list[Sandbox]:
        records = await self._store.list_all()
        if not records:
            return []
        return list(await asyncio.gather(*(self._with_state(record) for record in records)))

    async def update(
        self,
        name: str,
        *,
        idle_minutes: int | None = None,
        owner: str | None = None,
        grants: tuple[str, ...] | None = None,
    ) -> Sandbox:
        _check_name(name)
        new_idle = None if idle_minutes is None else _check_idle_minutes(idle_minutes)
        new_owner = None if owner is None else _check_owner(owner)
        new_grants = None
        if grants is not None:
            if isinstance(grants, (str, bytes)):
                raise Invalid("invalid grants")
            try:
                if not all(isinstance(grant, str) and grant for grant in grants):
                    raise Invalid("invalid grants")
                new_grants = tuple(dict.fromkeys(grants))
            except TypeError as exc:
                raise Invalid("invalid grants") from exc
        async with self._lock:
            record = await self._store.get(name)
            if record is None:
                raise NotFound(f"sandbox {name} not found")
            updated = replace(
                record,
                idle_minutes=record.idle_minutes if new_idle is None else new_idle,
                owner=record.owner if new_owner is None else new_owner,
                grants=record.grants if new_grants is None else new_grants,
            )
            await self._store.update(updated)
        self._touch(name)
        return await self._with_state(updated)

    async def start(self, name: str) -> None:
        _check_name(name)
        if await self._store.get(name) is None:
            raise NotFound(f"sandbox {name} not found")
        await self.backend.start(name)
        self._touch(name)

    async def stop(self, name: str) -> None:
        _check_name(name)
        if await self._store.get(name) is None:
            raise NotFound(f"sandbox {name} not found")
        await self.backend.stop(name)

    async def delete(self, name: str) -> None:
        _check_name(name)
        async with self._lock:
            if await self._store.get(name) is None:
                raise NotFound(f"sandbox {name} not found")
            try:
                await self.backend.delete(name)
            except NotFound:
                pass
            await self._store.delete(name)
            self._last_active.pop(name, None)
            self._holds.pop(name, None)

    async def _ensure_started(self, name: str) -> Sandbox:
        record = await self._store.get(name)
        if record is None:
            raise NotFound(f"sandbox {name} not found")
        state = await self.backend.state(name)
        if state == "running":
            self._touch(name)
            return record
        if state != "stopped":
            raise NotFound(f"sandbox {name} is missing")
        await self.backend.start(name)
        self._touch(name)
        return record

    async def _exec_py(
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

    def _raise_file_error(self, result: ExecResult) -> None:
        if result.exit_code == 2:
            raise Invalid("invalid path")
        if result.exit_code == 3:
            raise NotFound("file or directory not found")
        raise ForgeError("sandbox file operation failed")

    def _remote_path(self, output: bytes, fallback: str) -> str:
        text = output.decode("utf-8", "replace").strip()
        if not text:
            return fallback
        try:
            return _workspace_path(text)
        except Invalid as exc:
            raise ForgeError("sandbox path check failed") from exc

    async def _job_status(self, name: str, job: str, offset: int) -> JobStatus:
        result = await self.backend.exec(
            name,
            ["python3", "-I", "-c", _JOB_SCRIPT, job, str(offset)],
            timeout=30.0,
        )
        self._touch(name)
        if result.exit_code == 3:
            raise NotFound(f"job {job} not found")
        if result.exit_code != 0:
            raise ForgeError("sandbox job operation failed")
        if not result.output:
            return JobStatus(job=job, done=False, exit_code=None, output="", offset=offset)
        head, separator, body = result.output.partition(b"\n")
        if not separator:
            raise ForgeError("sandbox job operation failed")
        fields = head.split(b" ")
        if len(fields) != 3:
            raise ForgeError("sandbox job operation failed")
        try:
            done = fields[0] == b"1"
            exit_code = None if fields[1] == b"-" else int(fields[1])
            next_offset = int(fields[2])
        except ValueError as exc:
            raise ForgeError("sandbox job operation failed") from exc
        if not done:
            exit_code = None
        return JobStatus(
            job=job,
            done=done,
            exit_code=exit_code,
            output=body.decode("utf-8", "replace"),
            offset=next_offset,
        )

    async def run(
        self,
        name: str,
        command: str,
        timeout: float = 60,
        cwd: str = "/workspace",
    ) -> JobStatus:
        _check_name(name)
        if not isinstance(command, str) or "\x00" in command:
            raise Invalid("invalid command")
        if not isinstance(cwd, str) or not cwd or "\x00" in cwd:
            raise Invalid("invalid cwd")
        timeout = _check_timeout(timeout)
        await self._ensure_started(name)
        job = secrets.token_hex(12)
        _check_job(job)
        launch = await self.backend.exec(
            name,
            ["/bin/sh", "-c", _LAUNCH_SCRIPT, "forge-job", job, cwd, command],
            timeout=30.0,
        )
        if launch.exit_code != 0:
            raise ForgeError("could not start job")
        loop = asyncio.get_running_loop()
        deadline = loop.time() + timeout
        while True:
            status = await self._job_status(name, job, 0)
            if status.done:
                return status
            remaining = deadline - loop.time()
            if remaining <= 0:
                return status
            await asyncio.sleep(min(JOB_POLL_INTERVAL, remaining))

    async def job(self, name: str, job: str, offset: int = 0) -> JobStatus:
        _check_name(name)
        _check_job(job)
        offset = _check_offset(offset)
        await self._ensure_started(name)
        return await self._job_status(name, job, offset)

    async def kill(self, name: str, job: str) -> None:
        _check_name(name)
        _check_job(job)
        await self._ensure_started(name)
        result = await self.backend.exec(
            name,
            ["python3", "-I", "-c", _KILL_SCRIPT, job],
            timeout=30.0,
        )
        if result.exit_code == 3:
            raise NotFound(f"job {job} not found")
        if result.exit_code != 0:
            raise ForgeError("sandbox job operation failed")
        self._touch(name)

    async def read_file(self, name: str, path: str, offset: int = 0, limit: int = 100_000) -> bytes:
        _check_name(name)
        remote = _workspace_path(path)
        offset = _check_offset(offset)
        limit = _check_limit(limit)
        await self._ensure_started(name)
        result = await self._exec_py(name, _READ_SCRIPT, remote, str(offset), str(limit))
        if result.exit_code != 0:
            self._raise_file_error(result)
        return result.output

    async def write_file(self, name: str, path: str, data: bytes) -> None:
        _check_name(name)
        remote = _workspace_path(path)
        if not isinstance(data, (bytes, bytearray)):
            raise Invalid("invalid file data")
        await self._ensure_started(name)
        result = await self._exec_py(name, _WRITE_SCRIPT, remote, str(len(data)), stdin=bytes(data))
        if result.exit_code != 0:
            self._raise_file_error(result)

    async def list_files(self, name: str, path: str = ".") -> list[dict]:
        _check_name(name)
        remote = _workspace_path(path)
        await self._ensure_started(name)
        result = await self._exec_py(name, _LIST_SCRIPT, remote)
        if result.exit_code != 0:
            self._raise_file_error(result)
        if not result.output:
            return []
        try:
            entries = json.loads(result.output.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise ForgeError("sandbox file operation failed") from exc
        if not isinstance(entries, list):
            raise ForgeError("sandbox file operation failed")
        return entries

    async def upload_zip(self, name: str, data: bytes, dest: str = ".") -> int:
        _check_name(name)
        dest_path = _workspace_path(dest)
        if not isinstance(data, (bytes, bytearray)):
            raise Invalid("invalid zip data")
        tar_bytes, names, files = await asyncio.to_thread(_build_upload_tar, data)
        await self._ensure_started(name)
        prepared = await self._exec_py(name, _PREPARE_DIR_SCRIPT, dest_path)
        if prepared.exit_code != 0:
            self._raise_file_error(prepared)
        remote_dest = self._remote_path(prepared.output, dest_path)
        if names:
            payload = json.dumps(names, ensure_ascii=True).encode("utf-8")
            checked = await self._exec_py(name, _CHECK_EXTRACT_SCRIPT, remote_dest, str(len(payload)), stdin=payload)
            if checked.exit_code == 2:
                raise Invalid("invalid archive path")
            if checked.exit_code != 0:
                raise ForgeError("sandbox path check failed")
        await self.backend.put_archive(name, remote_dest, tar_bytes)
        self._touch(name)
        return files

    async def download_zip(self, name: str, path: str = ".") -> bytes:
        _check_name(name)
        remote = _workspace_path(path)
        await self._ensure_started(name)
        resolved = await self._exec_py(name, _RESOLVE_SCRIPT, remote)
        if resolved.exit_code != 0:
            self._raise_file_error(resolved)
        remote_path = self._remote_path(resolved.output, remote)
        tar_bytes = await self.backend.get_archive(name, remote_path, MAX_ZIP_BYTES)
        if not isinstance(tar_bytes, (bytes, bytearray)):
            raise ForgeError("sandbox file operation failed")
        self._touch(name)
        return await asyncio.to_thread(_tar_to_zip, tar_bytes)

    async def open_stream(self, name: str, argv: list[str], tty: bool = False) -> Stream:
        _check_name(name)
        if (
            isinstance(argv, (str, bytes))
            or not isinstance(argv, (list, tuple))
            or not argv
            or not all(isinstance(arg, str) for arg in argv)
        ):
            raise Invalid("invalid argv")
        if not isinstance(tty, bool):
            raise Invalid("invalid tty setting")
        await self._ensure_started(name)
        return await self.backend.open_stream(name, list(argv), tty=tty)

    async def connect(self, name: str, port: int) -> Stream:
        _check_name(name)
        if isinstance(port, bool) or not isinstance(port, int) or not 1 <= port <= 65535:
            raise Invalid("invalid port")
        await self._ensure_started(name)
        return await self.backend.open_stream(
            name,
            ["/bin/sh", "-c", 'exec socat - "TCP:127.0.0.1:$1" 2>/dev/null', "forge-connect", str(port)],
            tty=False,
        )

    @asynccontextmanager
    async def _hold_cm(self, name: str):
        _check_name(name)
        if await self._store.get(name) is None:
            raise NotFound(f"sandbox {name} not found")
        self._holds[name] = self._holds.get(name, 0) + 1
        self._touch(name)
        try:
            yield
        finally:
            count = self._holds.get(name, 0) - 1
            if count > 0:
                self._holds[name] = count
            else:
                self._holds.pop(name, None)
            if name in self._last_active:
                self._last_active[name] = time.time()

    def hold(self, name: str) -> AsyncContextManager[None]:
        _check_name(name)
        return self._hold_cm(name)

    async def _has_unfinished_jobs(self, name: str) -> bool:
        result = await self.backend.exec(
            name,
            ["python3", "-I", "-c", _SCAN_JOBS_SCRIPT, "/tmp/forge/jobs"],
            timeout=10.0,
        )
        return result.exit_code != 0

    async def _reap_once(self) -> None:
        records = await self._store.list_all()
        now = time.time()
        for record in records:
            if record.idle_minutes <= 0:
                continue
            last = self._last_active.get(record.name)
            if last is None:
                self._last_active[record.name] = now
                continue
            if now - last < record.idle_minutes * 60:
                continue
            if self._holds.get(record.name, 0) > 0:
                continue
            try:
                state = await self.backend.state(record.name)
                if state != "running":
                    continue
                if await self._has_unfinished_jobs(record.name):
                    self._last_active[record.name] = now
                    continue
                await self.backend.stop(record.name)
            except Exception:
                continue

    async def _reaper_loop(self) -> None:
        while True:
            await asyncio.sleep(REAPER_INTERVAL)
            try:
                await self._reap_once()
            except asyncio.CancelledError:
                raise
            except Exception:
                continue
