# Without Docker

The service runs directly on Windows. Sandboxes are still Docker containers, so Docker Desktop must run. Forge reaching Docker from Windows is not yet tried.

## Requirements

uv and Docker Desktop.

## Start

`run.bat`, option 1. Data is kept in `.data`.

## Check

`http://localhost:29409/health` returns `"status":"ok"`.

## Stop

Press Ctrl+C. Sandboxes keep their state; idle stop does not run while Forge is stopped.

## Tests

```bash
uv run --extra service python -m pytest tests -q
```

## Problems

See [Problems](guide-docker-same-device.md#problems). To reset the password: `run.bat`, option 4, then **The local service**.
