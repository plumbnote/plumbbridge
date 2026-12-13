# PlumbBridge

![PlumbBridge — Give an agent a typed API tool](https://raw.githubusercontent.com/plumbnote/plumbbridge/main/assets/logo.png)

PlumbBridge turns the operations in an OpenAPI description into tools an agent can call, served as a local MCP server.

**[Website and docs](https://plumbnote.github.io/plumbbridge/)** · [Quickstart](docs/QUICKSTART.md) · [Terminal app](docs/TUI.md) · [Connect your agent](docs/CONNECT_YOUR_AGENT.md) · [Claude Code plugin](#claude-code-plugin) · [GitHub Action](docs/GITHUB_ACTION.md) · [Examples](examples/) · [Troubleshooting](docs/TROUBLESHOOTING.md) · [Privacy](docs/PRIVACY.md)

<!-- The MCP Registry reads the next line to confirm this PyPI package belongs to io.github.plumbnote/plumbbridge. -->
mcp-name: io.github.plumbnote/plumbbridge

## The terminal app

![PlumbBridge terminal app: the Tools tab with the warehouse sample](https://raw.githubusercontent.com/plumbnote/plumbbridge/main/assets/tui.svg)

```sh
pipx install "plumbbridge[tui]"
plumbbridge tui                                          # the bundled warehouse sample
plumbbridge tui openapi.json --base-url https://api.example.com
plumbbridge tui https://api.example.com/openapi.json
```

A full-screen app over the same code as the commands. Load a description (a file, or an `https://` URL), then:

| Tab | What it does |
|---|---|
| Tools | Every operation: exposed (✓), held back (○) or skipped (✗, with the reason), with its signature, notes and input schema. `e` exposes or holds back the highlighted one, like `--tool`. |
| Try a call | Edit the arguments, then **Dry run** (`ctrl+r`, checks them and sends nothing) or **Send** (`ctrl+s`, through the server's own call code). Held-back tools cannot be sent. |
| Server | Starts the real `plumbbridge serve`, sends it `initialize` and `tools/list` as an agent would, and shows its log. **Stop** closes its input, as a client does. |
| Connect | The `mcpServers` entry, the `plumbbridge config ... --client claude-desktop` command, and the Claude Code, Codex and VS Code snippets. |

`?` opens the guide (it opens by itself on the first run), `d` switches light and dark, `q` quits. `plumbbridge-tui` is the same command; `--base-url`, `--tool` and `--header-env` work as in `serve`. The Windows installer below installs it and adds a **PlumbBridge** Start Menu shortcut. Textual is an optional extra, so PlumbBridge itself stays dependency-free; without it `plumbbridge tui` prints the install command and exits `3`. Details: [docs/TUI.md](docs/TUI.md).

## Install

```powershell
irm https://raw.githubusercontent.com/plumbnote/plumbbridge/main/install.ps1 | iex          # Windows
```

```sh
curl -fsSL https://raw.githubusercontent.com/plumbnote/plumbbridge/main/install.sh | sh     # macOS / Linux
```

```sh
pipx install "plumbbridge[tui]"                                                             # any OS, from PyPI
```

The installers need Python 3.11+ and Git. They use `pipx` or `uv` when available, otherwise a private virtualenv (`~/.local/share/plumbbridge` or `%LOCALAPPDATA%\plumbbridge`), and never touch your system Python. They install the `v0.2.1` release tag; set `PLUMBBRIDGE_REF=main` to install the latest code instead. The Windows installer includes the terminal app (`plumbbridge[tui]`) and adds a per-user Start Menu shortcut to it (`PLUMBBRIDGE_NO_SHORTCUT=1` skips it); `install.sh` installs the commands only. With pipx, leave out `[tui]` for the commands without Textual. Both scripts are short: [install.sh](install.sh) · [install.ps1](install.ps1).

## First run

```sh
plumbbridge demo
```

No account, key or config. It reads the bundled warehouse sample, prints the tools an agent would get, then starts the real MCP server and calls a tool over stdio the way an agent does. Only the warehouse API is simulated, on 127.0.0.1: nothing leaves your machine. It takes about a second.

![Animated terminal output from the second half of the PlumbBridge demo](https://raw.githubusercontent.com/plumbnote/plumbbridge/main/assets/preview.gif)

<details>
<summary>Read the demo output</summary>

```text
1. Inspect the tools before connecting an agent
$ plumbbridge tools warehouse.json
exposed      GET /stock/{sku} -> lookup_stock(sku, warehouse?)
not exposed  POST /stock/{sku}/reservations -> reserve_stock(sku, body)  (add --tool reserve_stock)
[
  {
    "name": "lookup_stock",
    "description": "Look up stock by SKU (GET /stock/{sku})",
    "inputSchema": {
      "type": "object",
      "properties": {
        "sku": {
          "type": "string"
        },
        "warehouse": {
          "type": "string",
          "enum": [
            "north",
            "south"
          ]
        }
      },
      "required": [
        "sku"
      ],
      "additionalProperties": false
    },
    "annotations": {
      "readOnlyHint": true,
      "destructiveHint": false,
      "idempotentHint": true,
      "openWorldHint": true,
      "title": "Look up stock by SKU"
    },
    "title": "Look up stock by SKU"
  }
]

2. Serve them over MCP and call one (simulated warehouse API on 127.0.0.1)
$ plumbbridge serve warehouse.json --base-url http://127.0.0.1:<port>

-> tools/list
<- lookup_stock

-> tools/call lookup_stock {"sku": "A-100", "warehouse": "north"}
<- HTTP 200 OK
Content-Type: application/json
{"sku": "A-100", "warehouse": "north", "on_hand": 30}

-> tools/call lookup_stock {"sku": "A-100", "warehouse": "east"}
<- [isError] Rejected before any request was sent: arguments.warehouse must be one of ["north", "south"]

-> tools/call reserve_stock {"sku": "A-100", "body": {"units": 5}}
<- protocol error: Unknown tool: 'reserve_stock'

The write operation reserve_stock was never exposed: pass --tool reserve_stock to opt in.
Next: plumbbridge tools your-openapi.json
```

</details>

## Use it from Claude, Cursor, VS Code or your terminal agent

One command per client, shown with the warehouse sample from the demo (use your own description and API root):

| Client | Command | What it does |
|---|---|---|
| Claude Desktop | `plumbbridge config warehouse.json --base-url https://warehouse.example.com --client claude-desktop` | adds the server to its config |
| Cursor | `... --client cursor` | adds it to `~/.cursor/mcp.json` |
| VS Code | `... --client vscode` | prints the `.vscode/mcp.json` snippet |
| Claude Code | `... --client claude-code` | prints the `claude mcp add --scope user ...` command to run |
| Codex | `... --client codex` | prints the `codex mcp add ...` command to run |
| Gemini CLI | `... --client gemini` | adds it to `~/.gemini/settings.json` |
| OpenCode | `... --client opencode` | prints the `opencode mcp add ...` command to run (headers: see below) |

Writing keeps every other server and setting, saves a `.bak` copy first, and refuses (exit `2`, nothing changed) a file that is not valid JSON; running it twice gives the same file. Add `--print` to see the JSON without writing. Restart the client afterwards. With `--header-env`, the entry holds a placeholder such as `"WAREHOUSE_AUTH": "<value of the Authorization header>"`: fill in the real value in the client's config (or in the printed command) yourself. PlumbBridge never reads or writes a secret.

OpenCode's `mcp add` takes no environment values ([docs/OPENCODE.md](docs/OPENCODE.md)), so with `--header-env` set the variable by hand in `opencode.json` (`~/.config/opencode/opencode.json`, or the project's) under `environment`:

```json
{
  "mcp": {
    "warehouse": {
      "type": "local",
      "command": ["/path/to/python", "-m", "plumbbridge", "serve", "/path/to/warehouse.json",
                  "--base-url", "https://warehouse.example.com",
                  "--header-env", "Authorization=WAREHOUSE_AUTH"],
      "environment": { "WAREHOUSE_AUTH": "Bearer <your token>" }
    }
  }
}
```

The tools are your API's operations, one per `operationId` (`lookup_stock` for the sample), GET and HEAD only unless you name others with `--tool`. Check them first with `plumbbridge tools warehouse.json`.

### Claude Code plugin

This repository is a Claude Code plugin marketplace. In Claude Code:

```text
/plugin marketplace add plumbnote/plumbbridge
/plugin install plumbbridge@plumbbridge
```

It installs the PlumbBridge skill and an MCP server that runs `uvx plumbbridge serve "$PLUMBBRIDGE_SPEC" --base-url "$PLUMBBRIDGE_BASE_URL"` (set both before starting Claude Code; needs [uv](https://docs.astral.sh/uv/)). It exposes read-only operations and sends no credentials: for `--tool` or `--header-env`, use `plumbbridge config ... --client claude-code` above instead. Files: [plugins/plumbbridge](plugins/plumbbridge), details in [docs/CONNECT_YOUR_AGENT.md](docs/CONNECT_YOUR_AGENT.md).

### What the agent gets

Besides one tool per exposed operation, the server offers the resources `plumbbridge://guide` (each tool, its arguments, how results and errors look) and `plumbbridge://spec` (the description), the prompts `explore_api`, `plan_call` and `explain_error`, `instructions` in its `initialize` reply, and a read-only `plumbbridge_get_reference` tool with the same text for clients that only support tools. See [docs/MCP.md](docs/MCP.md). It is described for the [MCP Registry](https://registry.modelcontextprotocol.io) as `io.github.plumbnote/plumbbridge` ([server.json](server.json)).

Skill: `plumbbridge skill install` teaches Claude Code when and how to use PlumbBridge (`~/.claude/skills/plumbbridge/SKILL.md`). For Claude.ai or Claude Desktop, zip the folder that `plumbbridge skill path` prints and upload it as a skill.

ChatGPT and Grok only connect to MCP servers on the internet, which PlumbBridge does not offer, and there is no official Grok CLI to set up.

## Next steps

From a checkout, no install is needed: run `python -m plumbbridge ...` in the checkout's root folder (the one that holds `pyproject.toml`). Anywhere else, install it first (above, or `pip install -e ".[tui]"` in the checkout) and use the `plumbbridge` command.

**1. Inspect.** Print the tool definitions without calling anything. A report on stderr lists what is exposed (with each tool's arguments, optional ones marked `?`), what is held back, and what was skipped and why.

```sh
plumbbridge tools openapi.json
```

**2. Select.** By default only GET and HEAD operations become tools. To expose anything else, name exactly the operations you want:

```sh
plumbbridge tools openapi.json --tool lookup_stock --tool reserve_stock
```

**3. Serve.** Point your MCP client at the `serve` command. `plumbbridge config` takes the same options as `serve` and prints the entry for a client that reads an `mcpServers` block, with absolute paths, so you can paste it instead of writing it by hand (or let `--client` do it, see above):

```sh
plumbbridge config openapi.json --name warehouse --base-url https://warehouse.example.com \
    --header-env Authorization=WAREHOUSE_AUTH
```

It checks the options as `serve` would (exposed tools, base URL, header names) and exits `2` with the same one-line errors. It never reads the secret: the `env` block holds a placeholder for you to replace. The entry runs `serve` with the Python that ran `config` (`<python> -m plumbbridge serve ...`), because MCP clients often start servers without your shell's `PATH`; install PlumbBridge into that Python first. Written by hand, the entry looks like this:

```json
{
  "mcpServers": {
    "warehouse": {
      "command": "plumbbridge",
      "args": ["serve", "/path/to/openapi.json", "--base-url", "https://warehouse.example.com",
               "--header-env", "Authorization=WAREHOUSE_AUTH"],
      "env": { "WAREHOUSE_AUTH": "Bearer ..." }
    }
  }
}
```

| Option | Meaning |
| --- | --- |
| `--tool NAME` | Expose exactly this operation. Repeatable. Without it: every GET and HEAD operation. |
| `--base-url URL` | API root to call. Default: the first `servers` entry of the description (variables take their `default`). Required with `--header-env`. If the description's server is relative (`/api/v1`) and you give a host only, the path is added. Must not contain `user:password@`, a query or a fragment. |
| `--header-env HEADER=ENV_VARIABLE` | Send `HEADER` with the value of `ENV_VARIABLE` on every request. The value is never shown to the agent. Repeatable. |
| `--timeout SECONDS` | How long to wait for the API, a finite number above 0. Default 30. |
| `--name NAME` | `config` only: the server name in the printed entry. Default: the description's `info.title`, lower-cased with dashes. |
| `--client NAME` | `config` only: `claude-desktop`, `cursor` or `gemini` writes the entry into that client's config; `claude-code`, `codex`, `opencode` print the command to run; `vscode` prints a `.vscode/mcp.json` snippet. |
| `--print` | `config --client` only: print what would be written, change nothing. |
| `--format FORMAT` | `check` only: `text`, `markdown`, `json`, `junit` or `html`. Default: `text` in a terminal, `markdown` when piped or with `--out`. |
| `--out FILE` | `check` only: write the report to `FILE` instead of stdout. |

Credentials are only sent to a host you name yourself: `--header-env` without `--base-url` is refused, because the description's `servers` entry may point anywhere. Without credentials, the first `servers` entry is used when `--base-url` is not given; check it in the startup line on stderr. One trailing newline in a `--header-env` value is dropped; any other line break, an empty value or a character outside Latin-1 is refused at startup. `serve` refuses to start with no exposed tools. Above 40 exposed tools it prints a warning, since agents choose less accurately among many tools.

When the agent calls a tool, PlumbBridge checks the arguments against the input schema, builds the request from the operation's method and path template, and returns `HTTP <status>`, the `Content-Type`, `Location` and `Retry-After` headers when present, and the response body as text (decoded with the response's charset; a non-text body is summarised as `[<n> bytes of <type>]`). Tool definitions carry a `title` and `annotations` (`readOnlyHint` for GET and HEAD, `destructiveHint` for DELETE), and the description ends with the method and path. Bad arguments are rejected before any request is sent. API errors, redirects and network failures come back as tool errors the agent can read.

**4. Check it in CI.** `plumbbridge check` writes the same findings as a report, in Markdown, JSON, JUnit XML or HTML (in a terminal, a coloured summary), and exits `1` when an operation was skipped and `2` when the description cannot be read:

```sh
plumbbridge check openapi.json --format junit --out plumbbridge.xml
```

The [GitHub Action](docs/GITHUB_ACTION.md) runs it on every pull request, writes the job summary, uploads all four reports and comments on the pull request:

```yaml
- uses: plumbnote/plumbbridge@main
  with:
    spec: openapi.json
```

**Walkthroughs.** `plumbbridge guide` lists step-by-step walkthroughs (`start`, `bridge`, `connect`). In a terminal they go one step at a time: Enter for the next step, `b` back, `?` for the keys, `q` to quit. More in [docs/](docs/) and [examples/](examples/).

**Terminal look.** Output uses the Plumbnote colours and symbols (✓ ○ ✗, with ASCII fallbacks) in a terminal, and is plain when `NO_COLOR` is set, `TERM=dumb`, or output is not a terminal. `FORCE_COLOR=1` forces colour; `PLUMBNOTE_THEME=light` or `dark` picks the palette. `serve`'s stdout is always JSON-RPC only. See [docs/LOOK_AND_FEEL.md](docs/LOOK_AND_FEEL.md).

## Put PlumbGate in front

PlumbBridge has no per-call approval of its own. [PlumbGate](https://github.com/plumbnote/plumbgate)'s `mcp-proxy` adds one: it sits between the MCP client and `plumbbridge serve`, evaluates each `tools/call` against a policy, forwards allowed calls, refuses denied ones and holds the rest for a human, writing every decision to an audit log.

```json
{
  "mcpServers": {
    "warehouse": {
      "command": "plumbgate",
      "args": ["mcp-proxy", "--policy", "/path/policy.json", "--queue", "/path/queue.json",
               "--audit", "/path/audit.jsonl", "--",
               "plumbbridge", "serve", "/path/to/openapi.json", "--base-url", "https://warehouse.example.com",
               "--tool", "lookup_stock", "--tool", "reserve_stock"]
    }
  }
}
```

with a policy such as:

```json
{"name": "warehouse", "default": "deny", "rules": [
  {"action": "lookup_stock", "decision": "allow"},
  {"action": "reserve_stock", "decision": "request_approval", "reason": "reservations need review"}]}
```

Checked end to end with a scripted stdio client and a local test API: `tools/list` returned both tools, `lookup_stock` was forwarded and returned the API's answer, `reserve_stock` was held for approval, an unknown tool was denied, and the audit log was written. Not yet checked with a desktop MCP client. `mcp-proxy` needs a PlumbGate newer than v1.1.1 (at the time of writing, its `main` branch). PlumbGate rejects JSON-RPC batches, so through the proxy batching is not available.

## Exit codes

The same table in every Plumb app:

| Code | Meaning |
|---|---|
| 0 | Success; nothing wrong found |
| 1 | Ran fine, and the result is negative: a problem/finding/alert/regression was found, a check failed, or a gated call was denied |
| 2 | Usage, configuration or input error (bad flags, bad config file, unreadable/invalid/empty input) |
| 3 | Runtime/environment error the user did not cause directly (network, I/O, missing dependency or tool, unexpected internal error) |
| 130 | Interrupted (Ctrl-C) |

In PlumbBridge:

- `check` exits like `tools`: `0` when every operation became a tool, `1` when some were skipped (the report says why).
- `guide` and `update-check --on`/`--off` exit `0`; `update-check` exits `3` when GitHub cannot be reached.
- `tools` exits `0` when every operation in the description became a tool, and `1` when some were skipped (the `skipped` lines on stderr say why; the JSON for the others is still printed).
- `demo` exits `0` when it ran end to end.
- `serve` exits `0` when the client closes its input, which is the normal way an MCP client stops it.
- `config` exits `0` when it printed or wrote the entry, and `2` for anything `serve` would refuse at startup or (`--client`) a client config file that is not valid JSON.
- `skill` exits `0` when it printed the path or installed the skill.
- `tui` exits `0` when you quit it, and `3` when Textual is not installed (it prints `pip install "plumbbridge[tui]"`). Errors inside the app are shown in it and do not end it.
- `2`: a bad option, an unreadable or invalid description, an unknown `--tool`, a missing `--base-url`, a bad `--header-env`, or (`serve` and `config`) no exposed tools. `tools` with nothing exposed prints `[]` and the report.
- `3`: the output was closed while writing, or an unexpected internal error. Errors print one line on stderr; `--debug` (`plumbbridge --debug serve ...` or `plumbbridge serve ... --debug`) or `PLUMB_DEBUG=1` (any value except empty or `0`) adds the traceback. API and network failures during `serve` do not end it: they come back to the agent as tool errors.
- `130`: Ctrl-C. Calls already sent to the API may take up to `--timeout` to finish before the process ends.

## Status

PlumbBridge is for developers who want an agent to use an existing HTTP API without writing a tool wrapper per endpoint. Standard-library Python with no dependencies (the terminal app adds Textual, as an optional extra), nothing leaves your machine except the API calls you configure and a daily update check you can turn off ([docs/PRIVACY.md](docs/PRIVACY.md)).

> **Status: early (0.2.1).** The workflow above works and is tested. It has been exercised against the bundled sample and local test servers, not yet against large public API descriptions or a range of MCP clients. See [Limits](#limits).

## Limits

- OpenAPI 3.x in **JSON** only. Convert YAML first. Swagger 2.0 is not supported.
- Only local references (`#/...`). An operation whose parameters or request body use an external or recursive reference is skipped with a reason. Response schemas are never read.
- Path and query parameters, and JSON request bodies (`application/json` or `application/*+json`, with or without parameters such as `charset`). Operations with required header or cookie parameters, or a required body of another media type, are skipped. Optional ones are left out of the tool and listed as `note:` lines in the report.
- Serialization: the OpenAPI defaults only. Query parameters use `form` style (arrays as repeated keys, or comma-separated with `explode: false`; objects as `key=value` pairs, or `name=k,v` with `explode: false`). Path parameters use `simple` style for single values. Operations using `deepObject`, `matrix`, `label`, `spaceDelimited` or `pipeDelimited`, or an array or object path parameter, are skipped. A `null` query argument leaves the parameter out. A call is refused if a key of an object query argument (with `explode`) has the name of another declared parameter. Values are always percent-encoded, so `&`, `=` or `#` in a value cannot add parameters; `allowReserved` is ignored (reserved characters are sent encoded).
- `readOnly` properties are removed from request body schemas. OpenAPI 3.0 `nullable: true` becomes a `["<type>", "null"]` type list.
- Operations or path items with their own `servers` are skipped: their requests and credentials would go to another host. Description paths with `.` or `..` segments, or encoded dots, slashes or backslashes, are skipped.
- `trace` and the other write methods are only exposed when named with `--tool`.
- Argument checking covers type (including type lists), enum, required fields, properties and array items. It is not a full JSON Schema validator.
- Authentication is static headers from environment variables, sent on every request. `securitySchemes` and `security` in the description are ignored: an API key that must go in the query or a cookie cannot be supplied, and the header is also sent to operations marked `security: []`. No OAuth flows.
- MCP over stdio only: tools, plus the reference resources and prompts described above. Protocol versions 2024-11-05, 2025-03-26 (including JSON-RPC batches), 2025-06-18 and 2025-11-25. Up to four tool calls run at once, so `ping` is answered during a slow call, and `notifications/cancelled` drops the answer to a cancelled call (the HTTP request itself still completes). At most 16 tool calls can be running or waiting; a further call gets a JSON-RPC error (`-32000`) until one is answered, and a call that reuses the id of one still in progress gets `-32600`. When the input closes, calls already received are finished and answered before the server exits. Tool calls inside a batch run one after another and cannot be cancelled. Tested with the project's own protocol tests, and driven once by hand with the official `mcp` Python SDK client 1.16.0 (initialize, `tools/list`, `tools/call`, `ping`, ten concurrent calls; it agreed on 2025-06-18). Not yet tested with desktop MCP clients.
- Responses are returned as text and cut at 1 MB. `--timeout` limits each network operation and the time to read the whole body; it does not cap DNS resolution or a server that sends its headers very slowly.

## Roadmap

- [x] **Specification support** — Resolve references and validate path and query parameters.
- [x] **Local MCP server** — Expose selected operations with tools/list and tools/call.
- [ ] **Deployment controls** — Credential injection from the environment, operation selection and stdio transport tests are in. Per-call approval and policy: use [PlumbGate in front](#put-plumbgate-in-front). Still open: OAuth, an HTTP transport.

## Development

```sh
python -m unittest discover -s tests -v
```

See [CONTRIBUTING.md](CONTRIBUTING.md), [SECURITY.md](SECURITY.md), [SUPPORT.md](SUPPORT.md), [ROADMAP.md](ROADMAP.md), [CODE_OF_CONDUCT.md](CODE_OF_CONDUCT.md) and [CHANGELOG.md](CHANGELOG.md). Benchmark: [docs/BENCHMARK.md](docs/BENCHMARK.md) (`python benchmarks/bench.py`).

### Update check

Once a day at most, in the background, PlumbBridge asks the GitHub API whether a newer release exists and mentions one on stderr (never on stdout, so `serve`'s MCP stream is untouched). It never delays a command and downloads nothing. It is off when `PLUMBBRIDGE_NO_UPDATE_CHECK=1` or `CI` is set, or after `plumbbridge update-check --off`; `plumbbridge update-check` asks right away. Released under the [MIT licence](LICENSE).

## More from Plumbnote

- **[PlumbDoctor](https://github.com/plumbnote/plumbdoctor)**: finds the first broken handoff in a failed automation run and proves the fix.
- **[PlumbScout](https://github.com/plumbnote/plumbscout)**: watches a supplier's price list and tells you what changed.
- **[PlumbStudio](https://github.com/plumbnote/plumbstudio)**: turns one product brief into reviewed, scheduled marketing copy, kept on your machine.
- **[PlumbGate](https://github.com/plumbnote/plumbgate)**: allows, denies or holds an AI agent's tool call for human approval, with a tamper-evident log.
- **[PlumbCode](https://github.com/plumbnote/plumbcode)**: when one AI coding CLI hits its limit, hands the task to the next in the same working tree.
- **[PlumbCenter](https://github.com/plumbnote/plumbcenter)**: one window and one CLI to install, run and update every Plumbnote app.
- **[PlumbCheck](https://github.com/plumbnote/plumbcheck)**: unit tests for what your AI agent *does*: tool calls, approvals and prompt injection, replayed from fixtures in CI.
- All projects: [github.com/plumbnote](https://github.com/plumbnote) · [plumbnote.com](https://plumbnote.com)

Built by [Plumbnote](https://plumbnote.com).
