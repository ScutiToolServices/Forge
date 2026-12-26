"""Phone apps: what a sandbox may put on the page, and what may be typed into it."""
import json
import subprocess
import sys

import pytest

from scuti_forge import Forge, Invalid
from scuti_forge.phone import codex_devices, read_screen
from scuti_forge.phone_scripts import AWAKE_COMMAND, CODEX_PROXY
from scuti_forge.types import ExecResult
from tests.test_forge import FakeBackend

CLAUDE_LOGIN = """Opening browser to sign in…
If the browser didn't open, visit:
https://claude.ai/oauth/authorize?code=true&state=a_b-c
Paste code here if prompted > """
CODEX_LOGIN = """Welcome to Codex [v0.180.0]
1. Open this link in your browser and sign in to your account
   https://auth.openai.com/codex/device
2. Enter this one-time code (expires in 15 minutes)
   ABCD-EFGH1
Continue only if you started this login in Codex."""


class PhoneBackend(FakeBackend):
    def __init__(self):
        super().__init__()
        self.ran, self.found = [], {}

    async def exec(self, name, argv, stdin=b"", timeout=60):
        self.ran.append(argv)
        looks = argv[0] == "python3" and "capture-pane" in argv[3]
        return ExecResult(0, json.dumps(self.found).encode() if looks else b"")


def test_revoke_only_selected_codex_client(monkeypatch):
    from types import ModuleType
    from unittest.mock import MagicMock, Mock

    socket = MagicMock()
    responses = [
        {}, {"environmentId": "sandbox"}, {"data": [{"clientId": "other"}, {"clientId": "chosen"}]}, {},
    ]
    socket.__iter__.return_value = iter(json.dumps({"id": i, "result": data})
                                         for i, data in zip((1, 2, 3, 7), responses))
    client = ModuleType("websockets.sync.client")
    client.unix_connect = MagicMock()
    client.unix_connect.return_value.__enter__.return_value = socket
    monkeypatch.setitem(sys.modules, client.__name__, client)
    monkeypatch.setattr(subprocess, "check_output", Mock(return_value=b'{"socketPath":"/tmp/control.sock"}'))
    ref = codex_devices([{"clientId": "chosen"}])[0].ref
    monkeypatch.setattr(sys, "argv", ["-", "devices", ref])
    with pytest.raises(SystemExit) as done:
        exec(CODEX_PROXY, {})
    assert done.value.code is None
    requests = [json.loads(call.args[0]) for call in socket.send.call_args_list]
    assert requests[-1]["method"] == "remoteControl/client/revoke"
    assert requests[-1]["params"] == {"environmentId": "sandbox", "clientId": "chosen"}


def test_codex_device_activity(monkeypatch):
    monkeypatch.setattr("scuti_forge.phone.time.time", lambda: 1_800_000_000)
    devices = codex_devices([
        {"displayName": "Phone", "clientId": "private", "lastSeenAt": 1_799_999_970_000},
        {"platform": "ios", "lastSeenAt": 1_799_999_900},
        {"deviceType": "tablet", "lastSeenAt": "invalid"},
    ])
    assert [(d.name, d.seen, d.online) for d in devices] == [
        ("Phone", 1_799_999_970, True), ("ios", 1_799_999_900, None), ("tablet", None, None),
    ]


async def test_add_device_keeps_codex_running(tmp_path):
    forge = Forge(PhoneBackend(), tmp_path)
    await forge.open()
    try:
        await forge.create("box", "admin")
        await forge.start("box")
        forge.backend.found = {"codex": ["on", "Forge paired"]}
        app = (await forge.phone.look("box"))["codex"]
        assert app.paired and not app.link and not app.code
        await forge.phone.pair_codex("box")
        script = forge.backend.ran[-1][2]
        assert "pair --json" in script and "kill-session" not in script and "remote-control stop" not in script
    finally:
        await forge.close()


def test_codex_pairing_link(monkeypatch):
    monkeypatch.setattr("scuti_forge.phone.time.time", lambda: 1000)
    data = {"manualPairingCode": "WXYZ-1234", "pairingCode": "abc+/=?&", "expiresAt": 1100}
    screen = "Forge pairing: " + json.dumps(data)
    app = read_screen("codex", "on", screen)
    assert app.link == "https://chatgpt.com/codex/pair?pairing_code=abc%2B%2F%3D%3F%26"
    assert app.code == "WXYZ-1234"
    assert not read_screen("claude", "on", screen).link
    assert not read_screen("codex", "on", "Forge pairing: invalid").link
    data["expiresAt"] = 1000
    expired = read_screen("codex", "on", "Forge pairing: " + json.dumps(data))
    assert not expired.link and not expired.code


