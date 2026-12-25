"""Web app proxy for sandbox ports on p<port>-<name>.localhost hosts."""
from __future__ import annotations

import asyncio
import contextlib
import json
import re
from typing import Any
from urllib.parse import quote, unquote_plus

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
from wsproto.utilities import RemoteProtocolError as WSRemoteProtocolError

from scuti_forge import (
    NAME_RE,
    BackendDown,
    Exists,
    Forge,
    ForgeError,
    Invalid,
    LimitReached,
    NotFound,
)
from scuti_forge.backend import Stream

from .webkeys import WebKeys

COOKIE_NAME = "forge_key"
COOKIE_NAME_BYTES = b"forge_key"
NO_LISTENER_MESSAGE = "Nothing is listening on that port"
HOP_BY_HOP = frozenset({
    b"connection",
    b"keep-alive",
    b"proxy-authenticate",
    b"proxy-authorization",
    b"proxy-connection",
    b"te",
    b"trailer",
    b"transfer-encoding",
    b"upgrade",
})
NO_BODY_METHODS = frozenset({b"GET", b"HEAD", b"DELETE", b"OPTIONS", b"TRACE", b"CONNECT"})
NAME_PATTERN = re.compile(NAME_RE)


class _BadHost(Exception):
    """A Host header that names a proxy host but fails validation."""


def _as_bytes(value: Any) -> bytes:
    if isinstance(value, bytes):
        return value
    if isinstance(value, (bytearray, memoryview)):
        return bytes(value)
    return str(value).encode("latin-1")


def _scope_headers(scope: dict[str, Any]) -> list[tuple[bytes, bytes]]:
    return [(_as_bytes(name).lower(), _as_bytes(value)) for name, value in scope.get("headers", ())]


def _error_body(message: str) -> bytes:
    return json.dumps({"error": message}).encode("utf-8")


async def _send_error(send, status: int, message: str) -> None:
    body = _error_body(message)
    headers = [
        (b"content-type", b"application/json"),
        (b"content-length", str(len(body)).encode("ascii")),
        (b"cache-control", b"no-store"),
    ]
    await send({"type": "http.response.start", "status": status, "headers": headers})
    await send({"type": "http.response.body", "body": body, "more_body": False})


async def _send_redirect(send, location: bytes, key: str) -> None:
    cookie = f"{COOKIE_NAME}={key}; Path=/; HttpOnly; SameSite=Lax".encode("ascii")
    headers = [
        (b"location", location),
        (b"referrer-policy", b"no-referrer"),
        (b"set-cookie", cookie),
        (b"content-length", b"0"),
        (b"cache-control", b"no-store"),
    ]
    await send({"type": "http.response.start", "status": 302, "headers": headers})
    await send({"type": "http.response.body", "body": b"", "more_body": False})


async def _close_stream(stream: Stream) -> None:
    with contextlib.suppress(Exception):
        await stream.close()


def _iter_cookies(headers: list[tuple[bytes, bytes]]):
    for name, value in headers:
        if name.lower() != b"cookie":
            continue
        for part in value.split(b";"):
            part = part.strip()
            if not part:
                continue
            cookie_name, _, cookie_value = part.partition(b"=")
            cookie_name = cookie_name.strip()
            cookie_value = cookie_value.strip()
            if len(cookie_value) >= 2 and cookie_value[:1] == b'"' and cookie_value[-1:] == b'"':
                cookie_value = cookie_value[1:-1]
            yield cookie_name, cookie_value


def _forwarded_cookies(headers: list[tuple[bytes, bytes]]) -> bytes | None:
    kept: list[bytes] = []
    for name, value in headers:
        if name.lower() != b"cookie":
            continue
        for part in value.split(b";"):
            part = part.strip()
            if not part:
                continue
            cookie_name = part.partition(b"=")[0].strip()
            if cookie_name.lower() == COOKIE_NAME_BYTES:
                continue
            kept.append(part)
    if not kept:
        return None
    return b"; ".join(kept)


