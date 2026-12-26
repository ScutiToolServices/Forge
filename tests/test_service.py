"""HTTP, MCP, web proxy and SSH against the fake backend."""
import asyncio
import json
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import asyncssh
import pytest
from starlette.testclient import TestClient

from scuti_forge import Forge
from scuti_forge.service.access import KeyStore
from scuti_forge.service.app import build_app
from scuti_forge.service.config import Settings
from scuti_forge.service.ssh import serve_ssh
from scuti_tool_common.admin_auth import AdminAuth
from scuti_tool_common.tokens import TokenStore

from tests.test_forge import FakeBackend

PASSWORD = "a-long-test-password"


class TcpStream:
    def __init__(self, reader, writer):
        self.reader, self.writer = reader, writer

    async def read(self, size=65536):
        return await self.reader.read(size)

    async def write(self, data):
        self.writer.write(data)
        await self.writer.drain()

    async def close(self):
        self.writer.close()


@pytest.fixture
def web_server():
    seen = []

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            seen.append(dict(self.headers))
            self.send_response(200)
            self.send_header("Content-Length", "2")
            self.send_header("Set-Cookie", "forge_key=stolen")
            self.end_headers()
            self.wfile.write(b"ok")

        def log_message(self, *args):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield server.server_address[1], seen
    server.shutdown()


class ProxyBackend(FakeBackend):
    async def open_stream(self, name, argv, tty=False):
        return TcpStream(*await asyncio.open_connection("127.0.0.1", int(argv[-1])))


def test_device_invitation_is_single_use(tmp_path):
    auth = AdminAuth(tmp_path)
    assert auth.setup(auth.reset_password(), PASSWORD)
    app = build_app(Settings(data_dir=tmp_path), forge=Forge(FakeBackend(), tmp_path))
    with TestClient(app, base_url="http://localhost") as client:
        admin = {"X-Admin-Password": PASSWORD}
        path = "/forge/admin/sandboxes"
        assert client.post(path, headers=admin, json={"name": "box"}).status_code == 200
        phone = path + "/box/phone"
        assert client.get(phone).status_code == 401
        first = client.get(phone, headers=admin).json()["bridge"]
        assert first["invite"] and not first["paired"]
        body = {"token": first["invite"], "browser": "a" * 32}
        assert client.get(phone + "/codex/devices").status_code == 401
        assert client.post("/forge/device", json=body).status_code == 204
        assert client.post("/forge/device", json=body).status_code == 404
        paired = client.get(phone, headers=admin).json()["bridge"]
        assert paired["paired"] and not paired["invite"]
        assert len(paired["devices"]) == 1 and paired["devices"][0]["online"] is None
        assert client.post(phone + "/bridge/pair", headers=admin).status_code == 200
        second = client.get(phone, headers=admin).json()["bridge"]
        assert second["invite"] and second["invite"] != first["invite"]
        body["token"] = second["invite"]
        assert client.post("/forge/device", json=body, headers={"User-Agent": "iPhone"}).status_code == 204
        devices = client.get(phone, headers=admin).json()["bridge"]["devices"]
        assert len(devices) == 1 and devices[0]["name"] == "iPhone"
        assert "browser" not in devices[0]
        path = phone + "/bridge/devices/" + devices[0]["ref"]
        assert client.delete(path).status_code == 401
        assert client.delete(path, headers=admin).status_code == 200
        assert client.delete(path, headers=admin).status_code == 404
        assert not client.get(phone, headers=admin).json()["bridge"]["devices"]


def test_sharing_opens_and_closes_a_sandbox(tmp_path):
    auth, tokens = AdminAuth(tmp_path), TokenStore(tmp_path / "tokens.json", "fg_")
    assert auth.setup(auth.reset_password(), PASSWORD)
    friend, other = tokens.create("friend"), tokens.create("other")
    app = build_app(Settings(data_dir=tmp_path), forge=Forge(FakeBackend(), tmp_path))
    with TestClient(app, base_url="http://localhost") as client:
        admin = {"X-Admin-Password": PASSWORD}
        assert client.post("/forge/admin/sandboxes", headers=admin, json={"name": "box", "owner": "admin"}).status_code == 200

        def reach(token):
            return client.get("/api/sandboxes/box", headers={"X-Internal-Token": token["token"]}).status_code

        assert reach(friend) == 404
        for grants, expected in (([friend["id"]], 200), ([], 404)):
            assert client.patch("/forge/admin/sandboxes/box", headers=admin, json={"grants": grants}).status_code == 200
            assert (reach(friend), reach(other)) == (expected, 404)
            refused = client.delete("/api/sandboxes/box", headers={"X-Internal-Token": friend["token"]}).status_code
            assert refused == (403 if expected == 200 else 404)
        assert client.get("/forge/admin/sandboxes/box", headers=admin).status_code == 405
        assert client.delete("/forge/admin/sandboxes/box", headers=admin).status_code == 200


