"""Answers that the proxy gives itself."""
from __future__ import annotations

import contextlib
import json
from typing import Any

from scuti_forge import BackendDown, Busy, Exists, ForgeError, Invalid, LimitReached, NotFound
from scuti_forge.backend import Stream

from .proxy_headers import COOKIE_NAME

NO_LISTENER_MESSAGE = "Nothing is listening on that port"


def error_body(message: str) -> bytes:
    return json.dumps({"error": message}).encode("utf-8")


async def send_error(send, status: int, message: str) -> None:
    body = error_body(message)
    headers = [
        (b"content-type", b"application/json"),
        (b"content-length", str(len(body)).encode("ascii")),
        (b"cache-control", b"no-store"),
    ]
    await send({"type": "http.response.start", "status": status, "headers": headers})
    await send({"type": "http.response.body", "body": body, "more_body": False})


async def send_redirect(send, location: bytes, key: str) -> None:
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


async def close_stream(stream: Stream) -> None:
    with contextlib.suppress(Exception):
        await stream.close()


def status_for(error: ForgeError) -> int:
    if isinstance(error, Invalid):
        return 400
    if isinstance(error, NotFound):
        return 404
    if isinstance(error, (Exists, Busy)):
        return 409
    if isinstance(error, LimitReached):
        return 429
    if isinstance(error, BackendDown):
        return 503
    return 502


def close_code(value: Any, default: int) -> int:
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


async def send_ws_denial(scope: dict[str, Any], send, status: int, message: str) -> None:
    extensions = scope.get("extensions") or {}
    if "websocket.http.response" in extensions:
        body = error_body(message)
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


async def deny_websocket(scope: dict[str, Any], receive, send, status: int, message: str) -> None:
    try:
        event = await receive()
    except Exception:
        return
    if not isinstance(event, dict) or event.get("type") != "websocket.connect":
        return
    await send_ws_denial(scope, send, status, message)
