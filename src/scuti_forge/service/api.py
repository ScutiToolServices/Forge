"""Caller REST API under /api: sandboxes, jobs and ZIP files."""
from __future__ import annotations

import asyncio
import json
import math
from typing import Any

from mcp.server.fastmcp import FastMCP
from starlette._utils import get_route_path
from starlette.requests import ClientDisconnect, Request
from starlette.responses import JSONResponse, Response

from scuti_forge import Forge, Invalid, JobStatus, Limits, NotFound, Sandbox
from scuti_tool_common.tokens import TokenStore

from .access import can_manage, can_use
from .config import apply_settings

MAX_JSON_BYTES = 1024 * 1024
MAX_UPLOAD_BYTES = 200 * 1024 * 1024


class RequestError(Exception):
    """An HTTP problem raised before reaching Forge; the message is safe to show."""

    def __init__(self, status_code: int, message: str) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.message = message


async def read_body(request: Request, limit: int) -> bytes:
    """Read the request body, refusing anything over `limit` bytes."""
    header = request.headers.get("content-length")
    if header is not None:
        try:
            declared = int(header)
        except ValueError:
            raise RequestError(400, "invalid Content-Length") from None
        if declared < 0:
            raise RequestError(400, "invalid Content-Length")
        if declared > limit:
            raise RequestError(413, "request body is too large")
    data = bytearray()
    async for chunk in request.stream():
        if len(data) + len(chunk) > limit:
            raise RequestError(413, "request body is too large")
        data.extend(chunk)
    return bytes(data)


class SharedBodyLimit:
    """Bound bodies before MCP and ToolCommon, which buffer them internally."""

    def __init__(self, app) -> None:
        self.app = app

    async def __call__(self, scope, receive, send) -> None:
        if scope["type"] != "http" or scope["method"] not in {"POST", "PUT", "PATCH"}:
            await self.app(scope, receive, send)
            return
        path = get_route_path(scope).rstrip("/")
        if path != "/mcp" and not path.startswith("/admin/"):
            await self.app(scope, receive, send)
            return
        try:
            body = await read_body(Request(scope, receive), MAX_JSON_BYTES)
        except ClientDisconnect:
            return
        except RequestError as error:
            await JSONResponse({"error": error.message}, status_code=error.status_code)(scope, receive, send)
            return

        async def replay():
            nonlocal body
            if body is None:
                return await receive()
            message = {"type": "http.request", "body": body, "more_body": False}
            body = None
            return message

        await self.app(scope, replay, send)


async def read_json(request: Request, limit: int = MAX_JSON_BYTES) -> dict[str, Any]:
    raw = await read_body(request, limit)
    try:
        data = json.loads(raw)
    except (ValueError, RecursionError):
        raise RequestError(400, "invalid JSON body") from None
    if not isinstance(data, dict):
        raise RequestError(400, "invalid JSON body")
    return data


def sandbox_dict(sandbox: Sandbox) -> dict[str, Any]:
    return {
        "name": sandbox.name,
        "owner": sandbox.owner,
        "created": sandbox.created,
        "network": sandbox.network,
        "limits": {
            "cpus": sandbox.limits.cpus,
            "memory_mb": sandbox.limits.memory_mb,
            "pids": sandbox.limits.pids,
        },
        "idle_minutes": sandbox.idle_minutes,
        "mount": sandbox.mount,
        "grants": list(sandbox.grants),
        "state": sandbox.state,
        "lan": sandbox.lan,
        "backed_up": sandbox.backed_up,
    }


def job_dict(status: JobStatus) -> dict[str, Any]:
    return {
        "job": status.job,
        "done": status.done,
        "exit_code": status.exit_code,
        "output": status.output,
        "offset": status.offset,
    }


async def caller_id(request: Request, tokens: TokenStore) -> str:
    """The token row id for the X-Internal-Token header."""
    provided = request.headers.get("x-internal-token", "")
    row = await asyncio.to_thread(tokens.lookup, provided) if provided else None
    if row is None:
        raise RequestError(401, "Invalid or missing token")
    return str(row["id"])


