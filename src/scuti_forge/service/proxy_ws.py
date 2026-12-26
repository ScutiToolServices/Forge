"""One WebSocket to a web app inside a sandbox."""
from __future__ import annotations

import asyncio
import contextlib
from typing import Any

import h11
from wsproto import ConnectionType, WSConnection
from wsproto.events import (
    AcceptConnection,
    BytesMessage,
    CloseConnection,
    Ping,
    Pong,
    RejectConnection,
    RejectData,
    Request as WSRequest,
    TextMessage,
)
from wsproto.utilities import LocalProtocolError as WSLocalProtocolError

from scuti_forge import Forge, ForgeError
from scuti_forge.backend import Stream

from .proxy_answers import NO_LISTENER_MESSAGE
from .proxy_answers import close_code, close_stream, send_ws_denial, status_for
from .proxy_headers import ws_accept_headers, ws_forward_headers, ws_target


class WebSocketProxy:
    def __init__(self, forge: Forge) -> None:
        self.forge = forge

    async def run(
        self,
        scope: dict[str, Any],
        receive,
        send,
        name: str,
        port: int,
        headers: list[tuple[bytes, bytes]],
        host_bytes: bytes,
    ) -> None:
        first = await receive()
        if not isinstance(first, dict) or first.get("type") != "websocket.connect":
            return
        try:
            async with self.forge.hold(name):
                try:
                    stream = await self.forge.connect(name, port)
                except ForgeError as exc:
                    await send_ws_denial(scope, send, status_for(exc), str(exc))
                    return
                except asyncio.CancelledError:
                    raise
                except Exception:
                    await send_ws_denial(scope, send, 502, NO_LISTENER_MESSAGE)
                    return
                try:
                    await self._websocket_session(scope, stream, receive, send, headers, host_bytes, name, port)
                finally:
                    await close_stream(stream)
        except ForgeError as exc:
            await send_ws_denial(scope, send, status_for(exc), str(exc))

    async def _websocket_session(
        self,
        scope: dict[str, Any],
        stream: Stream,
        receive,
        send,
        headers: list[tuple[bytes, bytes]],
        host_bytes: bytes,
        name: str,
        port: int,
    ) -> None:
        extra_headers, subprotocols = ws_forward_headers(headers)
        host = host_bytes.decode("latin-1") or f"p{port}-{name}.localhost"
        try:
            target = ws_target(scope)
            ws = WSConnection(ConnectionType.CLIENT)
            request_bytes = ws.send(WSRequest(
                host=host,
                target=target,
                subprotocols=subprotocols,
                extra_headers=extra_headers,
            ))
        except (WSLocalProtocolError, UnicodeError, h11.LocalProtocolError):
            await send_ws_denial(scope, send, 400, "Bad request")
            return
        except Exception:
            await send_ws_denial(scope, send, 502, NO_LISTENER_MESSAGE)
            return
        try:
            await stream.write(request_bytes)
        except asyncio.CancelledError:
            raise
        except Exception:
            await send_ws_denial(scope, send, 502, NO_LISTENER_MESSAGE)
            return

        accepted: AcceptConnection | None = None
        rejected: RejectConnection | None = None
        initial_events = []
        handshake_deadline = asyncio.get_running_loop().time() + 10
        while accepted is None and rejected is None:
            try:
                async with asyncio.timeout_at(handshake_deadline):
                    chunk = await stream.read(65536)
            except asyncio.CancelledError:
                raise
            except Exception:
                chunk = b""
            if not chunk:
                await send_ws_denial(scope, send, 502, NO_LISTENER_MESSAGE)
                return
            try:
                ws.receive_data(chunk)
                events = list(ws.events())
            except Exception:
                await send_ws_denial(scope, send, 502, NO_LISTENER_MESSAGE)
                return
            for event in events:
                if accepted is not None:
                    initial_events.append(event)
                elif rejected is not None:
                    continue
                elif isinstance(event, AcceptConnection):
                    accepted = event
                elif isinstance(event, RejectConnection):
                    rejected = event
                elif isinstance(event, RejectData):
                    continue
        if rejected is not None:
            status = rejected.status_code
            if not isinstance(status, int) or not 400 <= status <= 599:
                status = 502
            await send_ws_denial(scope, send, status, "Connection rejected")
            return

        assert accepted is not None
        accept_message: dict[str, Any] = {"type": "websocket.accept"}
        if accepted.subprotocol:
            accept_message["subprotocol"] = accepted.subprotocol
        accept_headers = ws_accept_headers(accepted.extra_headers)
        if accept_headers:
            accept_message["headers"] = accept_headers
        try:
            await send(accept_message)
        except Exception:
            return
        await self._websocket_bridge(ws, stream, receive, send, initial_events)

    async def _websocket_bridge(
        self,
        ws: WSConnection,
        stream: Stream,
        receive,
        send,
        initial_events,
    ) -> None:
        text_parts: list[str] = []
        byte_parts: list[bytes] = []
        message_bytes = 0

        async def handle(events) -> bool:
            nonlocal message_bytes
            for event in events:
                if isinstance(event, (TextMessage, BytesMessage)):
                    data = event.data.encode("utf-8") if isinstance(event, TextMessage) else event.data
                    message_bytes += len(data)
                    if message_bytes > 16 * 1024 * 1024 or len(text_parts) + len(byte_parts) >= 4096:
                        await send({"type": "websocket.close", "code": 1009})
                        return True
                    if event.message_finished:
                        message_bytes = 0
                if isinstance(event, TextMessage):
                    text_parts.append(event.data)
                    if event.message_finished:
                        payload = "".join(text_parts)
                        text_parts.clear()
                        try:
                            await send({"type": "websocket.send", "text": payload})
                        except Exception:
                            return True
                elif isinstance(event, BytesMessage):
                    byte_parts.append(bytes(event.data))
                    if event.message_finished:
                        payload = b"".join(byte_parts)
                        byte_parts.clear()
                        try:
                            await send({"type": "websocket.send", "bytes": payload})
                        except Exception:
                            return True
                elif isinstance(event, Ping):
                    try:
                        out = ws.send(event.response())
                        if out:
                            await stream.write(out)
                    except Exception:
                        return True
                elif isinstance(event, CloseConnection):
                    code = close_code(event.code, 1011)
                    reason = event.reason or ""
                    try:
                        await send({"type": "websocket.close", "code": code, "reason": reason})
                    except Exception:
                        pass
                    try:
                        out = ws.send(event.response())
                        if out:
                            await stream.write(out)
                    except Exception:
                        pass
                    return True
                elif isinstance(event, Pong):
                    continue
            return False

        async def client_to_sandbox() -> None:
            try:
                while True:
                    message = await receive()
                    message_type = message.get("type") if isinstance(message, dict) else None
                    if message_type == "websocket.receive":
                        try:
                            if message.get("text") is not None:
                                out = ws.send(TextMessage(data=message["text"]))
                            else:
                                out = ws.send(BytesMessage(data=bytes(message.get("bytes") or b"")))
                        except (WSLocalProtocolError, TypeError):
                            return
                        if out:
                            await stream.write(out)
                    elif message_type == "websocket.disconnect":
                        code = close_code(message.get("code"), 1000)
                        try:
                            out = ws.send(CloseConnection(code=code))
                            if out:
                                await stream.write(out)
                        except Exception:
                            pass
                        return
            except asyncio.CancelledError:
                raise
            except Exception:
                return

        async def sandbox_to_client() -> None:
            try:
                if await handle(initial_events):
                    return
                while True:
                    try:
                        chunk = await stream.read(65536)
                    except asyncio.CancelledError:
                        raise
                    except Exception:
                        chunk = b""
                    if not chunk:
                        try:
                            ws.receive_data(None)
                            events = list(ws.events())
                        except Exception:
                            events = []
                        if not await handle(events):
                            with contextlib.suppress(Exception):
                                await send({"type": "websocket.close", "code": 1011})
                        return
                    try:
                        ws.receive_data(chunk)
                        events = list(ws.events())
                    except Exception:
                        with contextlib.suppress(Exception):
                            await send({"type": "websocket.close", "code": 1011})
                        return
                    if await handle(events):
                        return
            except asyncio.CancelledError:
                raise
            except Exception:
                return

        client_task = asyncio.create_task(client_to_sandbox())
        sandbox_task = asyncio.create_task(sandbox_to_client())
        try:
            done, pending = await asyncio.wait(
                {client_task, sandbox_task},
                return_when=asyncio.FIRST_COMPLETED,
            )
            for task in pending:
                task.cancel()
            await asyncio.gather(*pending, return_exceptions=True)
            for task in done:
                if not task.cancelled():
                    with contextlib.suppress(Exception):
                        task.exception()
        finally:
            for task in (client_task, sandbox_task):
                if not task.done():
                    task.cancel()
            await asyncio.gather(client_task, sandbox_task, return_exceptions=True)