def _has_valid_cookie(keys: WebKeys, headers: list[tuple[bytes, bytes]], name: str, port: int) -> bool:
    for cookie_name, cookie_value in _iter_cookies(headers):
        if cookie_name.lower() != COOKIE_NAME_BYTES:
            continue
        try:
            value = cookie_value.decode("latin-1")
        except Exception:
            continue
        if keys.check(value, name, port):
            return True
    return False


def _connection_tokens(headers: list[tuple[bytes, bytes]]) -> set[bytes]:
    tokens: set[bytes] = set()
    for name, value in headers:
        if name.lower() != b"connection":
            continue
        for token in value.split(b","):
            token = token.strip().lower()
            if token:
                tokens.add(token)
    return tokens


def _scope_query(scope: dict[str, Any]) -> bytes:
    query = scope.get("query_string", b"") or b""
    return _as_bytes(query)


def _forge_key_query(scope: dict[str, Any]) -> tuple[bool, str]:
    found = False
    value = ""
    for part in _scope_query(scope).split(b"&"):
        if not part:
            continue
        raw_key, _, raw_value = part.partition(b"=")
        key = unquote_plus(raw_key.decode("utf-8", "replace"))
        if key == COOKIE_NAME:
            if not found:
                found = True
                value = unquote_plus(raw_value.decode("utf-8", "replace"))
    return found, value


def _strip_forge_key_query(scope: dict[str, Any]) -> bytes:
    kept: list[bytes] = []
    for part in _scope_query(scope).split(b"&"):
        if not part:
            continue
        raw_key = part.partition(b"=")[0]
        key = unquote_plus(raw_key.decode("utf-8", "replace"))
        if key == COOKIE_NAME:
            continue
        kept.append(part)
    return b"&".join(kept)


def _redirect_target(scope: dict[str, Any]) -> bytes | None:
    raw = scope.get("raw_path")
    path: bytes | None = None
    if isinstance(raw, (bytes, bytearray)) and raw:
        candidate = bytes(raw)
        try:
            candidate.decode("ascii")
            path = candidate
        except UnicodeDecodeError:
            path = None
    elif raw:
        path = _as_bytes(raw)
    if path is None:
        raw_path = scope.get("path", "/") or "/"
        path = quote(raw_path, safe="/:@!$&'()*+,;=-._~%").encode("ascii")
    if not path.startswith(b"/"):
        path = b"/" + path
    query = _strip_forge_key_query(scope)
    url = path + (b"?" + query if query else b"")
    if path.startswith(b"//") or b"\\" in path or any(byte <= 32 or byte >= 127 for byte in url):
        return None
    return url


def _parse_proxy_host(host_value: str) -> tuple[str, int] | None:
    value = host_value.strip()
    if not value or value.startswith("["):
        return None
    if value.count(":") > 1:
        return None
    if ":" in value:
        hostname, _, external_port = value.partition(":")
    else:
        hostname, external_port = value, None
    lower = hostname.lower()
    if not lower.endswith(".localhost"):
        return None
    label = lower[: -len(".localhost")]
    if not label or "." in label or not label.startswith("p"):
        return None
    if external_port is not None:
        if not external_port.isascii() or not external_port.isdigit() or len(external_port) > 5:
            raise _BadHost("Invalid host")
        ext = int(external_port)
        if not 1 <= ext <= 65535:
            raise _BadHost("Invalid host")
    rest = label[1:]
    port_text, separator, name = rest.partition("-")
    if not separator or not port_text or not name:
        raise _BadHost("Invalid host")
    if not port_text.isascii() or not port_text.isdigit() or len(port_text) > 5:
        raise _BadHost("Invalid port")
    port = int(port_text)
    if not 1 <= port <= 65535:
        raise _BadHost("Invalid port")
    if NAME_PATTERN.fullmatch(name) is None:
        raise _BadHost("Invalid sandbox name")
    return name, port


