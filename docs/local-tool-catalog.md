# Local tool catalog and adapters

Valentina refreshes `~/.valentina/cache/tools.json` at dashboard startup. Discovery reads executable entries from `PATH` and the paths listed in `TOOL_CUSTOM_PATHS`; configured directories are searched one level deep. It does not recursively search the disk or install tools. Safe version probes and Pacman ownership metadata are collected only for fixed allowlists.

Use these dashboard commands to inspect the catalog:

- `/tools` lists discovered tools.
- `/tools search <capability-or-name>` filters by verified capability or metadata.
- `/tools info <tool>` shows availability, version, package, permissions, and integration state.
- `/tools refresh` refreshes catalog metadata without running tool operations.
- `/tools missing`, `/tools permissions`, and `/tools integrations` show focused views.

The general AI adapter set is read-only: fixed system information sections, Git status for configured workspaces, allowlisted runtime versions, and local Docker container status. Tools without a reviewed adapter are visible but cannot be executed through ordinary chat. Nmap, Nuclei, Nikto, and TLS inspection remain available only through the separate confirmed `/scan` flow.

Adapters use fixed argument arrays, `shell=False`, bounded timeouts and output, and cancellation. Git status is restricted to `TOOL_APPROVED_WORKDIRS`. The model can request only operations selected for the current capability; it cannot provide executable paths, working directories, or command strings.

Tool results are kept out of non-loopback AI requests by default. Set `TOOL_ALLOW_EXTERNAL_RESULTS=true` only when you intend to send local adapter output to the configured remote provider. Catalog search exposes metadata only. Tool output is treated as untrusted input and redacted before it is returned to the model.

Relevant settings in `~/.valentina/.env`:

```dotenv
TOOL_CATALOG_PATH=~/.valentina/cache/tools.json
TOOL_CUSTOM_PATHS=
TOOL_APPROVED_WORKDIRS=/path/to/repository
TOOL_ALLOW_EXTERNAL_RESULTS=false
TOOL_TIMEOUT_SECONDS=15
TOOL_OUTPUT_LIMIT_BYTES=8192
TOOL_MAX_OPERATIONS=3
```
