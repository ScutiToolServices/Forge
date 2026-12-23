# Forge

Local sandbox service for agents and people. HTTP (web page, API, MCP) on port `29409`, SSH on port `29410`. Each sandbox is a Docker container with its own workspace. Forge uses no model.

**Status:** tested with a fake Docker backend only. No sandbox image has been built and no real sandbox has run. The web page is incomplete.

## API

Callers send `X-Internal-Token`. Create one token per agent on the admin page (`/admin/`).

| Route | Purpose |
|---|---|
| `GET /health` | No token. `ready` is true when Docker answers and the sandbox image is built |
| `GET`, `POST /api/sandboxes` | List; create `{name, network?, cpus?, memory_mb?, pids?, idle_minutes?}` |
| `GET`, `DELETE /api/sandboxes/{name}` | One sandbox |
| `POST /api/sandboxes/{name}/start`, `/stop` | Start or stop |
| `POST /api/sandboxes/{name}/run` | `{command, timeout?, cwd?}` returns a job |
| `GET`, `DELETE /api/sandboxes/{name}/jobs/{job}` | Read output from `?offset=`, or stop the job |
| `POST /api/sandboxes/{name}/upload`, `GET .../download` | ZIP in, ZIP out |

MCP is at `/mcp` with the tools `tool_forge_create`, `list`, `start`, `stop`, `delete`, `run`, `job`, `kill`, `read_file`, `write_file`, `list_files` and `open_port` (each name starts with `tool_forge_`).

## Setup

1. Start the service: `run.bat` option 1, or `docker compose up -d --build`.
2. Open `http://localhost:29409/admin/` and set the password with the setup code from the log.
3. Press **Download** on the admin page. This builds the sandbox image.
4. Create a token for each agent on the admin page.
5. Register the agent (not yet tried with a live agent).

Claude Code:

```bash
claude mcp add --transport http forge http://localhost:29409/mcp --header "X-Internal-Token: <token>"
```

Codex (`~/.codex/config.toml`):

```toml
[mcp_servers.forge]
url = "http://localhost:29409/mcp"
http_headers = { "X-Internal-Token" = "<token>" }
```

opencode (`opencode.json`):

```json
{"mcp": {"forge": {"type": "remote", "url": "http://localhost:29409/mcp", "headers": {"X-Internal-Token": "<token>"}}}}
```

## Registering in Armory

Citadel can connect to `/mcp` with its own token. Not yet tried.

## SSH

The user name is the sandbox name. Only public keys work. Add a key with the admin API (the web page cannot add one yet):

```bash
curl -X POST http://localhost:29409/forge/admin/keys -H "X-Admin-Password: <password>" -d '{"name":"laptop","public_key":"ssh-ed25519 AAAA...","owner":"admin"}'
```

```bash
ssh <name>@localhost -p 29410
```

Shell, commands, SFTP and local port forwarding to the sandbox work. `owner` is `admin` or a token id.

## Admin page

`/admin/` holds the password, caller tokens, settings and the image build. `/` lists sandboxes and SSH keys. See [the web page guide](docs/guide-web-ui.md).

## Settings and environment

| Setting (admin page) | Default |
|---|---|
| Allowed mount folders | empty (mounts off) |
| Maximum sandboxes | 10 |
| Default CPUs, memory, processes | 2, 4096 MB, 512 |
| Default idle stop | 30 minutes (0 never stops) |

Start-up values are in [the Docker guide](docs/guide-docker-same-device.md#settings).

## Limits worth knowing

- A container is weaker isolation than a virtual machine.
- Forge holds the Docker socket, which gives near-full control of the Docker host.
- With network on, sandbox code can reach your LAN and services on your PC.
- A token cannot exceed the default limits, mount folders or see other tokens' sandboxes.
- Web app links (`http://p<port>-<name>.localhost:29409/`) work only in a browser on the same PC and expire after one hour.
- Over SSH, standard error arrives mixed into standard output.
- A command that Forge itself times out keeps running inside the sandbox.
- Run directly on Windows, input to an SSH command does not close (`ssh box "cat > file"` waits).
- ZIP upload skips `.env` files, `.secrets`, `secrets`, `node_modules` and `.venv`. Limit 200 MB.

## Tests

```bash
uv run --extra service python -m pytest tests -q
```

`tests/test_jobs.py` runs on Linux only.

## Try it from the admin page

The shared admin page has no playground for Forge. Call `GET /health`, then create a sandbox with a token.

## Documentation

- [Deployment](deployment.md)
- [Changelog](CHANGELOG.md)
- [Purpose](docs/purpose.md)
- [Web page](docs/guide-web-ui.md)
- [Docker on this device](docs/guide-docker-same-device.md)
- [Docker on another device](docs/guide-docker-deployment-device.md)
- [Without Docker](docs/guide-no-docker-same-device.md)
- [Design](docs/superpowers/specs/2026-12-15-forge-sandbox-design.md)
- [Delegation plan](docs/superpowers/plans/2026-12-15-forge-plan.md)
- [Web UI plan](docs/superpowers/plans/2026-12-15-forge-web-ui-plan.md)
