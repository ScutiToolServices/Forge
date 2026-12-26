"""Input and output of one process in a sandbox."""

from __future__ import annotations

import asyncio
import contextlib
import socket
from typing import Any

import aiohttp
from aiodocker import DockerError

from .docker_errors import fail
from .types import ForgeError

STDERR_STREAM = 2


def _transport_of(inner: Any) -> Any:
    response = getattr(inner, "_resp", None)
    connection = getattr(response, "connection", None)
    return getattr(connection, "transport", None)


class DockerStream:
    """A Stream over one Docker exec session, with or without a TTY."""

    def __init__(self, exec_instance: Any, inner: Any, tty: bool) -> None:
        self._exec = exec_instance
        self._inner = inner
        self._tty = tty
        self._buffer = bytearray()
        self._eof = False
        self._closed = False
        self._started = False
        self._exit_code: int | None = None

    async def ensure_started(self) -> None:
        if self._started:
            return
        try:
            # aiodocker starts the exec on the first stream use; an empty write triggers it.
            await self._inner.write_in(b"")
        except (DockerError, aiohttp.ClientError, OSError) as exc:
            fail(exc, action="Sandbox stream failed")
        self._started = True

    async def read(self, size: int = 65536) -> bytes:
        if size <= 0 or self._closed:
            return b""
        if not self._buffer:
            data, _ = await self.read_tagged()
            self._buffer.extend(data)
        chunk = bytes(self._buffer[:size])
        del self._buffer[:size]
        return chunk

    async def read_tagged(self) -> tuple[bytes, bool]:
        while not self._closed and not self._eof:
            try:
                message = await self._inner.read_out()
            except (DockerError, aiohttp.ClientError, OSError) as exc:
                fail(exc, action="Sandbox stream failed")
            except RuntimeError:
                raise ForgeError("Sandbox stream failed") from None
            if message is None:
                self._eof = True
            elif message.data:
                return bytes(message.data), message.stream == STDERR_STREAM
        return b"", False

    async def write(self, data: bytes) -> None:
        if not data:
            return
        if self._closed:
            raise ForgeError("Sandbox stream is closed")
        try:
            await self._inner.write_in(data)
        except (DockerError, aiohttp.ClientError, OSError) as exc:
            fail(exc, action="Sandbox stream write failed")
        except RuntimeError:
            raise ForgeError("Sandbox stream is closed") from None

    async def write_eof(self) -> None:
        if self._closed:
            return
        await self.ensure_started()
        transport = _transport_of(self._inner)
        if transport is None:
            return
        try:
            if transport.can_write_eof():
                transport.write_eof()
                return
        except (NotImplementedError, AttributeError, OSError, RuntimeError):
            pass
        try:
            sock = transport.get_extra_info("socket")
        except Exception:
            sock = None
        if sock is not None:
            with contextlib.suppress(OSError, AttributeError):
                sock.shutdown(socket.SHUT_WR)

    async def resize(self, cols: int, rows: int) -> None:
        if not self._tty or self._closed:
            return
        try:
            await self._exec.resize(h=max(1, int(rows)), w=max(1, int(cols)))
        except (DockerError, aiohttp.ClientError, OSError) as exc:
            fail(exc, action="Could not resize the terminal")

    async def wait(self) -> int:
        if self._exit_code is not None:
            return self._exit_code
        while True:
            try:
                info = await self._exec.inspect()
            except (DockerError, aiohttp.ClientError, OSError) as exc:
                fail(
                    exc,
                    missing="Exec session not found",
                    action="Could not read the exec status",
                )
            if not info.get("Running"):
                self._exit_code = int(info.get("ExitCode") or 0)
                return self._exit_code
            await asyncio.sleep(0.05)

    async def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        try:
            await self._inner.close()
        except Exception:
            response = getattr(self._inner, "_resp", None)
            if response is not None:
                with contextlib.suppress(Exception):
                    response.close()
