"""The 30-day sign-in of the web page."""
import sqlite3

from starlette.testclient import TestClient

from scuti_forge import Forge
from scuti_forge.service.app import build_app
from scuti_forge.service.config import Settings
from scuti_forge.service.proxy_headers import forwarded_cookies
from scuti_tool_common.admin_auth import AdminAuth
from tests.test_forge import FakeBackend

PASSWORD = "a-long-test-password"
SESSION = "/forge/admin/session"
PAGE = {"X-Forge-Session": "1"}


def client(folder):
    app = build_app(Settings(data_dir=folder), forge=Forge(FakeBackend(), folder))
    return TestClient(app, base_url="http://localhost")


def test_session_outlives_a_restart_and_ends(tmp_path):
    auth = AdminAuth(tmp_path)
    assert auth.setup(auth.reset_password(), PASSWORD)
    with client(tmp_path) as web:
        assert web.post(SESSION, headers={"X-Admin-Password": "a-wrong-password"}).status_code == 401
        made = web.post(SESSION, headers={"X-Admin-Password": PASSWORD})
        cookie = made.headers["set-cookie"].lower()
        assert "httponly" in cookie and "samesite=strict" in cookie and "max-age=2592000" in cookie
        token = web.cookies["forge_session"]
    assert token.encode() not in (tmp_path / "sessions.db").read_bytes()

    with client(tmp_path) as web:
        web.cookies.set("forge_session", token)
        assert web.get(SESSION).json() == {"signed_in": False}, "the cookie alone does nothing"
        assert web.get("/forge/admin/sandboxes").status_code == 401
        assert web.get(SESSION, headers=PAGE).json() == {"signed_in": True}
        assert web.get("/forge/admin/sandboxes", headers=PAGE).status_code == 200
        assert web.get("/admin/settings", headers=PAGE).status_code == 200
        assert "set-cookie" not in web.post(SESSION, headers=PAGE).headers, "a session cannot renew itself"

        other = web.app.state.auth.start_session()
        assert web.delete(SESSION, headers=PAGE).status_code == 200
        web.cookies.set("forge_session", token)
        assert web.get(SESSION, headers=PAGE).json() == {"signed_in": False}, "signed out on the server too"
        web.cookies.set("forge_session", other)
        assert web.get(SESSION, headers=PAGE).json() == {"signed_in": True}, "other devices stay signed in"


def test_new_password_and_time_end_sessions(tmp_path):
    auth = AdminAuth(tmp_path)
    assert auth.setup(auth.reset_password(), PASSWORD)
    with client(tmp_path) as web:
        def sign_in():
            web.cookies.clear()
            assert web.post(SESSION, headers={"X-Admin-Password": PASSWORD}).status_code == 200
            assert web.get(SESSION, headers=PAGE).json() == {"signed_in": True}

        sign_in()
        code = auth.reset_password()
        assert web.get(SESSION, headers=PAGE).json() == {"signed_in": False}
        assert auth.setup(code, PASSWORD)
        assert web.get(SESSION, headers=PAGE).json() == {"signed_in": False}
        sign_in()
        with sqlite3.connect(tmp_path / "sessions.db") as db:
            db.execute("UPDATE sessions SET expires = 1")
        assert web.get(SESSION, headers=PAGE).json() == {"signed_in": False}


def test_sandbox_web_apps_never_get_the_session():
    assert forwarded_cookies([(b"cookie", b"a=1; forge_session=x; forge_key=y")]) == b"a=1"
