---
title: Connect your agent
---

# Connect your agent

`plumbbridge serve` is an MCP server over stdio: your client starts it and talks to it. You never
run `serve` by hand. `plumbbridge config` takes the same options as `serve` and sets the client up.

Examples below use `openapi.json` and `https://api.example.com`: use your description and API root.

## Claude Code

### One step: the plugin

The repository is a Claude Code plugin marketplace. Inside Claude Code:

```text
/plugin marketplace add plumbnote/plumbbridge
/plugin install plumbbridge@plumbbridge
```

The plugin brings the PlumbBridge skill and an MCP server that runs
`uvx plumbbridge serve "$PLUMBBRIDGE_SPEC" --base-url "$PLUMBBRIDGE_BASE_URL"`. Set those two
environment variables before you start Claude Code (`PLUMBBRIDGE_BASE_URL` may be empty: the
description's first `servers` entry is then used). It needs [uv](https://docs.astral.sh/uv/) for `uvx`.
The plugin serves read-only operations only and sends no credentials; for `--tool` or
`--header-env`, use the command below instead.

### Or one command

```sh
plumbbridge config openapi.json --base-url https://api.example.com --client claude-code
```

prints a `claude mcp add --scope user ...` command. Run it yourself; PlumbBridge never runs it.

To teach Claude Code when and how to use PlumbBridge without the plugin:

```sh
plumbbridge skill install
```

## Clients PlumbBridge configures for you

```sh
plumbbridge config openapi.json --base-url https://api.example.com --client claude-desktop
plumbbridge config openapi.json --base-url https://api.example.com --client cursor
plumbbridge config openapi.json --base-url https://api.example.com --client gemini
```

Each writes the server into that client's config file (Claude Desktop's
`claude_desktop_config.json`, `~/.cursor/mcp.json`, `~/.gemini/settings.json`), keeps every other
server and setting, and saves a `.bak` copy first. A file that is not valid JSON is refused and left
alone. Add `--print` to see the result without writing. Restart the client afterwards.

## Clients you configure with a printed command or snippet

```sh
plumbbridge config openapi.json --base-url https://api.example.com --client codex
plumbbridge config openapi.json --base-url https://api.example.com --client opencode
plumbbridge config openapi.json --base-url https://api.example.com --client vscode
```

Codex and OpenCode get a command to run; VS Code gets a `.vscode/mcp.json` snippet. OpenCode's
`mcp add` takes no environment values: see [OpenCode](OPENCODE.md) for credentials.

## Any other MCP client

```sh
plumbbridge config openapi.json --base-url https://api.example.com > mcp.json
```

prints a standard `"mcpServers"` block with absolute paths. It runs `serve` with the Python that ran
`config`, because clients often start servers without your shell's `PATH`.

## Credentials

```sh
plumbbridge config openapi.json --base-url https://api.example.com --header-env Authorization=API_AUTH --client claude-desktop
```

The entry gets `"env": {"API_AUTH": "<value of the Authorization header>"}`. Replace the placeholder
with the real value in the client's config. PlumbBridge never reads or writes a secret while
configuring, and `--header-env` needs `--base-url`: credentials only go to a host you name.

## What the agent gets

- One tool per exposed operation, plus the read-only `plumbbridge_get_reference` tool.
- The resources `plumbbridge://guide`, `plumbbridge://spec` and `plumbbridge://examples/warehouse`.
- The prompts `explore_api`, `plan_call` and `explain_error`.

See [MCP reference](MCP.md).

## MCP Registry

PlumbBridge is described for the official MCP Registry as `io.github.plumbnote/plumbbridge`
([server.json](https://github.com/plumbnote/plumbbridge/blob/main/server.json)); each release
from 0.2.0 on is listed there automatically.