def test_screens():
    login = read_screen("claude", "signin", CLAUDE_LOGIN)
    assert (login.link, login.code) == ("https://claude.ai/oauth/authorize?code=true&state=a_b-c", "")
    login = read_screen("codex", "signin", CODEX_LOGIN)
    assert (login.link, login.code) == ("https://auth.openai.com/codex/device", "ABCD-EFGH1")
    assert read_screen("codex", "on", "Enter this pairing code on your other device: \nWXYZ-1234").code == "WXYZ-1234"
    for bad in ("https://claude.ai.evil.com/x", "https://evil.com/claude.ai/x", "javascript:alert(1)"):
        assert read_screen("claude", "signin", bad).link == ""
    assert read_screen("claude", "<b>", CLAUDE_LOGIN).step == "off"
    assert read_screen("claude", "failed", "\n\nError: no\n").error == "Error: no"
    assert "'#{session_id}'" in AWAKE_COMMAND.format(app="codex") and "'=codex:'" in AWAKE_COMMAND.format(app="codex")


@pytest.mark.parametrize("action,status", [("enable", "connected"), ("enable", "errored"), ("disable", "disabled")])
def test_shared_codex_proxy(action, status, monkeypatch):
    from types import ModuleType
    from unittest.mock import MagicMock, Mock

    socket = MagicMock()
    socket.__iter__.return_value = iter([
        '{"id":1,"result":{}}',
        '{"method":"remoteControl/status/changed","params":{"status":"disabled"}}',
        json.dumps({"id": 2, "result": {"status": "connecting" if action == "enable" else status}}),
    ])
    socket.recv.return_value = json.dumps({"method": "remoteControl/status/changed", "params": {"status": status}})
    client = ModuleType("websockets.sync.client")
    client.unix_connect = MagicMock()
    client.unix_connect.return_value.__enter__.return_value = socket
    monkeypatch.setitem(sys.modules, client.__name__, client)
    monkeypatch.setattr(subprocess, "check_output", Mock(return_value=b'{"socketPath":"/tmp/control.sock"}'))
    monkeypatch.setattr(sys, "argv", ["-", action])
    if status == "errored":
        with pytest.raises(SystemExit, match="could not connect"):
            exec(CODEX_PROXY, {})
    else:
        exec(CODEX_PROXY, {})
    client.unix_connect.assert_called_once_with("/tmp/control.sock", uri="ws://localhost/", open_timeout=5, close_timeout=1)
    requests = [json.loads(call.args[0]) for call in socket.send.call_args_list]
    assert [request["method"] for request in requests] == ["initialize", "initialized", f"remoteControl/{action}"]
    assert requests[-1]["params"] == {"ephemeral": True}
    client.unix_connect.return_value.__exit__.assert_called_once()


async def test_code_goes_only_to_a_waiting_sign_in(tmp_path):
    forge = Forge(PhoneBackend(), tmp_path)
    await forge.open()
    try:
        await forge.create("box", "admin")
        assert (await forge.phone.look("box"))["claude"].step == "off" and forge.backend.ran == []
        await forge.phone.start("box", "claude")
        assert forge.backend.states["box"] == "running"
        with pytest.raises(Invalid):
            await forge.phone.start("box", "bash")
        with pytest.raises(Invalid):
            await forge.phone.answer("box", "claude", "abcdefghij#klm")
        forge.backend.found = {"claude": ["signin", CLAUDE_LOGIN]}
        for bad in ("", "abc", "abcdefghijk\nrm -rf x", "abcdefghij klm", None):
            with pytest.raises(Invalid):
                await forge.phone.answer("box", "claude", bad)
        await forge.phone.answer("box", "claude", " abcdefghij#klm ")
        assert forge.backend.ran[-1][-2:] == ["claude", "abcdefghij#klm"]
        await forge.create("shut", "admin", network=False)
        with pytest.raises(Invalid):
            await forge.phone.start("shut", "claude")
    finally:
        await forge.close()


async def test_an_app_turns_on_again_with_its_sandbox(tmp_path, monkeypatch):
    clock = [1000.0]
    monkeypatch.setattr("scuti_forge.phone.time.monotonic", lambda: clock[0])
    forge = Forge(PhoneBackend(), tmp_path)
    await forge.open()

    async def opened():
        forge.backend.ran.clear()
        await forge.phone.run_due()
        return sum("new-session" in " ".join(argv) for argv in forge.backend.ran)

    try:
        await forge.create("box", "admin")
        await forge.start("box")
        assert await opened() == 0, "never turned on"
        await forge.phone.start("box", "claude")
        forge.backend.found = {"claude": ["on", ""]}
        assert await opened() == 0
        await forge.stop("box")
        assert await opened() == 0 and forge.backend.states["box"] == "stopped", "never starts a sandbox"
        await forge.close()

        forge = Forge(forge.backend, tmp_path)
        await forge.open()
        await forge.start("box")
        forge.backend.found = {}
        assert await opened() == 1, "also after a restart of Forge"

        forge.backend.found = {"claude": ["failed", "no network"]}
        assert await opened() == 0
        clock[0] += 301
        assert await opened() == 1
        clock[0] += 301
        assert await opened() == 0, "waits longer every time"
        clock[0] += 301
        assert await opened() == 1

        assert await opened() == 0
        await forge.restart("box")
        assert forge.backend.states["box"] == "running" and await opened() == 1, "a restart does not wait"

        await forge.phone.stop("box", "claude")
        forge.backend.found = {}
        assert await opened() == 0
    finally:
        await forge.close()
