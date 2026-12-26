# Docker on another device

## Requirements

Docker and git on the server. `tools/deploy.local.ini` copied from `tools/deploy.local.example.ini`.

## Steps

1. On this PC, open `run.bat`, choose **Deploy**, then **Publish**.
2. On the server, clone the `live` branch and start it:

```bash
git clone -b live https://github.com/ScutiToolServices/Forge.git
cd Forge
sudo docker compose up -d --build
```

Keep the folder name `Forge`: Compose names the data volume after it. On ZimaOS `/root` is read-only, so write `sudo DOCKER_CONFIG=/DATA/.docker docker compose up -d --build`.

## Check

See [Check](guide-docker-same-device.md#check).

## Updating

Publish again. Then, in the folder on the server:

```bash
git pull && sudo docker compose up -d --build
```

### A copy that came from a ZIP

Run this once in its folder to turn it into a git copy. Files of Forge are replaced; the data volume and the sandboxes stay.

```bash
sudo chown -R "$USER" . && git init -q -b live && git remote add origin https://github.com/ScutiToolServices/Forge.git && git fetch -q origin live && git reset -q --hard origin/live && git branch -u origin/live
```

## Releasing

`run.bat`, **Deploy**, **Release**. Releasing is public.

## Problems

See [Problems](guide-docker-same-device.md#problems). Web app links use `*.localhost`, which leads another device to itself: use the SSH command the page shows, or set **Domain for web app links** in **Settings**.