async def get_accessible(forge: Forge, owner: str, name: str) -> Sandbox:
    """The sandbox when the caller may use it; otherwise the same NotFound as a missing one."""
    try:
        sandbox = await forge.get(name)
    except NotFound:
        raise NotFound("sandbox not found") from None
    if not can_use(owner, sandbox):
        raise NotFound("sandbox not found")
    return sandbox


async def get_managed(forge: Forge, owner: str, name: str) -> Sandbox:
    sandbox = await get_accessible(forge, owner, name)
    if not can_manage(owner, sandbox):
        raise RequestError(403, "Only the owner can delete this sandbox")
    return sandbox


def _positive_number(value: Any, integer: bool) -> float | int:
    if integer:
        if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
            raise Invalid("invalid limits")
        return value
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise Invalid("invalid limits")
    try:
        number = float(value)
    except OverflowError:
        raise Invalid("invalid limits") from None
    if not math.isfinite(number) or number < 0.01:
        raise Invalid("invalid limits")
    return number


def parse_limits(data: dict[str, Any], base: Any) -> Limits:
    """The limits named in the body, the rest from `base`."""
    return Limits(
        cpus=_positive_number(data.get("cpus", base.cpus), integer=False),
        memory_mb=_positive_number(data.get("memory_mb", base.memory_mb), integer=True),
        pids=_positive_number(data.get("pids", base.pids), integer=True),
    )


def parse_create(data: dict[str, Any], settings: Any, *, admin: bool) -> dict[str, Any]:
    """Create arguments from the request body, enforcing who may set what and default caps."""
    if "grants" in data:
        raise Invalid("grants are not allowed")
    if not admin:
        if "mount" in data:
            raise Invalid("mount is not allowed")
        if "owner" in data:
            raise Invalid("owner is not allowed")
    name = data.get("name")
    if not isinstance(name, str):
        raise Invalid("invalid sandbox name")
    network = data.get("network", True)
    if not isinstance(network, bool):
        raise Invalid("invalid network setting")
    lan = data.get("lan", True)
    if not isinstance(lan, bool):
        raise Invalid("invalid network setting")
    limits = parse_limits(data, settings)
    idle_minutes = data.get("idle_minutes", settings.idle_minutes)
    if isinstance(idle_minutes, bool) or not isinstance(idle_minutes, int) or idle_minutes < 0:
        raise Invalid("invalid idle_minutes")
    if not admin:
        default_idle = int(settings.idle_minutes)
        if (
            limits.cpus > settings.cpus
            or limits.memory_mb > settings.memory_mb
            or limits.pids > settings.pids
            or (default_idle != 0 and (idle_minutes == 0 or idle_minutes > default_idle))
        ):
            raise Invalid("requested limits exceed the service defaults")
    owner = "admin"
    mount = None
    if admin:
        owner_value = data.get("owner", "admin")
        if owner_value is None:
            owner_value = "admin"
        if not isinstance(owner_value, str):
            raise Invalid("invalid owner")
        owner = owner_value
        mount_value = data.get("mount")
        if mount_value is not None and not isinstance(mount_value, str):
            raise Invalid("invalid mount path")
        mount = mount_value
    return {
        "name": name,
        "owner": owner,
        "network": network,
        "lan": lan,
        "limits": limits,
        "idle_minutes": idle_minutes,
        "mount": mount,
    }


