"""python -m scuti_forge.service.run or the forge script."""
from __future__ import annotations

import logging
import sys
from pathlib import Path

import uvicorn
from scuti_tool_common.admin_auth import AdminAuth
from scuti_tool_common.runtime import load_env_file

from .app import build_app
from .config import load_settings, make_config
from .ssh import serve_ssh

logger = logging.getLogger(__name__)


def serve(app, *, ssh=None, **options) -> None:
    """uvicorn.run, plus the admin page link and SSH gateway on the same loop."""

    class Server(uvicorn.Server):
        async def startup(self, sockets=None):
            self.ssh_acceptor = None
            await super().startup(sockets)
            if not self.started or self.should_exit:
                return
            host = "127.0.0.1" if self.config.host in ("0.0.0.0", "::") else self.config.host
            print(f"INFO:     Admin page: http://{host}:{self.config.port}/admin/", flush=True)
            if ssh is not None:
                try:
                    self.ssh_acceptor = await serve_ssh(
                        app.state.forge,
                        app.state.key_store,
                        app.state.tokens,
                        ssh.host,
                        ssh.ssh_port,
                        ssh.data_dir,
                    )
                except Exception:
                    logger.exception("SSH gateway failed to start")

        async def shutdown(self, sockets=None):
            acceptor, self.ssh_acceptor = self.ssh_acceptor, None
            if acceptor is not None:
                try:
                    acceptor.close()
                    await acceptor.wait_closed()
                except Exception:
                    logger.exception("SSH gateway failed to stop cleanly")
            await super().shutdown(sockets)

    Server(uvicorn.Config(app, **options)).run()


def main() -> None:
    if "--dotenv" in sys.argv[1:]:
        env_file = Path.cwd() / ".env"
        if env_file.is_file():
            names = load_env_file(env_file)
            print(f".env: loaded {', '.join(names) or 'no variables'} (names only; a real environment variable wins)", flush=True)
        else:
            print(".env: no file in the service folder", flush=True)
    settings = load_settings()
    if "reset-password" in sys.argv[1:]:
        print("Admin setup code:", AdminAuth(settings.data_dir).reset_password())
        return
    config = make_config(settings)
    serve(
        build_app(settings, config=config),
        ssh=settings,
        host=settings.host,
        port=settings.port,
        log_level="info",
        access_log=False,  # request paths can carry forge_key web keys
        http="h11",
        ws="wsproto",
    )


if __name__ == "__main__":
    main()
