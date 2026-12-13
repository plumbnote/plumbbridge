---
name: plumbbridge
description: Turn an HTTP API's OpenAPI description into MCP tools an agent can call, with PlumbBridge. Use when the user wants an agent to use an existing REST API, has an openapi.json, or asks to connect an API to Claude, Cursor, VS Code or a terminal agent.
---

# PlumbBridge

PlumbBridge reads an OpenAPI 3 description (JSON) and serves its operations as MCP tools over
stdio, one tool per operation. It is a local process; the only network calls are the API calls
the user configures. Standard-library Python, no account.

## Try it first

`plumbbridge demo` runs the bundled warehouse sample end to end against a simulated API on
127.0.0.1. Nothing leaves the machine. Suggest it when the user is new to PlumbBridge.

## Point it at an OpenAPI file

1. Inspect, without calling anything:
   `plumbbridge tools openapi.json`
   stdout is the tool JSON; stderr says what is exposed, what is not, and what was skipped and why.
   Exit 1 means some operations were skipped (the rest still work).
2. Choose tools. By default only GET and HEAD operations become tools. Name the ones you want:
   `plumbbridge tools openapi.json --tool lookup_stock --tool reserve_stock`
   Fewer tools is better: above 40, agents choose less accurately.
3. Connect a client. `config` takes the same options as `serve`:
   `plumbbridge config openapi.json --base-url https://api.example.com --client claude-desktop`
   Clients: claude-desktop, cursor, gemini (writes their config, keeps other servers, makes a .bak),
   claude-code, codex, opencode (prints the command to run), vscode (prints a .vscode/mcp.json
   snippet). Add `--print` to see the JSON without writing. Restart the client afterwards.
4. Credentials: `--header-env Authorization=API_AUTH` sends that header from an environment
   variable. It needs `--base-url`. The config gets a placeholder in `env`; the user fills in the
   real value in the client config. Never ask the user to paste a secret into the chat.

## The MCP tools

The tools are the API's own operations, named by `operationId` (for the sample: `lookup_stock`).
Each has the operation's summary as description and a JSON input schema built from its path and
query parameters and JSON body (`body`). Arguments are checked before any request is sent; API
errors, redirects and network failures come back as tool errors you can read and explain.

The server also offers the resource `plumbbridge://guide` (every tool, its arguments, how results and
errors look), `plumbbridge://spec` (the description itself) and the prompts `explore_api`,
`plan_call` and `explain_error`. A client without resources can call the read-only tool
`plumbbridge_get_reference` with topic `guide`, `spec` or `example` instead.

## Why write tools are held back

POST, PUT, PATCH, DELETE and TRACE can change data on the user's real system. PlumbBridge only
exposes them when the user names each one with `--tool`. PlumbBridge has no per-call approval; for
that, put PlumbGate's `mcp-proxy` in front (see the PlumbBridge README).

## Never

- Never add a write operation with `--tool` unless the user asked for that exact operation.
- Never put a real secret in a command line, a config file you write, or a chat message: use
  `--header-env` and let the user fill in the placeholder.
- Never point `--base-url` at a host the user did not name; credentials only go to that host.
- Never call a tool that changes data without the user's go-ahead for that call.

## Commands

| Command | Example |
|---|---|
| `demo` | `plumbbridge demo` |
| `tools` | `plumbbridge tools openapi.json --tool lookup_stock` |
| `config` | `plumbbridge config openapi.json --base-url https://api.example.com --client cursor` |
| `serve` | `plumbbridge serve openapi.json --base-url https://api.example.com` (started by the client) |
| `check` | `plumbbridge check openapi.json --format junit --out plumbbridge.xml` (also text, markdown, json, html; text is the default in a terminal) |
| `guide` | `plumbbridge guide start` (step-by-step walkthroughs) |
| `skill` | `plumbbridge skill install` |
| `update-check` | `plumbbridge update-check` (`--off` to stop the daily background check) |

Exit codes: 0 success, 1 tools or check skipped some operations, 2 bad option or input, 3 I/O or internal
error, 130 Ctrl-C.
