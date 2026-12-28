# Forge

Local sandbox service for agents and people. HTTP (web page, API, MCP) on port `29409`, SSH on port `29410`. Each sandbox is a Docker container with its own workspace. Forge uses no model.

**Status:** runs in Docker on a ZimaOS server, with sandboxes used from the Claude desktop app, Codex and ClaudeBridge. Rebuild, backup and restore, and “internet only” work there too. Scheduled backups, changed limits and links through a domain are tested with a fake Docker backend only.

## API

Callers send `X-Internal-Token`. Create one token per agent on the web page (`/`).

| Route | Purpose |
|---|---|
| `GET /health` | No token. `ready` is true when Docker answers and the sandbox image is built |
| `GET`, `POST /api/sandboxes` | List; create `{name, network?, lan?, cpus?, memory_mb?, pids?, idle_minutes?}` |
| `GET`, `DELETE /api/sandboxes/{name}` | One sandbox. Only its owner can delete it; a shared token gets 403 |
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

## Terminal

Open a sandbox on the web page and press **Terminal** for a shell in `/workspace`. It needs no SSH key and works on every device that is signed in. The shell runs in `tmux` (server `forge-web`, session `web`), so programs keep running when the page closes, until the sandbox stops. Anyone signed in to the page can run commands in every sandbox.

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

The app installs Claude Code in the sandbox's home folder and signs it in there. Do not share that sandbox with other tokens. A stop and a rebuild keep this folder, a delete does not.

To see the files on the server, mount a folder when you create the sandbox. Forge makes it if it is missing. A folder that already has files keeps its owner, so user id `1000` must be able to write to it. A mounted folder stays when the sandbox is deleted.

### A sandbox in Codex

The Codex app can run Codex inside a sandbox over SSH. The sandbox needs network.

