"""The terminal of the web page: a shell in a sandbox over a WebSocket."""
from __future__ import annotations

import asyncio
import json
import secrets
import time
from contextlib import suppress
from typing import Any

from starlette.routing import WebSocketRoute
from starlette.websockets import WebSocket, WebSocketDisconnect

from scuti_forge import Forge, ForgeError

TICKET_SECONDS = 30
MAX_TICKETS = 100
MAX_SIZE = 500
# The page says every 30 seconds that it is there. A lost one must not keep the sandbox from its idle stop.
SILENT_SECONDS = 180
REFUSED, FAILED, ENDED = 4401, 4500, 4000
# tmux keeps programs going after the page closes. Without its alternate screen and status line, the page scrolls
# and selects text by itself. An image from before tmux gets a plain shell.
SHELL = """cd /workspace
command -v tmux >/dev/null || exec bash -l
exec tmux -u -L forge-web start-server \\; set -g terminal-overrides 'xterm*:smcup@:rmcup@' \\; \
set -g status off \\; set -g history-limit 10000 \\; set -s escape-time 10 \\; \
new-session -A -s web -c /workspace"""
ARGV = ["/usr/bin/env", "SHELL=/bin/bash", "TERM=xterm-256color", "/bin/bash", "-c", SHELL]


class Tickets:
    """A browser cannot send the admin header with a WebSocket, so a guarded request gets a ticket for one use."""

    def __init__(self) -> None:
        self._open: dict[str, tuple[str, float]] = {}

    def make(self, name: str) -> str:
        now = time.monotonic()
        self._open = {key: value for key, value in self._open.items() if value[1] > now}
        while len(self._open) >= MAX_TICKETS:
            del self._open[next(iter(self._open))]
        ticket = secrets.token_urlsafe(32)
        self._open[ticket] = name, now + TICKET_SECONDS
        return ticket

    def take(self, ticket: Any, name: str) -> bool:
        found = self._open.pop(ticket, None) if isinstance(ticket, str) else None
        return found is not None and found[0] == name and found[1] > time.monotonic()


def _size(data: dict[str, Any]) -> tuple[int, int] | None:
    size = data.get("cols"), data.get("rows")
    return size if all(type(value) is int and 0 < value <= MAX_SIZE for value in size) else None


def _message(text: str | None) -> dict[str, Any]:
    with suppress(ValueError):
        data = json.loads(text or "")
        if isinstance(data, dict):
            return data
    return {}


async def _output(socket: WebSocket, stream: Any) -> None:
    while chunk := await stream.read():
        await socket.send_bytes(chunk)


async def _input(socket: WebSocket, stream: Any) -> None:
    """Bytes are typed text, JSON is a new window size."""
    while True:
        try:
            async with asyncio.timeout(SILENT_SECONDS):
                message = await socket.receive()
        except TimeoutError:
            return
        if message["type"] != "websocket.receive":
            return
        if data := message.get("bytes"):
            await stream.write(data)
        elif size := _size(_message(message.get("text"))):
            await stream.resize(*size)


async def _bridge(socket: WebSocket, stream: Any) -> bool:
    """Whether the shell ended, not the page."""
    output, typed = (asyncio.create_task(one(socket, stream)) for one in (_output, _input))
    try:
        done, _ = await asyncio.wait((output, typed), return_when=asyncio.FIRST_COMPLETED)
        for task in done:
            task.result()
        return output in done
    finally:
        for task in (output, typed):
            task.cancel()
        await asyncio.gather(output, typed, return_exceptions=True)


def terminal_route(forge: Forge, tickets: Tickets) -> WebSocketRoute:
    async def terminal(socket: WebSocket) -> None:
        name = socket.path_params["name"]
        await socket.accept()
        code, reason = ENDED, ""
        try:
            async with asyncio.timeout(TICKET_SECONDS):
                first = _message(await socket.receive_text())
            if not tickets.take(first.get("ticket"), name):
                code = REFUSED
                return
            async with forge.hold(name):
                stream = await forge.open_stream(name, ARGV, tty=True)
                try:
                    if size := _size(first):
                        await stream.resize(*size)
                    if not await _bridge(socket, stream):
                        return
                finally:
                    await stream.close()
        except TimeoutError:
            code = REFUSED
        except ForgeError as error:
            code, reason = FAILED, str(error)
        except (WebSocketDisconnect, KeyError):
            return
        finally:
            with suppress(RuntimeError, WebSocketDisconnect):
                await socket.close(code, reason[:120])

    return WebSocketRoute("/forge/terminal/{name}", terminal)
