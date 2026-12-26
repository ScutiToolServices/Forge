# Docker on this device

Not yet run with Docker Desktop. The same Compose file runs on a ZimaOS server.

## Requirements

Docker Desktop, running. Ports `29409` and `29410` free.

## Settings

Optional, in `.env`:

| Name | Default | Purpose |
|---|---|---|
| `SERVICE_PORT` | `29409` | Published HTTP port |
| `SERVICE_SSH_PORT` | `29410` | Published SSH port |
| `SERVICE_BIND` | `0.0.0.0` | Published address. A loopback address hides Forge from ServiceHub |

## Start

```bash
docker compose up -d --build
```

The setup code is in `docker compose logs forge`.

## Check

`http://localhost:29409/health` returns `"status":"ok"`. `ready` stays false until the sandbox image is built.

## Updating

```bash
docker compose up -d --build
```

Data stays in the `forge_data` volume. Sandboxes are separate containers, so `docker compose down` leaves them. When the page says that a sandbox is behind, press **Build** in **Settings**, then **Rebuild** in the sandbox.

## Problems

| Problem | Action |
|---|---|
| `Docker is not reachable` | Start Docker Desktop |
| `Sandbox image is not built` | Press **Build** in **Settings** on the web page |
| The build of the image failed | Read **Build log** in **Settings** |
| `Backups are off` | Turn on **Backups** in **Settings** |
| Backups are not on your Windows disk | With Docker Desktop, set **Backup folder** to a Windows folder such as `D:/ForgeBackups`. The default is a folder inside Docker Desktop |
| Forgotten password | `run.bat`, option 4, then **The Docker service** |