1. Do steps 1 to 3 of [Claude Code chats in a sandbox](#claude-code-chats-in-a-sandbox).
2. Run this on your PC. It installs Codex in the sandbox and shows a link and a code to sign in. If ChatGPT refuses the code, allow device code login in its security settings.

   ```bash
   ssh -t forge-<name> "test -d /home/agent && curl -fsSL https://chatgpt.com/codex/install.sh | CODEX_NON_INTERACTIVE=1 sh && { test -e ~/.codex/config.toml || printf 'sandbox_mode = \042danger-full-access\042\n' > ~/.codex/config.toml; } && ~/.local/bin/codex login --device-auth"
   ```

3. In the Codex app open **Settings**, then **Connections**, add or turn on `forge-<name>` and choose `/workspace` or a project below it. Without the app, run `codex` in the sandbox.

Codex's own command sandbox needs user namespaces, which a Forge sandbox does not allow. `sandbox_mode = "danger-full-access"` turns it off, so the Forge sandbox is the only boundary: Codex can use all its files and its network. An existing `config.toml` is not changed; set `sandbox_mode` there yourself. Codex stays signed in in the home folder, so do not share that sandbox.

### A sandbox on all your devices

Open the sandbox on the page and press **All devices**. No SSH and no VPN is needed for Claude and Codex: the sandbox only makes outgoing connections.

- **Claude**: **Turn on** installs Claude Code if it is missing, asks you to sign in the first time and starts [Remote Control](https://code.claude.com/docs/en/remote-control) in `/workspace`. It answers that program's questions about trusting the folder and turning on Remote Control with yes. Then scan the QR code with the phone; it opens the session in the Claude app. On any other device open [claude.ai/code](https://claude.ai/code) or **Code** in the Claude app with the same account and choose `Forge <name>`. It holds up to 32 chats at the same time, all in `/workspace`; chats started over SSH are not among them. Needs a paid Claude plan.
- **Codex**: **Turn on** does the same with `codex remote-control` and shows a pairing code for the ChatGPT app. This command is experimental, and OpenAI's documentation covers only computers with Windows or macOS. It cannot start while the Codex app of another device holds the sandbox: stop and start the sandbox, then turn it on first.
- **ClaudeBridge**: **Open** leads to port 29654 of the same server, where its server version listens. Add the sandbox there once under **SSH connections**.

A sandbox does not stop when idle while Claude or Codex is on. A stop or a rebuild ends the connection, and Forge turns it on again within a minute after the sandbox starts, until you press **Turn off**. After a restart of the server, start the sandbox first. When a connection fails, Forge tries again after 5 minutes, then after 10, 20 and so on. Claude brings earlier chats back only within about four hours. The sign-ins stay in the home folder, so do not share that sandbox. The first installation downloads several hundred MB.

### Claude Code chats in a sandbox

The sandbox image has `tmux`, so a chat on your PC can keep a shell open in a sandbox with `tssh.py` from `scuti-stack`. Each chat gets its own tmux session, `chat-<id>`.

1. Set the idle stop of the sandbox to 0 under **Limits and network**. An idle stop ends every tmux session; files in `/workspace` stay.
2. Add the sandbox to `~/.ssh/config` on your PC:

   ```
   Host forge-<name>
     HostName <server>
     Port 29410
     User <name>
     IdentityFile ~/.ssh/id_ed25519
   ```

3. Run `ssh forge-<name>` once yourself and accept the host key.
4. Tell the chat to work in `forge-<name>`, folder `/workspace`. It runs `python scuti-stack/hooks/ssh_guard/tssh.py forge-<name> run "<cmd>"`.

Chats share `/workspace`. Give each chat its own folder or git worktree when they edit the same project. A sandbox made from an older image has no `tmux`: build the image again on the settings page, then press **Rebuild** in the sandbox.

## Admin page

`/` holds sandboxes, SSH keys, caller tokens, settings and the image build. `/admin/` leads there. See [the web page guide](docs/guide-web-ui.md).

## Settings and environment

| Setting (web page) | Default |
|---|---|
| Allowed mount folders | empty (mounts off) |
| Maximum sandboxes | 10 |
| Default CPUs, memory, processes | 2, 4096 MB, 512 |
| Default idle stop | 30 minutes (0 never stops) |
| Backups | off |
| Backup folder | `/DATA/ForgeBackups` (also when empty) |
| Hours between backups | 0 (only by hand) |
| Backups to keep per sandbox | 7 |
| Domain for web app links | empty (links work only on the server itself) |

Start-up values are in [the Docker guide](docs/guide-docker-same-device.md#settings).

## Network of a sandbox

| Choice | `network`, `lan` | Reaches |
|---|---|---|
| Internet and local network (default) | `true`, `true` | Everything the server reaches |
| Internet only | `true`, `false` | The internet, not the server, your router or other devices at home |
| Off | `false` | Nothing |

“Internet only” blocks the private address ranges with routes, which the sandbox user cannot change, and uses public DNS. A change of network rebuilds the sandbox.

## Programs in a sandbox

The image has Python, uv, Node, pnpm, git, a C compiler, `tmux`, `ffmpeg`, fonts and the system libraries of headless Chrome. Chrome itself is not in it: tools such as Playwright and HyperFrames download the version they need into `/home/agent`. Chrome's own sandbox cannot start there, so turn it off (`--no-sandbox`) and open only pages you trust. A sandbox has no root, so `apt-get install` does not work. Rendering uses the CPU.

## Rebuild and backups

**Rebuild** makes the container again from the current image. `/workspace`, `/home/agent` and the settings stay. Running programs stop, and anything installed elsewhere is lost. The first rebuild of a sandbox made before this version also moves its home folder to its own volume.

A **backup** is one `.tar.gz` file with the workspace and the home folder (without `.cache`), in `<backup folder>/<sandbox>/`. It holds sign-ins and secrets, so keep the folder private. A running sandbox is not stopped for a backup, so a file that changes at that moment can be incomplete. A **restore** saves the present state first, then puts the files of the backup back; files made later stay. Backups stay when the sandbox is deleted. A sandbox made before homes had their own volume must be rebuilt once before its first backup.

## Limits worth knowing

- A container is weaker isolation than a virtual machine.
- Forge holds the Docker socket, which gives near-full control of the Docker host.
- With “Internet and local network”, sandbox code can reach your LAN and services on the server.
- A token cannot exceed the default limits, mount folders or see other tokens' sandboxes.
- Web app links expire after one hour. Without a link domain they (`http://p<port>-<name>.localhost:29409/`) work only in a browser on the server itself; from another device use `ssh -N -L <port>:localhost:<port> -p 29410 <name>@<server>`, or set **Domain for web app links**.
- A link domain such as `192-168-1-5.sslip.io` uses a public DNS service, which sees the names of your sandboxes. Some routers block names that lead to a home address.
- A command that outlasts the `timeout` of `run` goes on as a job. Stop it with `DELETE .../jobs/{job}`.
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
