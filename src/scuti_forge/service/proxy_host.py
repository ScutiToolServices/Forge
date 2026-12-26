"""Which sandbox and port a Host header names."""
from __future__ import annotations

import re

from scuti_forge import NAME_RE

NAME_PATTERN = re.compile(NAME_RE)


class BadHost(Exception):
    """A Host header that names a proxy host but fails validation."""


def parse_proxy_host(host_value: str, domain: str = "") -> tuple[str, int] | None:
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
    ending = next((f".{one}" for one in ("localhost", domain) if one and lower.endswith(f".{one}")), None)
    if ending is None:
        return None
    label = lower[: -len(ending)]
    if not label or "." in label or not re.match(r"p\d", label):
        return None
    if external_port is not None:
        if not external_port.isascii() or not external_port.isdigit() or len(external_port) > 5:
            raise BadHost("Invalid host")
        ext = int(external_port)
        if not 1 <= ext <= 65535:
            raise BadHost("Invalid host")
    rest = label[1:]
    port_text, separator, name = rest.partition("-")
    if not separator or not port_text or not name:
        raise BadHost("Invalid host")
    if not port_text.isascii() or not port_text.isdigit() or len(port_text) > 5:
        raise BadHost("Invalid port")
    port = int(port_text)
    if not 1 <= port <= 65535:
        raise BadHost("Invalid port")
    if NAME_PATTERN.fullmatch(name) is None:
        raise BadHost("Invalid sandbox name")
    return name, port