def test_admin_edits_watches_and_backs_up(tmp_path):
    auth = AdminAuth(tmp_path)
    assert auth.setup(auth.reset_password(), PASSWORD)
    app = build_app(Settings(data_dir=tmp_path, link_domain="Forge.Home."), forge=Forge(FakeBackend(), tmp_path))
    with TestClient(app, base_url="http://localhost") as client:
        client.headers["X-Admin-Password"] = PASSWORD
        box = "/forge/admin/sandboxes/box"
        made = client.post("/forge/admin/sandboxes", json={"name": "box", "lan": False}).json()
        assert made["lan"] is False
        changed = client.patch(box, json={"memory_mb": 512, "idle_minutes": 0}).json()
        assert changed["limits"] == {"cpus": 2.0, "memory_mb": 512, "pids": 512} and changed["idle_minutes"] == 0
        assert client.patch(box, json={"lan": "yes"}).status_code == 400
        assert client.post(f"{box}/backups").json()["error"].startswith("Backups are off")
        client.put("/admin/settings", json={"values": {"backups": True, "backup_folder": " "}})
        assert app.state.forge.upkeep.plan().folder == "/DATA/ForgeBackups"
        assert client.get(f"{box}/phone").json()["codex"] == {"step": "off", "link": "", "code": "", "error": ""}
        assert client.post(f"{box}/phone/bash").status_code == 400
        assert client.post(f"{box}/restart").json() == {"ok": True}
        assert client.post("/forge/admin/sandboxes/none/restart").status_code == 404
        assert client.post(f"{box}/phone/claude/code", json={"code": "x"}).status_code == 400
        client.post(f"{box}/start")
        now = client.get(f"{box}/now").json()
        assert now["usage"] == {"cpu_percent": 12.5, "memory_mb": 300, "processes": 4} and now["work"] is None
        assert client.post(f"{box}/rebuild").status_code == 202
        assert client.get("/forge/admin/build-log").json() == {"log": "Step 1/9"}
        url = client.post(f"{box}/open", json={"port": 3000}).json()["url"]
        assert url.startswith("http://p3000-box.forge.home:29409/?forge_key=")
        assert client.get("/", headers={"Host": "p3000-box.forge.home"}).status_code == 401
        assert client.get("/", headers={"Host": "portal.forge.home"}).status_code == 200
        assert client.get("/", headers={"Host": "p3000-box.other.home"}).status_code == 200


def test_health_follows_the_image_build(tmp_path):
    release = threading.Event()

    class Backend(FakeBackend):
        async def build_image(self):
            await asyncio.to_thread(release.wait, 10)
            raise RuntimeError("build failed")

    auth = AdminAuth(tmp_path)
    assert auth.setup(auth.reset_password(), PASSWORD)
    app = build_app(Settings(data_dir=tmp_path), forge=Forge(Backend(), tmp_path))
    with TestClient(app, base_url="http://localhost") as client, ThreadPoolExecutor(1) as pool:
        assert client.get("/health").json()["building"] is False
        build = pool.submit(client.post, "/admin/download", headers={"X-Admin-Password": PASSWORD})
        try:
            deadline = time.monotonic() + 5
            while not client.get("/health").json()["building"]:
                assert time.monotonic() < deadline
        finally:
            release.set()
        assert build.result().status_code == 503
        assert client.get("/health").json()["building"] is False


def test_page_and_its_files(tmp_path):
    app = build_app(Settings(data_dir=tmp_path), forge=Forge(FakeBackend(), tmp_path))
    with TestClient(app, base_url="http://localhost") as client:
        page = client.get("/")
        assert page.status_code == 200 and page.headers["cache-control"] == "no-store"
        # A stale build names files that are not there: a blank page.
        files = re.findall(r'(?:src|href)="\./(assets/[^"]+)"', page.text)
        assert len(files) == 2
        types = {client.get(f"/{name}").headers["content-type"].split(";")[0] for name in files}
        assert types == {"text/javascript", "text/css"}
        for old, target in (("/admin", "./"), ("/admin/", "../")):
            reply = client.get(old, follow_redirects=False)
            assert (reply.status_code, reply.headers["location"]) == (307, target)
        assert client.get("/admin/state").json() == {"needs_setup": True}


