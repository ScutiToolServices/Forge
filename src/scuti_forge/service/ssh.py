"""SSH gateway: shell, exec, SFTP and local port forwarding into sandboxes."""
from __future__ import annotations

import asyncio
import os
import re
import time
from contextlib import suppress
from pathlib import Path
from typing import Any

import asyncssh
from asyncssh.constants import OPEN_CONNECT_FAILED
from scuti_tool_common.tokens import TokenStore

from scuti_forge import Forge
from scuti_forge.types import NAME_RE

from .access import KeyStore, can_use

HOST_KEY_FILE = "ssh_host_key"
# sshd sets SHELL and docker exec does not; the Codex app refuses a host without it.
LOGIN_ENV = ["/usr/bin/env", "SHELL=/bin/bash"]
QUEUE_HIGH_WATER = 1024 * 1024
QUEUE_LOW_WATER = 256 * 1024

def _consume(task: asyncio.Task[Any]) -> None:
    if not task.cancelled():
        task.exception()


def _load_host_key(data_dir: Path) -> asyncssh.SSHKey:
    """Read the gateway host key, creating it once with owner-only permissions."""
    data_dir.mkdir(parents=True, exist_ok=True)
    path = data_dir / HOST_KEY_FILE
    if not path.exists():
        key = asyncssh.generate_private_key("ssh-ed25519")
        try:
            fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        except FileExistsError:
            pass
        else:
            try:
                with os.fdopen(fd, "wb") as handle:
                    handle.write(key.export_private_key())
            except BaseException:
                with suppress(OSError):
                    path.unlink()
                raise
            with suppress(OSError):
                os.chmod(path, 0o600)
            return key
    with suppress(OSError):
        os.chmod(path, 0o600)
    return asyncssh.read_private_key(path)


class _AuthLimiter:
    """Per-client delay after repeated authentication failures."""

    def __init__(self) -> None:
        self._entries: dict[str, list[Any]] = {}

    def fail(self, peer: str) -> float:
        now = time.monotonic()
        entry = self._entries.get(peer)
        if entry is None or now - entry[1] > 300.0:
            count = 1
        else:
            count = int(entry[0]) + 1
        self._entries[peer] = [count, now]
        if len(self._entries) > 1024:
            self._entries = {key: value for key, value in self._entries.items() if now - value[1] <= 300.0}
        if count <= 3:
            return 0.0
        return min(0.5 * (2 ** min(count - 4, 5)), 5.0)

    def ok(self, peer: str) -> None:
        self._entries.pop(peer, None)


class _Gateway:
    def __init__(self, forge: Forge, keys: KeyStore, tokens: TokenStore) -> None:
        self.forge = forge
        self.keys = keys
        self.tokens = tokens
        self.limiter = _AuthLimiter()

    async def _owner_allowed(self, owner: Any) -> bool:
        if owner == "admin":
            return True
        if not isinstance(owner, str) or not owner:
            return False
        try:
            rows = await asyncio.to_thread(self.tokens.list)
        except Exception:
            return False
        now = int(time.time())
        for row in rows:
            if isinstance(row, dict) and row.get("id") == owner:
                expires = row.get("expires")
                if expires and (not isinstance(expires, (int, float)) or expires <= now):
                    return False
                return True
        return False

    async def authorize(self, username: str, public_key: str) -> bool:
        if not isinstance(username, str) or re.fullmatch(NAME_RE, username) is None:
            return False
        try:
            record = await self.keys.find(public_key)
        except Exception:
            return False
        if record is None:
            return False
        owner = record.get("owner")
        if not await self._owner_allowed(owner):
            return False
        try:
            sandbox = await self.forge.get(username)
        except Exception:
            return False
        return can_use(owner, sandbox)


