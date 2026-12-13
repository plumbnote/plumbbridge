# Changelog

## [Unreleased]

Upgrade notes: exit codes follow the suite table. `tools` now exits `1` when some operations were skipped (before: `0`); Ctrl-C exits `130` (before: `0`); a closed output or an unexpected internal error exits `3` with one line on stderr (traceback only with `--debug` or `PLUMB_DEBUG=1`). Bad input stays `2`, and `serve` still exits `0` when the client closes its input.

Added:

- `plumbbridge config ... --client {claude-desktop,cursor,gemini,claude-code,codex,opencode,vscode}`: writes the server into Claude Desktop, Cursor or Gemini CLI's config (other servers kept, `.bak` first, invalid JSON refused with exit `2`, idempotent; `--print` writes nothing), or prints the Claude Code, Codex or OpenCode command, or the VS Code `.vscode/mcp.json` snippet. Secrets stay placeholders.
- A Claude Skill ships in the package: `plumbbridge skill install` copies it to `~/.claude/skills/plumbbridge/SKILL.md`; `plumbbridge skill path` prints the packaged file.
- One-line installers: `install.ps1` (Windows, `irm ... | iex`) and `install.sh` (macOS/Linux, `curl ... | sh`). They install from `main` with pipx, uv or a private virtualenv. CI runs both.
- `plumbbridge demo` runs the bundled warehouse sample end to end against a simulated local API, so the first run needs no checkout, key or config. It replaces `demo/run.py`; the sample moved from `demo/fixture.json` to `plumbbridge/warehouse.json`.
- `plumbbridge config SPEC` prints a ready-to-paste `mcpServers` entry that runs `serve` with the same options (absolute paths, this Python). It checks the options as `serve` would and never reads secret values; `--name` sets the server name (default: from `info.title`).
- The stderr report shows each tool's arguments, optional ones marked `?`: `lookup_stock(sku, warehouse?)`.
- `--help` on every command ends with examples.
- `serve` with no exposed tools lists the operations that `--tool` can name.

Fixed (pass 4 review):

- `serve`: a `tools/call` cancelled while it waits for a worker is dropped before its HTTP request is sent (before, a cancelled write could still reach the API).
- `--timeout inf` or `nan` is refused (before, every call failed with an internal error); `config` repeats `--timeout` exactly instead of rounding it.
- `--debug` is also accepted after the command, as the error hint suggests.
- A `null` value inside an object query argument is left out with `explode: false` too (before, it was sent as `null`).
- `enum`, `const`, `default` and `example` values are no longer rewritten as if they were schemas.
- `serve` exits `3` with one line on stderr when its output is closed before its input (before, a tool call answered after that was lost silently and `serve` exited `0`).
- `PLUMB_DEBUG` turns on tracebacks for any value except empty or `0`, as in the other Plumbnote apps (before: only `1`).

Fixes from the strict review (review2):

- Requests follow the OpenAPI defaults for serialization: query arrays and objects in `form` style with `explode` true or false, path parameters in `simple` style. Operations using other styles, or array or object path parameters, are skipped instead of sending a wrong request. A `null` query argument leaves the parameter out.
- Only parameters and the request body are resolved, so a recursive or large response schema no longer skips an operation.
- `readOnly` properties are removed from request body schemas; OpenAPI 3.0 `nullable` becomes a type list; argument checking understands type lists and accepts `1.0` as an integer, which is sent as `1` (also inside a JSON body). A body property literally named `nullable` or `readOnly` is kept.
- JSON request bodies with media type parameters or `application/*+json` are supported and sent with their declared `Content-Type`. Optional parts left out of a tool are reported as `note:` lines.
- Operations or path items with their own `servers`, and description paths with `.`/`..` segments or encoded dots, slashes or backslashes, are skipped. `trace` is supported (opt-in) and `x-` keys under `paths` are ignored.
- `--header-env` now requires `--base-url`, so credentials never go to a host named only by the description. A base URL with `user:password@`, a query or a fragment is refused without being echoed.
- Relative `servers` URLs are joined with a host-only `--base-url`; server variables take their `default`.
- Startup validation: `--timeout` must be above 0; header names must be valid HTTP tokens; empty and non-Latin-1 header values are refused with distinct messages; `serve` with no exposed tools exits 2; more than 40 exposed tools prints a warning.
- Malformed operations (for example a non-object schema) are skipped instead of crashing the CLI; a description nested too deeply to parse is a clean error.
- MCP: protocol 2025-11-25 is offered; JSON-RPC batches are answered; `jsonrpc` and id types are checked; client responses are never answered; requests other than `ping` are refused before `initialize`, and a second `initialize` is refused; an internal error keeps the request id. `tools/call` runs on a small pool so `ping` is answered during a slow call, and cancelled calls get no answer. Oversized messages are refused. A closed stdout or Ctrl-C ends the server quietly.
- Tools carry `title` and `annotations` (`readOnlyHint`, `destructiveHint`, `idempotentHint`, `openWorldHint`), and the description includes the operation's description and its method and path.
- Tool results include `Content-Type`, `Location` and `Retry-After` when present, decode text with the response charset and summarise binary bodies. `--timeout` also limits the time to read the whole response body.
- Hardening after a second review: a plain query value with `explode: false` is percent-encoded (before, `a&admin=1` added a parameter); an invalid or cut-short HTTP response is a tool error instead of an internal error or a silently short body; a deeply nested message or batch is a parse or request error instead of ending the server; at most 16 tool calls run or wait at once (a call reusing the id of one in progress is refused, so it cannot get round the limit), and cancellations only track calls in flight.
- A release workflow builds the wheel and sdist on `v*` tags and attaches them, with `SHA256SUMS.txt`, to a GitHub release. No PyPI publishing.

## 0.1.0 (not released)

First working version. The earlier repository state was a 19-line preview script.

- `plumbbridge tools SPEC` prints the tool definitions an OpenAPI 3 description yields, without calling anything.
- `plumbbridge serve SPEC` serves them to an agent as a local MCP server over stdio (`initialize`, `ping`, `tools/list`, `tools/call`) and performs the HTTP request.
- Specification support: local `$ref` resolution, path-level and operation-level parameters, path and query parameters, JSON request bodies. Operations that cannot be represented are skipped with a reason.
- Deployment controls: only GET and HEAD operations are exposed unless operations are named with `--tool`; `--header-env` injects a credential from an environment variable; redirects are not followed; arguments are validated before any request is sent.
- `demo/run.py` now runs the real server end to end against a simulated local API.
- Hardening after review: a description path that does not start with `/` is skipped and a request is refused if its URL leaves the base URL; `--header-env` values with line breaks are refused at startup without echoing them, and request-layer error text is never passed to the agent; deeply nested or exponentially expanding `$ref` structures skip the operation instead of crashing or hanging.
