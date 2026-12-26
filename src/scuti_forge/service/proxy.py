"""Web app proxy for sandbox ports on p<port>-<name>.<domain> hosts."""
from __future__ import annotations

from collections.abc import Callable
from typing import Any

from scuti_forge import Forge

from .proxy_answers import deny_websocket, send_error, send_redirect
from .proxy_headers import forge_key_query, has_valid_cookie, redirect_target, scope_headers
from .proxy_host import BadHost, parse_proxy_host
from .proxy_http import HttpProxy
from .proxy_ws import WebSocketProxy
from .webkeys import WebKeys


class AppProxy:
    """ASGI middleware that proxies sandbox web apps and passes other hosts through."""

    def __init__(self, app, forge: Forge, keys: WebKeys, domain: Callable[[], str] = str) -> None:
        self.app = app
        self.forge = forge
        self.keys = keys
        self._domain = domain
        self._http = HttpProxy(forge)
        self._websocket = WebSocketProxy(forge)

    def __getattr__(self, name: str):
        return getattr(self.app, name)

    async def __call__(self, scope, receive, send) -> None:
        scope_type = scope.get("type")
        if scope_type not in ("http", "websocket"):
            await self.app(scope, receive, send)
            return
        headers = scope_headers(scope)
        host_values = [value for name, value in headers if name == b"host"]
        if len(host_values) > 1:
            await self._reject_scope(scope, receive, send, 400, "Bad request")
            return
        host_bytes = host_values[0].strip() if host_values else b""
        try:
            parsed = parse_proxy_host(host_bytes.decode("latin-1"), self._domain())
        except BadHost as exc:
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
            await send_error(send, status, message)
        else:
            await deny_websocket(scope, receive, send, status, message)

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
        found_key, key_value = forge_key_query(scope)
        if found_key:
            if not self.keys.check(key_value, name, port):
                await send_error(send, 401, "Unauthorized")
                return
            location = redirect_target(scope)
            if location is None:
                await send_error(send, 400, "Bad request")
                return
            await send_redirect(send, location, key_value)
            return
        if not has_valid_cookie(self.keys, headers, name, port):
            await send_error(send, 401, "Unauthorized")
            return
        await self._http.run(scope, receive, send, name, port, headers, host_bytes)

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
        found_key, key_value = forge_key_query(scope)
        if found_key:
            authorized = self.keys.check(key_value, name, port)
        else:
            authorized = has_valid_cookie(self.keys, headers, name, port)
        if not authorized:
            await deny_websocket(scope, receive, send, 401, "Unauthorized")
            return
        origins = [value for header, value in headers if header == b"origin"]
        scheme = b"https" if scope.get("scheme") == "wss" else b"http"
        if origins and origins != [scheme + b"://" + host_bytes.lower()]:
            await deny_websocket(scope, receive, send, 403, "Origin not allowed")
            return
        await self._websocket.run(scope, receive, send, name, port, headers, host_bytes)
