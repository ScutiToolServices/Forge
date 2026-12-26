"""Signed, expiring web keys for opening sandbox ports through the proxy."""
from __future__ import annotations

import base64
import hashlib
import hmac
import os
import re
import secrets
import time
from pathlib import Path

from scuti_forge import Invalid

DOMAIN_RE = re.compile(r"[a-z0-9]([a-z0-9-]*[a-z0-9])?(\.[a-z0-9]([a-z0-9-]*[a-z0-9])?)*")


class WebKeys:
    """HMAC with a secret file kept in the data folder."""

    def __init__(self, data_dir: Path) -> None:
        self._path = Path(data_dir) / "webkeys.secret"
        self._secret = self._load_secret()

    def _load_secret(self) -> bytes:
        self._path.parent.mkdir(parents=True, exist_ok=True)
        try:
            fd = os.open(self._path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        except FileExistsError:
            secret = self._path.read_bytes()
            if len(secret) < 32:
                raise RuntimeError("Invalid web signing secret") from None
            return secret
        secret = secrets.token_bytes(32)
        with os.fdopen(fd, "wb") as handle:
            handle.write(secret)
        return secret

    def make(self, name: str, port: int, ttl: float = 3600) -> str:
        expires = time.time() + ttl
        payload = f"{name}:{port}:{expires:.6f}".encode("ascii")
        body = base64.urlsafe_b64encode(payload).rstrip(b"=").decode("ascii")
        signature = hmac.new(self._secret, body.encode("ascii"), hashlib.sha256).hexdigest()
        return f"{body}.{signature}"

    def check(self, key: str, name: str, port: int) -> bool:
        if not isinstance(key, str) or not isinstance(name, str):
            return False
        if isinstance(port, bool) or not isinstance(port, int):
            return False
        if not key.isascii():
            return False
        body, separator, signature = key.partition(".")
        if not separator or not body or not signature:
            return False
        expected = hmac.new(self._secret, body.encode("ascii"), hashlib.sha256).hexdigest()
        if not hmac.compare_digest(expected, signature):
            return False
        try:
            raw = base64.urlsafe_b64decode(body + "=" * (-len(body) % 4)).decode("ascii")
            key_name, key_port, expires_text = raw.split(":")
            expires = float(expires_text)
        except (ValueError, UnicodeError):
            return False
        if key_name != name or key_port != str(port):
            return False
        return time.time() < expires


def web_url(name: str, port: int, public_port: int, key: str, domain: str = "") -> str:
    if domain and DOMAIN_RE.fullmatch(domain) is None:
        raise Invalid("The domain for web app links in Settings is not valid")
    return f"http://p{port}-{name}.{domain or 'localhost'}:{public_port}/?forge_key={key}"