def register_api(mcp: FastMCP, *, forge: Forge, tokens: TokenStore, settings: Any) -> None:
    async def owner_of(request: Request) -> str:
        return await caller_id(request, tokens)

    @mcp.custom_route("/api/sandboxes", methods=["GET", "POST"])
    async def sandboxes(request: Request) -> Response:
        owner = await owner_of(request)
        if request.method == "GET":
            items = [sandbox for sandbox in await forge.list() if can_use(owner, sandbox)]
            return JSONResponse({"sandboxes": [sandbox_dict(sandbox) for sandbox in items]})
        data = await read_json(request)
        args = parse_create(data, settings, admin=False)
        apply_settings(forge, settings)
        sandbox = await forge.create(
            name=args["name"],
            owner=owner,
            network=args["network"],
            lan=args["lan"],
            limits=args["limits"],
            idle_minutes=args["idle_minutes"],
            mount=None,
        )
        return JSONResponse(sandbox_dict(sandbox))

    @mcp.custom_route("/api/sandboxes/{name}", methods=["GET", "DELETE"])
    async def sandbox_item(request: Request) -> Response:
        owner = await owner_of(request)
        name = request.path_params["name"]
        if request.method == "GET":
            sandbox = await get_accessible(forge, owner, name)
            return JSONResponse(sandbox_dict(sandbox))
        await get_managed(forge, owner, name)
        await forge.delete(name)
        return JSONResponse({"ok": True})

    @mcp.custom_route("/api/sandboxes/{name}/start", methods=["POST"])
    async def start(request: Request) -> Response:
        owner = await owner_of(request)
        name = request.path_params["name"]
        await get_accessible(forge, owner, name)
        await forge.start(name)
        return JSONResponse({"ok": True})

    @mcp.custom_route("/api/sandboxes/{name}/stop", methods=["POST"])
    async def stop(request: Request) -> Response:
        owner = await owner_of(request)
        name = request.path_params["name"]
        await get_accessible(forge, owner, name)
        await forge.stop(name)
        return JSONResponse({"ok": True})

    @mcp.custom_route("/api/sandboxes/{name}/run", methods=["POST"])
    async def run(request: Request) -> Response:
        owner = await owner_of(request)
        name = request.path_params["name"]
        await get_accessible(forge, owner, name)
        data = await read_json(request)
        command = data.get("command")
        if not isinstance(command, str):
            raise Invalid("invalid command")
        timeout = data.get("timeout", 60)
        if isinstance(timeout, bool) or not isinstance(timeout, (int, float)) or not 0 <= timeout <= 600:
            raise Invalid("invalid timeout")
        cwd = data.get("cwd", "/workspace")
        status = await forge.run(name, command, timeout=timeout, cwd=cwd)
        return JSONResponse(job_dict(status))

    @mcp.custom_route("/api/sandboxes/{name}/jobs/{job}", methods=["GET", "DELETE"])
    async def job_route(request: Request) -> Response:
        owner = await owner_of(request)
        name = request.path_params["name"]
        job = request.path_params["job"]
        await get_accessible(forge, owner, name)
        if request.method == "DELETE":
            await forge.kill(name, job)
            return JSONResponse({"ok": True})
        offset_text = request.query_params.get("offset")
        if offset_text is None or offset_text == "":
            offset = 0
        else:
            try:
                offset = int(offset_text)
            except ValueError:
                raise Invalid("invalid offset") from None
        status = await forge.job(name, job, offset)
        return JSONResponse(job_dict(status))

    @mcp.custom_route("/api/sandboxes/{name}/upload", methods=["POST"])
    async def upload(request: Request) -> Response:
        owner = await owner_of(request)
        name = request.path_params["name"]
        await get_accessible(forge, owner, name)
        data = await read_body(request, MAX_UPLOAD_BYTES)
        dest = request.query_params.get("dest") or "."
        files = await forge.upload_zip(name, data, dest)
        return JSONResponse({"files": files})

    @mcp.custom_route("/api/sandboxes/{name}/download", methods=["GET"])
    async def download(request: Request) -> Response:
        owner = await owner_of(request)
        name = request.path_params["name"]
        await get_accessible(forge, owner, name)
        path = request.query_params.get("path") or "."
        data = await forge.download_zip(name, path)
        return Response(
            content=data,
            media_type="application/zip",
            headers={"Content-Disposition": f'attachment; filename="{name}.zip"'},
        )