class _Bridge:
    """Shared data pump between an SSH channel and a sandbox Stream."""

    def __init__(self, gateway: _Gateway, server: "_SSHServer", name: str, mode: str) -> None:
        self._gateway = gateway
        self._server = server
        self._name = name
        self._mode = mode
        self._chan: Any = None
        self._stream: Any = None
        self._hold_cm: Any = None
        self._hold_entered = False
        self._queue: asyncio.Queue[bytes | None] = asyncio.Queue()
        self._queued = 0
        self._read_paused = False
        self._eof_sent = False
        self._closed = False
        self._terminated = False
        self._write_ready = asyncio.Event()
        self._write_ready.set()
        self._task: asyncio.Task[Any] | None = None
        self._cleanup_task: asyncio.Task[Any] | None = None
        self._pumps: tuple[asyncio.Task[Any], ...] = ()
        self._extra: set[asyncio.Task[Any]] = set()

    def connection_made(self, chan: Any) -> None:
        self._chan = chan
        if not self._server.register(self):
            self.terminate()

    def session_started(self) -> None:
        if self._closed:
            self._ensure_cleanup()
            return
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            return
        self._task = loop.create_task(self._run())
        self._task.add_done_callback(_consume)

    def data_received(self, data: Any, datatype: Any) -> None:
        if self._closed or datatype is not None:
            return
        if isinstance(data, str):
            data = data.encode("utf-8")
        if not data:
            return
        self._queue.put_nowait(data)
        self._queued += len(data)
        if self._queued >= QUEUE_HIGH_WATER and not self._read_paused and self._chan is not None:
            self._read_paused = True
            with suppress(Exception):
                self._chan.pause_reading()

    def eof_received(self) -> bool:
        if not self._eof_sent:
            self._eof_sent = True
            self._queue.put_nowait(None)
        return True

    def pause_writing(self) -> None:
        self._write_ready.clear()

    def resume_writing(self) -> None:
        self._write_ready.set()

    def connection_lost(self, exc: Any) -> None:
        self._server.unregister(self)
        self.terminate()

    def terminate(self) -> None:
        if self._terminated:
            return
        self._terminated = True
        self._closed = True
        for task in self._pumps:
            if not task.done():
                task.cancel()
        for task in list(self._extra):
            if not task.done():
                task.cancel()
        if self._task is not None and not self._task.done():
            self._task.cancel()
        self._ensure_cleanup()

    def _ensure_cleanup(self) -> asyncio.Task[Any] | None:
        if self._cleanup_task is None:
            try:
                loop = asyncio.get_running_loop()
            except RuntimeError:
                return None
            self._cleanup_task = loop.create_task(self._cleanup_once())
            self._cleanup_task.add_done_callback(_consume)
        return self._cleanup_task

    async def _cleanup_once(self) -> None:
        stream, self._stream = self._stream, None
        hold, self._hold_cm = self._hold_cm, None
        entered, self._hold_entered = self._hold_entered, False
        if stream is not None:
            with suppress(Exception):
                await stream.close()
        if entered and hold is not None:
            with suppress(Exception):
                await hold.__aexit__(None, None, None)

    async def _finish_cleanup(self) -> None:
        task = self._ensure_cleanup()
        if task is not None:
            with suppress(BaseException):
                await asyncio.shield(task)

    def _spawn(self, coro: Any) -> None:
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            coro.close()
            return
        task = loop.create_task(coro)
        self._extra.add(task)
        task.add_done_callback(self._extra_done)

    def _extra_done(self, task: asyncio.Task[Any]) -> None:
        self._extra.discard(task)
        _consume(task)

    async def _resize(self, stream: Any, cols: int, rows: int) -> None:
        with suppress(Exception):
            await stream.resize(max(1, int(cols)), max(1, int(rows)))

    async def _serve(self) -> None:  # pragma: no cover - overridden
        raise NotImplementedError

    async def _run(self) -> None:
        try:
            await self._serve()
        except asyncio.CancelledError:
            raise
        except Exception:
            if not self._closed:
                self._fail()
        finally:
            await self._stop_pumps()
            await self._finish_cleanup()

    async def _stop_pumps(self) -> None:
        pumps, self._pumps = self._pumps, ()
        for task in pumps:
            if not task.done():
                task.cancel()
        if pumps:
            with suppress(BaseException):
                await asyncio.gather(*pumps, return_exceptions=True)

    def _fail(self) -> None:
        if self._chan is not None:
            with suppress(Exception):
                self._chan.close()

    async def _bridge(self, stream: Any) -> None:
        input_task = asyncio.create_task(self._pump_input(stream))
        output_task = asyncio.create_task(self._pump_output(stream))
        self._pumps = (input_task, output_task)
        try:
            await output_task
        finally:
            if not output_task.done():
                output_task.cancel()
            input_task.cancel()

    async def _pump_input(self, stream: Any) -> None:
        try:
            while True:
                item = await self._queue.get()
                if item is None:
                    with suppress(Exception):
                        await stream.write_eof()
                    return
                await stream.write(item)
                self._queued = max(0, self._queued - len(item))
                if self._read_paused and self._queued <= QUEUE_LOW_WATER and not self._closed:
                    self._read_paused = False
                    if self._chan is not None:
                        with suppress(Exception):
                            self._chan.resume_reading()
        except asyncio.CancelledError:
            raise
        except Exception:
            with suppress(Exception):
                await stream.close()

    async def _pump_output(self, stream: Any) -> None:
        while not self._closed:
            await self._write_ready.wait()
            if self._closed:
                return
            try:
                chunk, is_error = await stream.read_tagged()
            except Exception:
                if not self._closed:
                    self._fail()
                return
            if not chunk:
                break
            if self._closed:
                return
            try:
                if is_error:
                    self._chan.write_stderr(chunk)
                else:
                    self._chan.write(chunk)
            except (OSError, RuntimeError):
                return
        if self._closed:
            return
        if self._mode == "tcp":
            with suppress(Exception):
                self._chan.write_eof()
            with suppress(Exception):
                self._chan.close()
            return
        try:
            code = await stream.wait()
        except Exception:
            self._fail()
            return
        if self._closed:
            return
        with suppress(Exception):
            self._chan.write_eof()
        with suppress(Exception):
            self._chan.exit(code)


