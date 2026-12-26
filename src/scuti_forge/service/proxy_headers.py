"""Headers, cookies and targets of proxied requests; the web key never reaches the sandbox."""
from __future__ import annotations

from typing import Any
from urllib.parse import quote, unquote_plus

from scuti_forge import Invalid

from .sessions import SESSION_COOKIE
from .webkeys import WebKeys

COOKIE_NAME = "forge_key"
COOKIE_NAME_BYTES = b"forge_key"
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


def as_bytes(value: Any) -> bytes:
    if isinstance(value, bytes):
        return value
    if isinstance(value, (bytearray, memoryview)):
        return bytes(value)
    return str(value).encode("latin-1")


def scope_headers(scope: dict[str, Any]) -> list[tuple[bytes, bytes]]:
    return [(as_bytes(name).lower(), as_bytes(value)) for name, value in scope.get("headers", ())]


def iter_cookies(headers: list[tuple[bytes, bytes]]):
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


def forwarded_cookies(headers: list[tuple[bytes, bytes]]) -> bytes | None:
    kept: list[bytes] = []
    for name, value in headers:
        if name.lower() != b"cookie":
            continue
        for part in value.split(b";"):
            part = part.strip()
            if not part:
                continue
            cookie_name = part.partition(b"=")[0].strip()
            if cookie_name.lower() in (COOKIE_NAME_BYTES, SESSION_COOKIE.encode()):
                continue
            kept.append(part)
    if not kept:
        return None
    return b"; ".join(kept)


def has_valid_cookie(keys: WebKeys, headers: list[tuple[bytes, bytes]], name: str, port: int) -> bool:
    for cookie_name, cookie_value in iter_cookies(headers):
        if cookie_name.lower() != COOKIE_NAME_BYTES:
            continue
        try:
            value = cookie_value.decode("latin-1")
        except Exception:
            continue
        if keys.check(value, name, port):
            return True
    return False


def connection_tokens(headers: list[tuple[bytes, bytes]]) -> set[bytes]:
    tokens: set[bytes] = set()
    for name, value in headers:
        if name.lower() != b"connection":
            continue
        for token in value.split(b","):
            token = token.strip().lower()
            if token:
                tokens.add(token)
    return tokens


def scope_query(scope: dict[str, Any]) -> bytes:
    query = scope.get("query_string", b"") or b""
    return as_bytes(query)


def forge_key_query(scope: dict[str, Any]) -> tuple[bool, str]:
    found = False
    value = ""
    for part in scope_query(scope).split(b"&"):
        if not part:
            continue
        raw_key, _, raw_value = part.partition(b"=")
        key = unquote_plus(raw_key.decode("utf-8", "replace"))
        if key == COOKIE_NAME:
            if not found:
                found = True
                value = unquote_plus(raw_value.decode("utf-8", "replace"))
    return found, value


def strip_forge_key_query(scope: dict[str, Any]) -> bytes:
    kept: list[bytes] = []
    for part in scope_query(scope).split(b"&"):
        if not part:
            continue
        raw_key = part.partition(b"=")[0]
        key = unquote_plus(raw_key.decode("utf-8", "replace"))
        if key == COOKIE_NAME:
            continue
        kept.append(part)
    return b"&".join(kept)


def redirect_target(scope: dict[str, Any]) -> bytes | None:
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
        path = as_bytes(raw)
    if path is None:
        raw_path = scope.get("path", "/") or "/"
        path = quote(raw_path, safe="/:@!$&'()*+,;=-._~%").encode("ascii")
    if not path.startswith(b"/"):
        path = b"/" + path
    query = strip_forge_key_query(scope)
    url = path + (b"?" + query if query else b"")
    if path.startswith(b"//") or b"\\" in path or any(byte <= 32 or byte >= 127 for byte in url):
        return None
    return url


def request_framing(headers: list[tuple[bytes, bytes]], method: bytes) -> tuple[int | None, bool]:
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


def forward_request_headers(
    headers: list[tuple[bytes, bytes]],
    host_bytes: bytes,
    content_length: int | None,
    chunked: bool,
) -> list[tuple[bytes, bytes]]:
    tokens = connection_tokens(headers)
    out: list[tuple[bytes, bytes]] = []
    for name, value in headers:
        lname = name.lower()
        if lname in HOP_BY_HOP or lname in tokens:
            continue
        if lname in (b"host", b"content-length", b"transfer-encoding", b"cookie"):
            continue
        out.append((lname, value))
    cookie = forwarded_cookies(headers)
    if cookie:
        out.append((b"cookie", cookie))
    out.append((b"host", host_bytes))
    if content_length is not None:
        out.append((b"content-length", str(content_length).encode("ascii")))
    elif chunked:
        out.append((b"transfer-encoding", b"chunked"))
    return out


def is_forge_set_cookie(value: bytes) -> bool:
    name = value.split(b"=", 1)[0].strip().strip(b'"').lower()
    return name == COOKIE_NAME_BYTES


def response_headers(headers) -> list[tuple[bytes, bytes]]:
    pairs = [(as_bytes(name).lower(), as_bytes(value)) for name, value in headers]
    tokens = connection_tokens(pairs)
    out: list[tuple[bytes, bytes]] = []
    for name, value in pairs:
        if name in HOP_BY_HOP or name in tokens:
            continue
        if name == b"set-cookie" and is_forge_set_cookie(value):
            continue
        out.append((name, value))
    return out


def origin_target(scope: dict[str, Any]) -> bytes:
    raw = scope.get("raw_path")
    if isinstance(raw, (bytes, bytearray)) and raw:
        path = bytes(raw)
    elif raw:
        path = as_bytes(raw)
    else:
        raw_path = scope.get("path", "/") or "/"
        path = quote(raw_path, safe="/:@!$&'()*+,;=-._~%").encode("ascii")
    if not path.startswith(b"/"):
        path = b"/" + path
    query = scope_query(scope)
    if query:
        path += b"?" + query
    return path


def ws_forward_headers(
    headers: list[tuple[bytes, bytes]],
) -> tuple[list[tuple[bytes, bytes]], list[str]]:
    tokens = connection_tokens(headers)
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


def ws_target(scope: dict[str, Any]) -> str:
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
    query = strip_forge_key_query(scope)
    if query:
        try:
            path += "?" + query.decode("ascii")
        except UnicodeDecodeError:
            path += "?" + quote(query.decode("latin-1"), safe="=&%:@!$'()*+,;=-._~?/")
    return path


def ws_accept_headers(extra_headers) -> list[tuple[bytes, bytes]]:
    if not extra_headers:
        return []
    pairs = [(as_bytes(name).lower(), as_bytes(value)) for name, value in extra_headers]
    tokens = connection_tokens(pairs)
    out: list[tuple[bytes, bytes]] = []
    for name, value in pairs:
        if name in HOP_BY_HOP or name in tokens:
            continue
        if name == b"set-cookie" and is_forge_set_cookie(value):
            continue
        out.append((name, value))
    return out