def _status_for(error: ForgeError) -> int:
    if isinstance(error, Invalid):
        return 400
    if isinstance(error, NotFound):
        return 404
    if isinstance(error, Exists):
        return 409
    if isinstance(error, LimitReached):
        return 429
    if isinstance(error, BackendDown):
        return 503
    return 502


def _request_framing(headers: list[tuple[bytes, bytes]], method: bytes) -> tuple[int | None, bool]:
    content_lengths: list[bytes] = []
    transfer_encoding = []
    for name, value in headers:
        lname = name.lower()
        if lname == b"content-length":
            content_lengths.append(value.strip())
        elif lname == b"transfer-encoding":
            transfer_encoding.append(value.strip().lower())
    if transfer_encoding and transfer_encoding != [b"chunked"]:
        raise Invalid("Bad request")
    if content_lengths:
        if transfer_encoding or len(content_lengths) != 1:
            raise Invalid("Bad request")
        raw = content_lengths[0]
        if not raw.isascii() or not raw.isdigit() or len(raw) > 18:
            raise Invalid("Bad request")
        return int(raw), False
    return None, bool(transfer_encoding) or method not in NO_BODY_METHODS


def _forward_request_headers(
    headers: list[tuple[bytes, bytes]],
    host_bytes: bytes,
    content_length: int | None,
    chunked: bool,
) -> list[tuple[bytes, bytes]]:
    tokens = _connection_tokens(headers)
    out: list[tuple[bytes, bytes]] = []
    for name, value in headers:
        lname = name.lower()
        if lname in HOP_BY_HOP or lname in tokens:
            continue
        if lname in (b"host", b"content-length", b"transfer-encoding", b"cookie"):
            continue
        out.append((lname, value))
    cookie = _forwarded_cookies(headers)
    if cookie:
        out.append((b"cookie", cookie))
    out.append((b"host", host_bytes))
    if content_length is not None:
        out.append((b"content-length", str(content_length).encode("ascii")))
    elif chunked:
        out.append((b"transfer-encoding", b"chunked"))
    return out


def _is_forge_set_cookie(value: bytes) -> bool:
    name = value.split(b"=", 1)[0].strip().strip(b'"').lower()
    return name == COOKIE_NAME_BYTES


def _response_headers(headers) -> list[tuple[bytes, bytes]]:
    pairs = [(_as_bytes(name).lower(), _as_bytes(value)) for name, value in headers]
    tokens = _connection_tokens(pairs)
    out: list[tuple[bytes, bytes]] = []
    for name, value in pairs:
        if name in HOP_BY_HOP or name in tokens:
            continue
        if name == b"set-cookie" and _is_forge_set_cookie(value):
            continue
        out.append((name, value))
    return out


def _origin_target(scope: dict[str, Any]) -> bytes:
    raw = scope.get("raw_path")
    if isinstance(raw, (bytes, bytearray)) and raw:
        path = bytes(raw)
    elif raw:
        path = _as_bytes(raw)
    else:
        raw_path = scope.get("path", "/") or "/"
        path = quote(raw_path, safe="/:@!$&'()*+,;=-._~%").encode("ascii")
    if not path.startswith(b"/"):
        path = b"/" + path
    query = _scope_query(scope)
    if query:
        path += b"?" + query
    return path


def _ws_forward_headers(
    headers: list[tuple[bytes, bytes]],
) -> tuple[list[tuple[bytes, bytes]], list[str]]:
    tokens = _connection_tokens(headers)
    skip = frozenset({
        b"host",
        b"upgrade",
        b"connection",
        b"sec-websocket-key",
        b"sec-websocket-version",
        b"sec-websocket-extensions",
        b"content-length",
        b"transfer-encoding",
        b"expect",
    })
    out: list[tuple[bytes, bytes]] = []
    subprotocols: list[str] = []
    cookies: list[bytes] = []
    for name, value in headers:
        lname = name.lower()
        if lname in HOP_BY_HOP or lname in tokens:
            continue
        if lname == b"sec-websocket-protocol":
            for part in value.decode("latin-1").split(","):
                item = part.strip()
                if item:
                    subprotocols.append(item)
            continue
        if lname == b"cookie":
            for part in value.split(b";"):
                part = part.strip()
                if not part:
                    continue
                if part.partition(b"=")[0].strip().lower() == COOKIE_NAME_BYTES:
                    continue
                cookies.append(part)
            continue
        if lname in skip:
            continue
        out.append((lname, value))
    if cookies:
        out.append((b"cookie", b"; ".join(cookies)))
    return out, subprotocols