class _Session(_Bridge, asyncssh.SSHServerSession):
    def __init__(self, gateway: _Gateway, server: "_SSHServer", name: str) -> None:
        super().__init__(gateway, server, name, mode="session")
        self._pty = False
        self._size = (0, 0)
        self._kind: str | None = None
        self._command: str | None = None

    def pty_requested(self, term_type: str, term_size: tuple[int, int, int, int], term_modes: dict[int, int]) -> bool:
        self._pty = True
        if len(term_size) >= 2:
            self._size = (int(term_size[0]), int(term_size[1]))
        return True

    def terminal_size_changed(self, width: int, height: int, pixwidth: int, pixheight: int) -> None:
        self._size = (width, height)
        stream = self._stream
        if self._pty and stream is not None:
            self._spawn(self._resize(stream, width, height))

    def shell_requested(self) -> bool:
        if self._kind is not None:
            return False
        self._kind = "shell"
        return True

    def exec_requested(self, command: str) -> bool:
        if self._kind is not None:
            return False
        self._kind = "exec"
        self._command = command
        return True

    def subsystem_requested(self, subsystem: str) -> bool:
        if self._kind is not None:
            return False
        if subsystem != "sftp":
            return False
        self._kind = "sftp"
        return True

    async def _serve(self) -> None:
        if self._kind == "shell":
            argv = [*LOGIN_ENV, "bash", "-l"]
            tty = self._pty
        elif self._kind == "exec":
            argv = [*LOGIN_ENV, "/bin/sh", "-c", self._command or ""]
            tty = self._pty
        elif self._kind == "sftp":
            argv = ["/bin/sh", "-c", "exec /usr/lib/openssh/sftp-server 2>/dev/null"]
            tty = False
        else:
            return
        if not await self._server.authorized():
            self._fail()
            return
        forge = self._gateway.forge
        hold = forge.hold(self._name)
        await hold.__aenter__()
        self._hold_cm = hold
        self._hold_entered = True
        stream = await forge.open_stream(self._name, argv, tty=tty)
        self._stream = stream
        if self._closed:
            return
        if tty and self._size[0] > 0 and self._size[1] > 0:
            await stream.resize(self._size[0], self._size[1])
        if self._closed:
            return
        await self._bridge(stream)

    def _fail(self) -> None:
        if self._chan is None:
            return
        with suppress(Exception):
            self._chan.write_stderr(b"sandbox unavailable\n")
        with suppress(Exception):
            self._chan.exit(255)


class _ForwardSession(_Bridge, asyncssh.SSHTCPSession):
    def __init__(self, gateway: _Gateway, server: "_SSHServer", name: str, stream: Any, hold: Any) -> None:
        super().__init__(gateway, server, name, mode="tcp")
        self._stream = stream
        self._hold_cm = hold
        self._hold_entered = True

    async def _serve(self) -> None:
        stream = self._stream
        if stream is None or self._closed:
            return
        await self._bridge(stream)

    async def shutdown_now(self) -> None:
        self._terminated = True
        self._closed = True
        await self._finish_cleanup()