def test_auth_isolation_mcp_and_proxy(tmp_path, web_server):
    port, seen = web_server
    app = build_app(Settings(data_dir=tmp_path), forge=Forge(ProxyBackend(), tmp_path))
    with TestClient(app, base_url="http://localhost") as client:
        # Closed until the admin password is set.
        assert client.get("/api/sandboxes").status_code == 403
        assert client.get("/forge/admin/sandboxes").status_code == 403
        auth = AdminAuth(tmp_path)
        assert auth.setup(auth.reset_password(), PASSWORD)
        admin = {"X-Admin-Password": PASSWORD}
        tokens = TokenStore(tmp_path / "tokens.json", "fg_")
        one = {"X-Internal-Token": tokens.create("one")["token"]}
        two = {"X-Internal-Token": tokens.create("two")["token"]}

        assert client.get("/api/sandboxes").status_code == 401
        assert client.get("/forge/admin/sandboxes").status_code == 401
        assert client.post("/api/sandboxes", json={"name": "box"}, headers=one).status_code == 200
        for extra in ({"mount": "/x"}, {"owner": "admin"}, {"grants": []}, {"cpus": 64}, {"idle_minutes": 0}):
            assert client.post("/api/sandboxes", json={"name": "bad", **extra}, headers=one).status_code == 400, extra
        assert client.get("/api/sandboxes/box", headers=two).status_code == 404
        assert client.delete("/api/sandboxes/box", headers=two).status_code == 404
        assert client.get("/api/sandboxes", headers=two).json() == {"sandboxes": []}
        assert client.get("/forge/admin/sandboxes", headers=admin).json()["sandboxes"][0]["name"] == "box"

        # MCP: the tool sees the caller of each request.
        mcp = {**two, "Accept": "application/json, text/event-stream"}

        def rpc(method, params, ident=1):
            reply = client.post("/mcp", json={"jsonrpc": "2.0", "id": ident, "method": method, "params": params}, headers=mcp)
            assert reply.status_code == 200, reply.text
            data = next(line[5:] for line in reply.text.splitlines() if line.startswith("data:"))
            return reply, json.loads(data)["result"]

        reply, _ = rpc("initialize", {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "t", "version": "1"}})
        if session := reply.headers.get("mcp-session-id"):
            mcp["mcp-session-id"] = session
        client.post("/mcp", json={"jsonrpc": "2.0", "method": "notifications/initialized"}, headers=mcp)
        _, listed = rpc("tools/call", {"name": "tool_forge_list", "arguments": {}}, 2)
        assert not listed.get("isError") and '"box"' not in listed["content"][0]["text"]
        _, stopped = rpc("tools/call", {"name": "tool_forge_stop", "arguments": {"name": "box"}}, 3)
        assert stopped["isError"]

        # Web proxy: a signed key becomes a cookie that never reaches the sandbox.
        url = client.post("/forge/admin/sandboxes/box/open", json={"port": port}, headers=admin).json()["url"]
        host = {"Host": url.split("/")[2]}
        key = url.split("forge_key=")[1]
        assert client.get("/", headers=host).status_code == 401
        redirect = client.get(f"/?forge_key={key}", headers=host, follow_redirects=False)
        assert redirect.status_code == 302 and "HttpOnly" in redirect.headers["set-cookie"]
        page = client.get("/", headers={**host, "Cookie": f"forge_key={key}; app=1"})
        assert page.text == "ok" and "set-cookie" not in page.headers
        assert seen[-1]["cookie"] == "app=1"
        other = {"Host": f"p{port}-other.localhost", "Cookie": f"forge_key={key}"}
        assert client.get("/", headers=other).status_code == 401


class ShellStream:
    def __init__(self, argv):
        self.chunks = [(" ".join(argv).encode(), False), (b"warning", True)]

    async def read_tagged(self):
        return self.chunks.pop(0) if self.chunks else (b"", False)

    async def write(self, data):
        pass

    async def write_eof(self):
        pass

    async def close(self):
        pass

    async def wait(self):
        return 3


class ShellBackend(FakeBackend):
    async def open_stream(self, name, argv, tty=False):
        return ShellStream(argv)


async def test_ssh_gateway(tmp_path):
    forge = Forge(ShellBackend(), tmp_path)
    await forge.open()
    keys, tokens = KeyStore(tmp_path), TokenStore(tmp_path / "tokens.json", "fg_")
    token = tokens.create("agent")
    mine, stranger = (asyncssh.generate_private_key("ssh-ed25519") for _ in range(2))
    await keys.add("laptop", mine.export_public_key().decode(), token["id"])
    await forge.create("box", token["id"])
    await forge.create("locked", "admin")
    server = await serve_ssh(forge, keys, tokens, "127.0.0.1", 0, tmp_path)

    def connect(user="box", key=mine):
        return asyncssh.connect("127.0.0.1", server.get_port(), username=user, client_keys=[key], known_hosts=None)

    try:
        async with connect() as conn:
            result = await conn.run("uname")
            assert (result.stdout, result.stderr, result.exit_status) == ("/usr/bin/env SHELL=/bin/bash /bin/sh -c uname", "warning", 3)
            sftp = await conn.create_process(subsystem="sftp", encoding=None)
            assert b"sftp-server" in await sftp.stdout.read()
            with pytest.raises(asyncssh.ChannelOpenError):
                await conn.open_connection("192.168.1.1", 80)
            with pytest.raises(asyncssh.ChannelListenError):
                await conn.forward_remote_port("", 0, "127.0.0.1", 1)
        for user, key in (("locked", mine), ("box", stranger), ("missing", mine)):
            with pytest.raises(asyncssh.PermissionDenied):
                await connect(user, key)
        await forge.update("locked", grants=(token["id"],))
        async with connect("locked"):
            pass
        await forge.update("locked", grants=())
        with pytest.raises(asyncssh.PermissionDenied):
            await connect("locked")
        tokens.revoke(token["id"])
        with pytest.raises(asyncssh.PermissionDenied):
            await connect()
    finally:
        server.close()
        await server.wait_closed()
        await forge.close()