def _ws_target(scope: dict[str, Any]) -> str:
    raw = scope.get("raw_path")
    path: str | None = None
    if isinstance(raw, (bytes, bytearray)) and raw:
        try:
            path = bytes(raw).decode("ascii")
        except UnicodeDecodeError:
            path = quote(bytes(raw).decode("latin-1"), safe="/:@!$&'()*+,;=-._~%")
    elif raw:
        path = str(raw)
    if path is None:
        raw_path = scope.get("path", "/") or "/"
        path = quote(raw_path, safe="/:@!$&'()*+,;=-._~%")
    if not path.startswith("/"):
        path = "/" + path
    query = _strip_forge_key_query(scope)
    if query:
        try:
            path += "?" + query.decode("ascii")
        except UnicodeDecodeError:
            path += "?" + quote(query.decode("latin-1"), safe="=&%:@!$'()*+,;=-._~?/")
    return path


def _close_code(value: Any, default: int) -> int:
    if isinstance(value, bool):
        return default
    try:
        code = int(value)
    except (TypeError, ValueError):
        return default
    if code in (1000, 1001, 1002, 1003, 1007, 1008, 1009, 1010, 1011, 1012, 1013, 1014):
        return code
    if 3000 <= code <= 4999:
        return code
    return default


async def _send_ws_denial(scope: dict[str, Any], send, status: int, message: str) -> None:
    extensions = scope.get("extensions") or {}
    if "websocket.http.response" in extensions:
        body = _error_body(message)
        headers = [
            (b"content-type", b"application/json"),
            (b"content-length", str(len(body)).encode("ascii")),
            (b"cache-control", b"no-store"),
        ]
        with contextlib.suppress(Exception):
            await send({"type": "websocket.http.response.start", "status": status, "headers": headers})
            await send({"type": "websocket.http.response.body", "body": body, "more_body": False})
        return
    code = 1008 if status in (401, 403) else 1011
    with contextlib.suppress(Exception):
        await send({"type": "websocket.close", "code": code, "reason": message[:120]})


async def _deny_websocket(scope: dict[str, Any], receive, send, status: int, message: str) -> None:
    try:
        event = await receive()
    except Exception:
        return
    if not isinstance(event, dict) or event.get("type") != "websocket.connect":
        return
    await _send_ws_denial(scope, send, status, message)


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


