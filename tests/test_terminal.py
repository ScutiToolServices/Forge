"""The terminal of the web page against the fake backend."""
import asyncio

import pytest
from starlette.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from scuti_forge import Forge
from scuti_forge.service.app import build_app
from scuti_forge.service.config import Settings
from scuti_tool_common.admin_auth import AdminAuth
from tests.test_forge import FakeBackend

PASSWORD = "a-long-test-password"
SANDBOXES = "/forge/admin/sandboxes"


class Echo:
    def __init__(self):
        self.queue, self.sizes = asyncio.Queue(), []

    async def read(self, size=65536):
        return await self.queue.get()

    async def write(self, data):
        await self.queue.put(b"" if data == b"exit" else data)

    async def resize(self, cols, rows):
        self.sizes.append((cols, rows))

    async def close(self):
        pass


class ShellBackend(FakeBackend):
    async def open_stream(self, name, argv, tty=False):
        assert tty
        self.shell = Echo()
        return self.shell


def test_only_a_fresh_ticket_of_this_sandbox_opens_a_shell(tmp_path):
    auth = AdminAuth(tmp_path)
    assert auth.setup(auth.reset_password(), PASSWORD)
    backend = ShellBackend()
    app = build_app(Settings(data_dir=tmp_path), forge=Forge(backend, tmp_path))
    with TestClient(app, base_url="http://localhost") as client:
        admin = {"X-Admin-Password": PASSWORD}
        for name in ("box", "other"):
            assert client.post(SANDBOXES, headers=admin, json={"name": name}).status_code == 200
        assert client.post(f"{SANDBOXES}/box/terminal").status_code == 401
        client.cookies.set("forge_session", app.state.auth.start_session())
        assert client.post(f"{SANDBOXES}/box/terminal").status_code == 401, "the cookie alone does nothing"

        def ticket():
            return client.post(f"{SANDBOXES}/box/terminal", headers=admin).json()["ticket"]

        def refused(name, first):
            with client.websocket_connect(f"/forge/terminal/{name}") as socket:
                socket.send_json(first)
                with pytest.raises(WebSocketDisconnect) as closed:
                    socket.receive_bytes()
                return closed.value.code == 4401

        used = ticket()
        with client.websocket_connect("/forge/terminal/box") as socket:
            socket.send_json({"ticket": used, "cols": 80, "rows": 24})
            socket.send_bytes(b"ls")
            assert socket.receive_bytes() == b"ls"
            socket.send_json({"cols": 100, "rows": 30})
            socket.send_json({"cols": -1, "rows": "x"})
            socket.send_bytes(b"exit")
            with pytest.raises(WebSocketDisconnect) as ended:
                socket.receive_bytes()
        assert ended.value.code == 4000
        assert backend.shell.sizes == [(80, 24), (100, 30)]
        assert refused("box", {"ticket": used}), "a ticket works once"
        assert refused("other", {"ticket": ticket()}), "a ticket is for one sandbox"
        assert refused("box", {}) and refused("box", {"ticket": ["x"]})
