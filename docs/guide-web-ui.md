# Web page

## Before you open it

Start Forge and copy the setup code from the log.

## Sign in and status

`/admin/` sets the password and shows Docker and sandbox image state. `/` asks for the same password.

## Caller tokens

On `/admin/`, create one token per agent. A token is shown once.

## Settings

On `/admin/`: allowed mount folders, maximum sandboxes and the default limits.

## Model files

Forge has no model. **Download** on `/admin/` builds the sandbox image.

## Sandboxes and SSH keys

`/` lists sandboxes with **Start**, **Stop** and **Delete**, and SSH keys with **Delete**. Delete removes the sandbox files. A mounted folder is kept.

It cannot yet create a sandbox, add a key, open a port, set grants or move ZIP files. Use the [API](../README.md#api) for now.

## Try it

`/` has no playground.

## Problems

See [Problems](guide-docker-same-device.md#problems).
