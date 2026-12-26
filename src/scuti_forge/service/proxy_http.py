"""One HTTP request to a web app inside a sandbox."""
from __future__ import annotations

import asyncio
import contextlib
from typing import Any

import h11

from scuti_forge import Forge, ForgeError, Invalid
from scuti_forge.backend import Stream

from .proxy_answers import NO_LISTENER_MESSAGE
from .proxy_answers import close_stream, send_error, status_for
from .proxy_headers import forward_request_headers, origin_target, request_framing, response_headers


async def _read_or_disconnect(stream: Stream, disconnected: asyncio.Event) -> bytes:
    if disconnected.is_set():
        return b""
    read_task = asyncio.create_task(stream.read(65536))
    disconnect_task = asyncio.create_task(disconnected.wait())
    try:
        done, _ = await asyncio.wait(
            {read_task, disconnect_task},
            return_when=asyncio.FIRST_COMPLETED,
        )
        if disconnect_task in done:
            read_task.cancel()
            with contextlib.suppress(BaseException):
                await read_task
            return b""
        disconnect_task.cancel()
        with contextlib.suppress(BaseException):
            await disconnect_task
        return read_task.result()
    finally:
        for task in (read_task, disconnect_task):
            if not task.done():
                task.cancel()
        with contextlib.suppress(BaseException):
            await asyncio.gather(read_task, disconnect_task, return_exceptions=True)


class HttpProxy:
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
        method = str(scope.get("method", "GET")).upper()
        if method == "CONNECT":
            await send_error(send, 405, "Method not allowed")
            return
        try:
            method_bytes = method.encode("ascii")
            content_length, chunked = request_framing(headers, method_bytes)
            forward_headers = forward_request_headers(headers, host_bytes, content_length, chunked)
            target = origin_target(scope)
            connection = h11.Connection(h11.CLIENT)
            head = connection.send(
                h11.Request(method=method_bytes, target=target, headers=forward_headers)
            ) or b""
        except (Invalid, UnicodeError, h11.LocalProtocolError):
            await send_error(send, 400, "Bad request")
            return
        try:
            async with self.forge.hold(name):
                try:
                    stream = await self.forge.connect(name, port)
                except ForgeError as exc:
                    await send_error(send, status_for(exc), str(exc))
                    return
                except asyncio.CancelledError:
                    raise
                except Exception:
                    await send_error(send, 502, NO_LISTENER_MESSAGE)
                    return
                try:
                    try:
                        if head:
                            await stream.write(head)
                    except asyncio.CancelledError:
                        raise
                    except Exception:
                        await send_error(send, 502, NO_LISTENER_MESSAGE)
                        return
                    await self._http_exchange(connection, stream, receive, send)
                finally:
                    await close_stream(stream)
        except ForgeError as exc:
            await send_error(send, status_for(exc), str(exc))

    async def _http_exchange(self, connection: h11.Connection, stream: Stream, receive, send) -> None:
        stopped = asyncio.Event()
        started = False
        failure = None

        async def pump_request() -> None:
            nonlocal failure
            request_done = False
            try:
                while True:
                    message = await receive()
                    if message.get("type") == "http.disconnect":
                        stopped.set()
                        return
                    if request_done or message.get("type") != "http.request":
                        continue
                    body = message.get("body") or b""
                    if body:
                        out = connection.send(h11.Data(data=body))
                        if out:
                            await stream.write(out)
                    if not message.get("more_body", False):
                        out = connection.send(h11.EndOfMessage())
                        if out:
                            await stream.write(out)
                        request_done = True
            except h11.LocalProtocolError:
                failure = (400, "Bad request")
                stopped.set()
            except Exception:
                failure = (502, NO_LISTENER_MESSAGE)
                stopped.set()

        pump_task = asyncio.create_task(pump_request())
        try:
            while True:
                if stopped.is_set():
                    if failure is not None and not started:
                        await send_error(send, *failure)
                    return
                try:
                    event = connection.next_event()
                except (h11.RemoteProtocolError, h11.LocalProtocolError):
                    if not started:
                        await send_error(send, 502, NO_LISTENER_MESSAGE)
                    return
                if event is h11.NEED_DATA:
                    try:
                        chunk = await _read_or_disconnect(stream, stopped)
                    except Exception:
                        if not started:
                            await send_error(send, 502, NO_LISTENER_MESSAGE)
                        return
                    if stopped.is_set():
                        continue
                    if not chunk:
                        try:
                            connection.receive_data(b"")
                        except Exception:
                            pass
                    else:
                        try:
                            connection.receive_data(chunk)
                        except (h11.RemoteProtocolError, RuntimeError):
                            if not started:
                                await send_error(send, 502, NO_LISTENER_MESSAGE)
                            return
                    continue
                if event is h11.PAUSED:
                    if not started:
                        await send_error(send, 502, NO_LISTENER_MESSAGE)
                    return
                if isinstance(event, h11.InformationalResponse):
                    if event.status_code == 101:
                        if not started:
                            await send_error(send, 502, NO_LISTENER_MESSAGE)
                        return
                    continue
                if isinstance(event, h11.Response):
                    if started:
                        return
                    started = True
                    await send({
                        "type": "http.response.start",
                        "status": int(event.status_code),
                        "headers": response_headers(event.headers),
                    })
                    continue
                if isinstance(event, h11.Data):
                    if started and event.data:
                        await send({
                            "type": "http.response.body",
                            "body": bytes(event.data),
                            "more_body": True,
                        })
                    continue
                if isinstance(event, h11.EndOfMessage):
                    if not started:
                        await send_error(send, 502, NO_LISTENER_MESSAGE)
                        return
                    await send({"type": "http.response.body", "body": b"", "more_body": False})
                    return
                if isinstance(event, h11.ConnectionClosed):
                    if not started:
                        await send_error(send, 502, NO_LISTENER_MESSAGE)
                    return
        except asyncio.CancelledError:
            raise
        except Exception:
            return
        finally:
            pump_task.cancel()
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await pump_task
