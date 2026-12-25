# Forge

Local sandbox service for agents and people. HTTP (web page, API, MCP) on port `29409`, SSH on port `29410`. Each sandbox is a Docker container with its own workspace. Forge uses no model.

**Status:** tested with a fake Docker backend only. No sandbox image has been built and no real sandbox has run.

## API

Callers send `X-Internal-Token`. Create one token per agent on the web page (`/`).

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
2. Open `http://localhost:29409/` and set the password with the setup code from the log.
3. Press **Build** in **Settings**. This builds the sandbox image.
4. Create a token for each agent in **Tokens**.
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

The user name is the sandbox name. Only public keys work. Add a key in **SSH keys** on the web page, or with the admin API:

```bash
curl -X POST http://localhost:29409/forge/admin/keys -H "X-Admin-Password: <password>" -d '{"name":"laptop","public_key":"ssh-ed25519 AAAA...","owner":"admin"}'
```

```bash
ssh <name>@localhost -p 29410
```

Shell, commands, SFTP and local port forwarding to the sandbox work. `owner` is `admin` or a token id.

### A sandbox in the Claude desktop app

The app can run Claude Code inside a sandbox, so its file tools work there and the files stay in `/workspace`.

1. Do steps 1 to 3 of [Claude Code chats in a sandbox](#claude-code-chats-in-a-sandbox).
2. In the Code tab, open the environment menu of a new session, choose **Add SSH connection** and enter `forge-<name>`. If the login is refused, set **SSH key** to your private key, such as `~/.ssh/id_ed25519`.
3. Choose the folder `/workspace` or a project below it.

The app installs Claude Code in the sandbox's home folder and signs it in there. Do not share that sandbox with other tokens. A stop keeps this folder, a delete does not.

To see the files on the server, mount a folder when you create the sandbox. Forge makes it if it is missing. A folder that already has files keeps its owner, so user id `1000` must be able to write to it. A mounted folder stays when the sandbox is deleted.

### Claude Code chats in a sandbox

The sandbox image has `tmux`, so a chat on your PC can keep a shell open in a sandbox with `tssh.py` from `scuti-stack`. Each chat gets its own tmux session, `chat-<id>`.

1. On the settings page, set **Default idle stop (minutes)** to 0, then create the sandbox. An idle stop ends every tmux session; files in `/workspace` stay.
2. Add the sandbox to `~/.ssh/config` on your PC:

   ```
   Host forge-<name>
     HostName <server>
     Port 29410
     User <name>
   ```

3. Run `ssh forge-<name>` once yourself and accept the host key.
4. Tell the chat to work in `forge-<name>`, folder `/workspace`. It runs `python scuti-stack/hooks/ssh_guard/tssh.py forge-<name> run "<cmd>"`.

Chats share `/workspace`. Give each chat its own folder or git worktree when they edit the same project. A sandbox made from an older image has no `tmux`: build the image again on the settings page and create a new sandbox.

## Admin page

`/` holds sandboxes, SSH keys, caller tokens, settings and the image build. `/admin/` leads there. See [the web page guide](docs/guide-web-ui.md).

## Settings and environment

| Setting (web page) | Default |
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
- A command that Forge itself times out keeps running inside the sandbox.
- Run directly on Windows, input to an SSH command does not close (`ssh box "cat > file"` waits).
- ZIP upload skips `.env` files, `.secrets`, `secrets`, `node_modules` and `.venv`. Limit 200 MB.

## Tests

```bash
uv run --extra service python -m pytest tests -q
```

`tests/test_jobs.py` runs on Linux only.

## Try it from the web page

The web page has no playground. Call `GET /health`, then create a sandbox with a token.

## Documentation

- [Deployment](deployment.md)
- [Changelog](CHANGELOG.md)
- [Purpose](docs/purpose.md)
- [Web page](docs/guide-web-ui.md)
- [Docker on this device](docs/guide-docker-same-device.md)
- [Docker on another device](docs/guide-docker-deployment-device.md)
- [Without Docker](docs/guide-no-docker-same-device.md)