class _SSHServer(asyncssh.SSHServer):
    def __init__(self, gateway: _Gateway) -> None:
        self._gateway = gateway
        self._username = ""
        self._public_key = ""
        self._authed = False
        self._peer = "unknown"
        self._sessions: set[_Bridge] = set()
        self.conn_open = True

    def connection_made(self, conn: Any) -> None:
        peer = conn.get_extra_info("peername")
        if isinstance(peer, tuple) and peer:
            self._peer = str(peer[0])
        elif peer:
            self._peer = str(peer)

    def connection_lost(self, exc: Any) -> None:
        self.conn_open = False
        sessions = list(self._sessions)
        self._sessions.clear()
        for session in sessions:
            session.terminate()

    def begin_auth(self, username: str) -> bool:
        self._username = username
        return True

    def public_key_auth_supported(self) -> bool:
        return True

    def password_auth_supported(self) -> bool:
        return False

    def kbdint_auth_supported(self) -> bool:
        return False

    async def validate_public_key(self, username: str, key: asyncssh.SSHKey) -> bool:
        try:
            public_key = key.export_public_key().decode("ascii")
            ok = await self._gateway.authorize(username, public_key)
        except Exception:
            ok = False
        if ok:
            self._public_key = public_key
            return True
        delay = self._gateway.limiter.fail(self._peer)
        if delay > 0:
            await asyncio.sleep(delay)
        return False

    def auth_completed(self) -> None:
        self._authed = True
        self._gateway.limiter.ok(self._peer)

    async def authorized(self) -> bool:
        return self._authed and await self._gateway.authorize(self._username, self._public_key)

    def register(self, session: _Bridge) -> bool:
        if not self.conn_open:
            return False
        self._sessions.add(session)
        return True

    def unregister(self, session: _Bridge) -> None:
        self._sessions.discard(session)

    def session_requested(self) -> Any:
        if not self._authed:
            return False
        return _Session(self._gateway, self, self._username)

    def connection_requested(self, dest_host: str, dest_port: int, orig_host: str, orig_port: int) -> Any:
        if not self._authed:
            return False
        if dest_host not in ("localhost", "127.0.0.1"):
            return False
        if isinstance(dest_port, bool) or not isinstance(dest_port, int) or not 1 <= dest_port <= 65535:
            return False
        return self._open_forward(dest_port)

    async def _open_forward(self, port: int) -> Any:
        if not await self.authorized():
            raise asyncssh.ChannelOpenError(OPEN_CONNECT_FAILED, "Connection refused")
        forge = self._gateway.forge
        hold = forge.hold(self._username)
        try:
            await hold.__aenter__()
        except Exception:
            raise asyncssh.ChannelOpenError(OPEN_CONNECT_FAILED, "Connection refused") from None
        try:
            stream = await forge.connect(self._username, port)
        except Exception:
            with suppress(Exception):
                await hold.__aexit__(None, None, None)
            raise asyncssh.ChannelOpenError(OPEN_CONNECT_FAILED, "Connection refused") from None
        except BaseException:
            with suppress(Exception):
                await hold.__aexit__(None, None, None)
            raise
        session = _ForwardSession(self._gateway, self, self._username, stream, hold)
        if not self.register(session):
            await session.shutdown_now()
            raise asyncssh.ChannelOpenError(OPEN_CONNECT_FAILED, "Connection refused")
        return session

    def server_requested(self, listen_host: str, listen_port: int) -> bool:
        return False


async def serve_ssh(
    forge: Forge,
    keys: KeyStore,
    tokens: TokenStore,
    host: str,
    port: int,
    data_dir: Path,
) -> asyncssh.SSHAcceptor:
    """Start the SSH gateway and return its acceptor."""
    host_key = await asyncio.to_thread(_load_host_key, Path(data_dir))
    gateway = _Gateway(forge, keys, tokens)
    return await asyncssh.create_server(
        lambda: _SSHServer(gateway),
        host=host,
        port=port,
        server_host_keys=[host_key],
        encoding=None,
        allow_pty=True,
        line_editor=False,
        line_echo=False,
        agent_forwarding=False,
        x11_forwarding=False,
        public_key_auth=True,
        password_auth=False,
        kbdint_auth=False,
        host_based_auth=False,
        gss_auth=False,
        gss_kex=False,
        accept_env=None,
    )
