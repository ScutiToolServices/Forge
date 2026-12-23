# Purpose

**Kind:** code → command results

**Tags:** `cpu`, `mcp`, `http`

| | |
|---|---|
| Input | Commands, files or a ZIP archive, for a named sandbox. SSH sessions. |
| Output | Command output and exit code, files, ZIP archives, and web pages served from inside a sandbox. |
| Needs | Docker. No model. The sandbox image is built once from the admin page. |
| Runs on | CPU. |

**Use for:** running agent or project code away from the rest of your PC.
**Not for:** hostile code that needs virtual machine isolation (not provided), or GPU work.
