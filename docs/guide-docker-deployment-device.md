# Docker on another device

Not yet run. The Forge repository on GitHub does not exist yet.

## Requirements

Docker and git on the server. `tools/deploy.local.ini` copied from `tools/deploy.local.example.ini`.

## Steps

1. On this PC, open `run.bat`, choose **Deploy**, then **Publish**.
2. On the server, clone the `live` branch into the deploy folder.
3. Start it as in [Docker on this device](guide-docker-same-device.md#start).

## Check

See [Check](guide-docker-same-device.md#check).

## Updating

Publish again, run `git pull` on the server, then start as above.

## Releasing

`run.bat`, **Deploy**, **Release**. Releasing is public.

## Problems

See [Problems](guide-docker-same-device.md#problems). Web app links use `*.localhost`, so they do not work from another device.
