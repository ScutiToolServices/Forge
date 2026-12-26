"""Sign-ins of the web page that outlive a reload and a restart."""
from __future__ import annotations

import asyncio
import hashlib
import secrets
import sqlite3
import time
from contextlib import closing
from pathlib import Path

from scuti_tool_common.admin_auth import AdminAuth
from starlette.requests import HTTPConnection

SESSION_COOKIE = "forge_session"
SESSION_SECONDS = 30 * 24 * 3600


class SessionAuth(AdminAuth):
    """Accepts a session token wherever the admin password is accepted."""

    def __init__(self, data_dir: Path) -> None:
        super().__init__(data_dir)
        self._sessions = Path(data_dir) / "sessions.db"

    def _open_sessions(self) -> sqlite3.Connection:
        db = sqlite3.connect(self._sessions, timeout=10)
        db.execute("CREATE TABLE IF NOT EXISTS sessions (digest BLOB PRIMARY KEY, expires REAL NOT NULL)")
        return db

    def _digest(self, token: str) -> bytes | None:
        """Bound to the salt of the password: another password ends every session."""
        if not self._path.exists():
            return None
        with closing(self._connect()) as db:
            salt = db.execute("SELECT salt FROM admin_auth WHERE id = 1").fetchone()[0]
        return None if salt is None else hashlib.sha256(salt + token.encode()).digest()

    def start_session(self) -> str:
        token = secrets.token_urlsafe(32)
        now = time.time()
        with closing(self._open_sessions()) as db, db:
            db.execute("DELETE FROM sessions WHERE expires <= ?", (now,))
            db.execute("INSERT INTO sessions VALUES (?, ?)", (self._digest(token), now + SESSION_SECONDS))
        return token

    def check_session(self, token: str) -> bool:
        if not token or (digest := self._digest(token)) is None:
            return False
        with closing(self._open_sessions()) as db:
            return db.execute("SELECT 1 FROM sessions WHERE digest = ? AND expires > ?", (digest, time.time())).fetchone() is not None

    def end_session(self, token: str) -> None:
        with closing(self._open_sessions()) as db, db:
            db.execute("DELETE FROM sessions WHERE digest = ?", (self._digest(token),))

    def check_password(self, password: str) -> bool:
        return self.check_session(password) or super().check_password(password)


class SessionMiddleware:
    """Turns a valid session cookie into the admin header.

    The page adds `X-Forge-Session`. Another site, or a web app on this host, cannot send it without a CORS
    permission that Forge never gives, so the cookie alone does nothing.
    """

    def __init__(self, app, auth: SessionAuth) -> None:
        self.app = app
        self.auth = auth

    async def __call__(self, scope, receive, send):
        if scope["type"] == "http":
            request = HTTPConnection(scope)
            token = request.cookies.get(SESSION_COOKIE, "")
            if token and "x-forge-session" in request.headers and "x-admin-password" not in request.headers:
                if await asyncio.to_thread(self.auth.check_session, token):
                    scope = {**scope, "headers": [*scope["headers"], (b"x-admin-password", token.encode())]}
        await self.app(scope, receive, send)
