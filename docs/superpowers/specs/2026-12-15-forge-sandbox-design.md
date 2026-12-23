# Forge: local sandbox service (design)

Approved in chat on 2026-12-15. Interfaces are in `../../../AGENTS.md`. Prompts are in `../plans/2026-12-15-forge-plan.md`.

## Goal

Claude Code, Codex, opencode and later Citadel connect to one local service, place code in isolated sandboxes and run it there.

- One service manages many sandboxes.
- Outside mode first: agents run on the PC and connect by MCP or SSH.
- Inside mode later: agents run in the sandbox. The sandbox image stays swappable for this.
- No models. The package and service pair still applies.

## Structure

| Part | Job |
|---|---|
| Sandbox manager (package) | Create, start, stop, delete, limits, idle stop, jobs, files |
| Backend interface | Docker first, microVM possible later |
| HTTP port 29409 | Web UI, API, MCP, web app proxy, `/health` |
| SSH port 29410 | Shell, SFTP, local port forwarding |
| SQLite and data folder | Sandboxes, caller tokens, SSH keys, settings |
| Sandbox image | Git, Python with uv, Node with pnpm, build tools |

A second port for SSH is an agreed exception to the "one service, one port" rule.

## Behaviour

- Defaults: 2 CPU, 4 GB, 512 processes, stop after 30 minutes idle.
- A running command, SSH session or proxied connection counts as activity.
- Commands run as jobs. A caller reads long output later by job ID.
- Code gets in by copy (git clone, file tools, ZIP upload) or by mounting a Windows folder, chosen per sandbox. ZIP upload skips `.env`, `.secrets`, `node_modules`, `.venv`.
- Only the admin sets a mount, from allowed folders. Deleting a sandbox never deletes a mounted folder.

## Access and containment

- Web UI: admin password, set on first run with a setup code from the logs.
- MCP and API: one token per agent. A token sees only its own sandboxes unless the admin grants more.
- SSH: public keys only, with the same limits as the linked token.
- Non-root user, no privileged containers, all capabilities dropped, no new privileges.
- Sandboxes cannot see each other. Network is on or off per sandbox, on by default.
- Sandboxes never get the Docker socket.

## Known risks

- Containers are weaker isolation than VMs.
- Forge holds the Docker socket, which gives near-full control of the Docker host.
- With network on, sandbox code can reach the LAN and services on the PC. An outbound filter comes later.
- Forge cannot resolve Windows junctions or symlinks from its container, so a mount check is by path text only.
- If Docker is down, Forge starts and every tool returns a clear error.

## Later

Inside mode, outbound filter, microVM backend, GPU access, snapshots, Citadel-side integration.