class AppProxy:
    """ASGI middleware that proxies sandbox web apps and passes other hosts through."""

    def __init__(self, app, forge: Forge, keys: WebKeys) -> None:
        self.app = app
        self.forge = forge
        self.keys = keys

    def __getattr__(self, name: str):
        return getattr(self.app, name)

    async def __call__(self, scope, receive, send) -> None:
        scope_type = scope.get("type")
        if scope_type not in ("http", "websocket"):
            await self.app(scope, receive, send)
            return
        headers = _scope_headers(scope)
        host_values = [value for name, value in headers if name == b"host"]
        if len(host_values) > 1:
            await self._reject_scope(scope, receive, send, 400, "Bad request")
            return
        host_bytes = host_values[0].strip() if host_values else b""
        try:
            parsed = _parse_proxy_host(host_bytes.decode("latin-1"))
        except _BadHost as exc:
            await self._reject_scope(scope, receive, send, 400, str(exc))
            return
        if parsed is None:
            await self.app(scope, receive, send)
            return
        name, port = parsed
        if scope_type == "http":
            await self._handle_http(scope, receive, send, headers, host_bytes, name, port)
        else:
            await self._handle_websocket(scope, receive, send, headers, host_bytes, name, port)

    async def _reject_scope(self, scope, receive, send, status: int, message: str) -> None:
        if scope.get("type") == "http":
            await _send_error(send, status, message)
        else:
            await _deny_websocket(scope, receive, send, status, message)

    async def _handle_http(
        self,
        scope: dict[str, Any],
        receive,
        send,
        headers: list[tuple[bytes, bytes]],
        host_bytes: bytes,
        name: str,
        port: int,
    ) -> None:
        found_key, key_value = _forge_key_query(scope)
        if found_key:
            if not self.keys.check(key_value, name, port):
                await _send_error(send, 401, "Unauthorized")
                return
            location = _redirect_target(scope)
            if location is None:
                await _send_error(send, 400, "Bad request")
                return
            await _send_redirect(send, location, key_value)
            return
        if not _has_valid_cookie(self.keys, headers, name, port):
            await _send_error(send, 401, "Unauthorized")
            return
        await self._proxy_http(scope, receive, send, name, port, headers, host_bytes)

    async def _proxy_http(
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
            await _send_error(send, 405, "Method not allowed")
            return
        try:
            method_bytes = method.encode("ascii")
            content_length, chunked = _request_framing(headers, method_bytes)
            forward_headers = _forward_request_headers(headers, host_bytes, content_length, chunked)
            target = _origin_target(scope)
            connection = h11.Connection(h11.CLIENT)
            head = connection.send(
                h11.Request(method=method_bytes, target=target, headers=forward_headers)
            ) or b""
        except (Invalid, UnicodeError, h11.LocalProtocolError):
            await _send_error(send, 400, "Bad request")
            return
        try:
            async with self.forge.hold(name):
                try:
                    stream = await self.forge.connect(name, port)
                except ForgeError as exc:
                    await _send_error(send, _status_for(exc), str(exc))
                    return
                except asyncio.CancelledError:
                    raise
                except Exception:
                    await _send_error(send, 502, NO_LISTENER_MESSAGE)
                    return
                try:
                    try:
                        if head:
                            await stream.write(head)
                    except asyncio.CancelledError:
                        raise
                    except Exception:
                        await _send_error(send, 502, NO_LISTENER_MESSAGE)
                        return
                    await self._http_exchange(connection, stream, receive, send)
                finally:
                    await _close_stream(stream)
        except ForgeError as exc:
            await _send_error(send, _status_for(exc), str(exc))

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
                        await _send_error(send, *failure)
                    return
                try:
                    event = connection.next_event()
                except (h11.RemoteProtocolError, h11.LocalProtocolError):
                    if not started:
                        await _send_error(send, 502, NO_LISTENER_MESSAGE)
                    return
                if event is h11.NEED_DATA:
                    try:
                        chunk = await _read_or_disconnect(stream, stopped)
                    except Exception:
                        if not started:
                            await _send_error(send, 502, NO_LISTENER_MESSAGE)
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
                                await _send_error(send, 502, NO_LISTENER_MESSAGE)
                            return
                    continue
                if event is h11.PAUSED:
                    if not started:
                        await _send_error(send, 502, NO_LISTENER_MESSAGE)
                    return
                if isinstance(event, h11.InformationalResponse):
                    if event.status_code == 101:
                        if not started:
                            await _send_error(send, 502, NO_LISTENER_MESSAGE)
                        return
                    continue
                if isinstance(event, h11.Response):
                    if started:
                        return
                    started = True
                    await send({
                        "type": "http.response.start",
                        "status": int(event.status_code),
                        "headers": _response_headers(event.headers),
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
                        await _send_error(send, 502, NO_LISTENER_MESSAGE)
                        return
                    await send({"type": "http.response.body", "body": b"", "more_body": False})
                    return
                if isinstance(event, h11.ConnectionClosed):
                    if not started:
                        await _send_error(send, 502, NO_LISTENER_MESSAGE)
                    return
        except asyncio.CancelledError:
            raise
        except Exception:
            return
        finally:
            pump_task.cancel()
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await pump_task

    async def _handle_websocket(
        self,
        scope: dict[str, Any],
        receive,
        send,
        headers: list[tuple[bytes, bytes]],
        host_bytes: bytes,
        name: str,
        port: int,
    ) -> None:
        found_key, key_value = _forge_key_query(scope)
        if found_key:
            authorized = self.keys.check(key_value, name, port)
        else:
            authorized = _has_valid_cookie(self.keys, headers, name, port)
        if not authorized:
            await _deny_websocket(scope, receive, send, 401, "Unauthorized")
            return
        origins = [value for header, value in headers if header == b"origin"]
        scheme = b"https" if scope.get("scheme") == "wss" else b"http"
        if origins and origins != [scheme + b"://" + host_bytes.lower()]:
            await _deny_websocket(scope, receive, send, 403, "Origin not allowed")
            return
        await self._proxy_websocket(scope, receive, send, name, port, headers, host_bytes)

    async def _proxy_websocket(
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
                    await _send_ws_denial(scope, send, _status_for(exc), str(exc))
                    return
                except asyncio.CancelledError:
                    raise
                except Exception:
                    await _send_ws_denial(scope, send, 502, NO_LISTENER_MESSAGE)
                    return
                try:
                    await self._websocket_session(scope, stream, receive, send, headers, host_bytes, name, port)
                finally:
                    await _close_stream(stream)
        except ForgeError as exc:
            await _send_ws_denial(scope, send, _status_for(exc), str(exc))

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
        extra_headers, subprotocols = _ws_forward_headers(headers)
        host = host_bytes.decode("latin-1") or f"p{port}-{name}.localhost"
        try:
            target = _ws_target(scope)
            ws = WSConnection(ConnectionType.CLIENT)
            request_bytes = ws.send(WSRequest(
                host=host,
                target=target,
                subprotocols=subprotocols,
                extra_headers=extra_headers,
            ))
        except (WSLocalProtocolError, UnicodeError, h11.LocalProtocolError):
            await _send_ws_denial(scope, send, 400, "Bad request")
            return
        except Exception:
            await _send_ws_denial(scope, send, 502, NO_LISTENER_MESSAGE)
            return
        try:
            await stream.write(request_bytes)
        except asyncio.CancelledError:
            raise
        except Exception:
            await _send_ws_denial(scope, send, 502, NO_LISTENER_MESSAGE)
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
                await _send_ws_denial(scope, send, 502, NO_LISTENER_MESSAGE)
                return
            try:
                ws.receive_data(chunk)
                events = list(ws.events())
            except Exception:
                await _send_ws_denial(scope, send, 502, NO_LISTENER_MESSAGE)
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
            await _send_ws_denial(scope, send, status, "Connection rejected")
            return

        assert accepted is not None
        accept_message: dict[str, Any] = {"type": "websocket.accept"}
        if accepted.subprotocol:
            accept_message["subprotocol"] = accepted.subprotocol
        accept_headers = _ws_accept_headers(accepted.extra_headers)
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
                    code = _close_code(event.code, 1011)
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
                        code = _close_code(message.get("code"), 1000)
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


def _ws_accept_headers(extra_headers) -> list[tuple[bytes, bytes]]:
    if not extra_headers:
        return []
    pairs = [(_as_bytes(name).lower(), _as_bytes(value)) for name, value in extra_headers]
    tokens = _connection_tokens(pairs)
    out: list[tuple[bytes, bytes]] = []
    for name, value in pairs:
        if name in HOP_BY_HOP or name in tokens:
            continue
        if name == b"set-cookie" and _is_forge_set_cookie(value):
            continue
        out.append((name, value))
    return out
