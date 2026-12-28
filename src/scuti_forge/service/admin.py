"""Admin API under /forge/admin, guarded by X-Admin-Password."""
from __future__ import annotations

import asyncio
import hashlib
import re
import secrets
import time
from dataclasses import asdict
from typing import Any, Callable

from mcp.server.fastmcp import FastMCP
from starlette.requests import Request
from starlette.responses import JSONResponse, Response

from scuti_forge import Forge, Invalid, NotFound
from scuti_forge.phone import Device, PhoneApp
from scuti_tool_common.admin_auth import AttemptGate, AuthError

from .access import KeyStore, can_use
from .api import MAX_UPLOAD_BYTES, get_accessible, parse_create, parse_limits, read_body, read_json, sandbox_dict
from .config import apply_settings
from .sessions import SESSION_COOKIE, SESSION_SECONDS, SessionAuth
from .terminal import Tickets
from .webkeys import WebKeys, web_url


def register_admin(
    mcp: FastMCP,
    *,
    forge: Forge,
    keys: KeyStore,
    web_keys: WebKeys,
    settings: Any,
    auth: SessionAuth,
    tickets: Tickets,
) -> None:
    password_gate = AttemptGate()
    devices: dict[tuple[str, float, str], dict[str, Device]] = {}
    invitations: dict[tuple[str, float, str], tuple[str, float, str]] = {}

    async def denied(request: Request) -> Response | None:
        if await asyncio.to_thread(auth.needs_setup):
            return JSONResponse({"error": "Admin setup is required"}, status_code=403)
        given = request.headers.get("x-admin-password", "")
        if not given:
            return JSONResponse({"error": "Admin sign-in required."}, status_code=401)
        try:
            await password_gate.check(lambda: auth.check_password(given))
        except AuthError as error:
            return JSONResponse({"error": str(error)}, status_code=error.status)
        return None

    def route(path: str, methods: list[str]):
        def decorator(handler: Callable[[Request], Any]):
            async def guarded(request: Request) -> Response:
                if (refused := await denied(request)) is not None:
                    return refused
                return await handler(request)

            guarded.__name__ = handler.__name__
            mcp.custom_route(path, methods=methods)(guarded)
            return handler

        return decorator

    @mcp.custom_route("/forge/admin/session", methods=["GET"])
    async def admin_signed_in(request: Request) -> Response:
        return JSONResponse({"signed_in": await denied(request) is None})

    @route("/forge/admin/session", ["POST", "DELETE"])
    async def admin_session(request: Request) -> Response:
        cookie = {"key": SESSION_COOKIE, "httponly": True, "samesite": "strict", "secure": request.url.scheme == "https"}
        response = JSONResponse({"ok": True})
        if request.method == "DELETE":
            await asyncio.to_thread(auth.end_session, request.cookies.get(SESSION_COOKIE, ""))
            response.delete_cookie(**cookie)
        elif not await asyncio.to_thread(auth.check_session, request.headers["x-admin-password"]):
            # Only the password itself starts one, so a session never outlives its 30 days.
            response.set_cookie(**cookie, value=await asyncio.to_thread(auth.start_session), max_age=SESSION_SECONDS)
        return response

    @route("/forge/admin/sandboxes", ["GET", "POST"])
    async def admin_sandboxes(request: Request) -> Response:
        if request.method == "GET":
            items = [sandbox for sandbox in await forge.list() if can_use("admin", sandbox)]
            return JSONResponse({"sandboxes": [sandbox_dict(sandbox) for sandbox in items]})
        data = await read_json(request)
        args = parse_create(data, settings, admin=True)
        apply_settings(forge, settings)
        sandbox = await forge.create(**args)
        return JSONResponse(sandbox_dict(sandbox))

    @route("/forge/admin/sandboxes/{name}", ["PATCH", "DELETE"])
    async def admin_sandbox(request: Request) -> Response:
        name = request.path_params["name"]
        sandbox = await get_accessible(forge, "admin", name)
        if request.method == "DELETE":
            await forge.delete(name)
            for key in list(invitations):
                if key[0] == name:
                    del invitations[key]
                    devices.pop(key, None)
            return JSONResponse({"ok": True})
        data = await read_json(request)
        kwargs: dict[str, Any] = {}
        if "idle_minutes" in data:
            kwargs["idle_minutes"] = data["idle_minutes"]
        if "owner" in data:
            kwargs["owner"] = data["owner"]
        if "grants" in data:
            grants = data["grants"]
            if not isinstance(grants, list) or not all(isinstance(grant, str) for grant in grants):
                raise Invalid("invalid grants")
            kwargs["grants"] = tuple(grants)
        if any(key in data for key in ("cpus", "memory_mb", "pids")):
            kwargs["limits"] = parse_limits(data, sandbox.limits)
        for key in ("network", "lan"):
            if key in data:
                if not isinstance(data[key], bool):
                    raise Invalid("invalid network setting")
                kwargs[key] = data[key]
        updated = await forge.update(name, **kwargs)
        return JSONResponse(sandbox_dict(updated))

    @route("/forge/admin/sandboxes/{name}/now", ["GET"])
    async def admin_now(request: Request) -> Response:
        name = request.path_params["name"]
        now = await forge.look(name)
        work = forge.upkeep.work(name)
        return JSONResponse({
            **now,
            "usage": asdict(now["usage"]) if now["usage"] else None,
            "work": asdict(work) if work else None,
        })

    @route("/forge/admin/sandboxes/{name}/rebuild", ["POST"])
    async def admin_rebuild(request: Request) -> Response:
        await forge.upkeep.rebuild(request.path_params["name"])
        return JSONResponse({"ok": True}, status_code=202)

    @route("/forge/admin/sandboxes/{name}/backups", ["GET", "POST"])
    async def admin_backups(request: Request) -> Response:
        name = request.path_params["name"]
        if request.method == "GET":
            return JSONResponse({"backups": [asdict(one) for one in await forge.upkeep.backups(name)]})
        await forge.upkeep.backup(name)
        return JSONResponse({"ok": True}, status_code=202)

    @route("/forge/admin/sandboxes/{name}/restore", ["POST"])
    async def admin_restore(request: Request) -> Response:
        data = await read_json(request)
        await forge.upkeep.restore(request.path_params["name"], data.get("file"))
        return JSONResponse({"ok": True}, status_code=202)

    def invitation(key: tuple[str, float, str], target: str, *, renew: bool = False) -> PhoneApp:
        token, expires, previous = invitations.get(key, ("", 0.0, ""))
        if renew or target != previous:
            token = secrets.token_urlsafe(24)
            expires = time.monotonic() + 600
            invitations[key] = token, expires, target
        history = tuple(reversed(devices.get(key, {}).values()))
        if not token:
            return PhoneApp("on", paired=True, devices=history)
        return PhoneApp("on", link=target, invite=token if expires > time.monotonic() else "", devices=history)

    @mcp.custom_route("/forge/device", methods=["POST"])
    async def claim_device(request: Request) -> Response:
        body = await read_json(request, 256)
        token = body.get("token")
        if isinstance(token, str) and len(token) == 32:
            for key, (pending, expires, target) in invitations.items():
                if token == pending and expires > time.monotonic():
                    invitations[key] = "", expires, target
                    browser = body.get("browser")
                    if not isinstance(browser, str) or len(browser) != 32:
                        browser = secrets.token_hex(16)
                    name = next((label for label in ("iPhone", "iPad", "Android", "Windows", "Mac", "Linux")
                                 if label in request.headers.get("user-agent", "")), "Browser")
                    history = devices.setdefault(key, {})
                    history.pop(browser, None)
                    history[browser] = Device(name, int(time.time()), ref=hashlib.sha256(token.encode()).hexdigest())
                    return Response(status_code=204)
        return JSONResponse({"error": "This link was used or expired."}, status_code=404)

    @route("/forge/admin/sandboxes/{name}/phone/codex/devices", ["GET"])
    async def codex_devices(request: Request) -> Response:
        clients = await forge.phone.codex_devices(request.path_params["name"])
        return JSONResponse([asdict(client) for client in clients], headers={"Cache-Control": "no-store"})

    @route("/forge/admin/sandboxes/{name}/phone/{app}/devices/{ref}", ["DELETE"])
    async def remove_device(request: Request) -> Response:
        name, app, ref = (request.path_params[field] for field in ("name", "app", "ref"))
        if not re.fullmatch(r"[0-9a-f]{64}", ref):
            raise Invalid("Invalid device reference.")
        if app == "codex":
            await forge.phone.unpair_codex(name, ref)
        elif app in ("claude", "bridge"):
            sandbox = await forge.get(name)
            key = (name, sandbox.created, app)
            history = devices.get(key, {})
            for browser, device in history.items():
                if device.ref == ref:
                    del history[browser]
                    if not history and not invitations[key][0]:
                        del invitations[key]
                    break
            else:
                raise NotFound("Device record not found.")
        else:
            raise Invalid("unknown app")
        return JSONResponse({"ok": True})

    @route("/forge/admin/sandboxes/{name}/phone/{app}/pair", ["POST"])
    async def pair_device(request: Request) -> Response:
        name, app = request.path_params["name"], request.path_params["app"]
        if app == "codex":
            await forge.phone.pair_codex(name)
        elif app in ("claude", "bridge"):
            sandbox = await forge.get(name)
            target = "bridge" if app == "bridge" else (await forge.phone.look(name))["claude"].link
            if not target or (app == "claude" and not target.startswith("https://claude.ai/code")):
                raise Invalid("Turn Claude on first.")
            invitation((name, sandbox.created, app), target, renew=True)
        else:
            raise Invalid("unknown app")
        return JSONResponse({"ok": True})

    @route("/forge/admin/sandboxes/{name}/phone", ["GET"])
    async def admin_phone(request: Request) -> Response:
        name = request.path_params["name"]
        sandbox = await forge.get(name)
        apps = await forge.phone.look(name)
        claude = apps["claude"]
        if claude.step == "on" and claude.link.startswith("https://claude.ai/code"):
            apps["claude"] = invitation((name, sandbox.created, "claude"), claude.link)
        apps["bridge"] = invitation((name, sandbox.created, "bridge"), "bridge")
        return JSONResponse({app: asdict(one) for app, one in apps.items()}, headers={"Cache-Control": "no-store"})

    @route("/forge/admin/sandboxes/{name}/phone/{app}", ["POST", "DELETE"])
    async def admin_phone_app(request: Request) -> Response:
        turn = forge.phone.start if request.method == "POST" else forge.phone.stop
        await turn(request.path_params["name"], request.path_params["app"])
        if request.path_params["app"] == "claude":
            sandbox = await forge.get(request.path_params["name"])
            invitations.pop((sandbox.name, sandbox.created, "claude"), None)
        return JSONResponse({"ok": True})

    @route("/forge/admin/sandboxes/{name}/phone/{app}/code", ["POST"])
    async def admin_phone_code(request: Request) -> Response:
        data = await read_json(request)
        await forge.phone.answer(request.path_params["name"], request.path_params["app"], data.get("code"))
        return JSONResponse({"ok": True})

    @route("/forge/admin/build-log", ["GET"])
    async def admin_build_log(request: Request) -> Response:
        return JSONResponse({"log": forge.backend.build_log()})

    @route("/forge/admin/sandboxes/{name}/start", ["POST"])
    async def admin_start(request: Request) -> Response:
        name = request.path_params["name"]
        await get_accessible(forge, "admin", name)
        await forge.start(name)
        return JSONResponse({"ok": True})

    @route("/forge/admin/sandboxes/{name}/stop", ["POST"])
    async def admin_stop(request: Request) -> Response:
        name = request.path_params["name"]
        await get_accessible(forge, "admin", name)
        await forge.stop(name)
        return JSONResponse({"ok": True})

    @route("/forge/admin/sandboxes/{name}/restart", ["POST"])
    async def admin_restart(request: Request) -> Response:
        await forge.restart(request.path_params["name"])
        return JSONResponse({"ok": True})

    @route("/forge/admin/sandboxes/{name}/open", ["POST"])
    async def admin_open(request: Request) -> Response:
        name = request.path_params["name"]
        await get_accessible(forge, "admin", name)
        data = await read_json(request)
        port = data.get("port")
        if isinstance(port, bool) or not isinstance(port, int) or not 1 <= port <= 65535:
            raise Invalid("invalid port")
        key = web_keys.make(name, port)
        return JSONResponse({"url": web_url(name, port, settings.public_port, key, settings.link_domain)})

    @route("/forge/admin/sandboxes/{name}/terminal", ["POST"])
    async def admin_terminal(request: Request) -> Response:
        name = request.path_params["name"]
        await get_accessible(forge, "admin", name)
        return JSONResponse({"ticket": tickets.make(name)}, headers={"Cache-Control": "no-store"})

    @route("/forge/admin/sandboxes/{name}/upload", ["POST"])
    async def admin_upload(request: Request) -> Response:
        name = request.path_params["name"]
        await get_accessible(forge, "admin", name)
        data = await read_body(request, MAX_UPLOAD_BYTES)
        dest = request.query_params.get("dest") or "."
        files = await forge.upload_zip(name, data, dest)
        return JSONResponse({"files": files})

    @route("/forge/admin/sandboxes/{name}/download", ["GET"])
    async def admin_download(request: Request) -> Response:
        name = request.path_params["name"]
        await get_accessible(forge, "admin", name)
        path = request.query_params.get("path") or "."
        data = await forge.download_zip(name, path)
        return Response(
            content=data,
            media_type="application/zip",
            headers={"Content-Disposition": f'attachment; filename="{name}.zip"'},
        )

    @route("/forge/admin/keys", ["GET", "POST"])
    async def admin_keys(request: Request) -> Response:
        if request.method == "GET":
            return JSONResponse({"keys": await keys.list()})
        data = await read_json(request)
        key = await keys.add(data.get("name"), data.get("public_key"), data.get("owner"))
        return JSONResponse(key)

    @route("/forge/admin/keys/{key_id}", ["DELETE"])
    async def admin_key(request: Request) -> Response:
        if not await keys.delete(request.path_params["key_id"]):
            raise NotFound("key not found")
        return JSONResponse({"ok": True})
