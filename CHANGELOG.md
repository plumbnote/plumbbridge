# Changelog

## [0.2.1] - 2026-12-13

- TUI, Try a call: arguments are pre-filled with a working example (the description's example, default or first enum value, else a value of the right type, never an empty string), so the first Send on the bundled sample answers HTTP 200 instead of being rejected. A line above the arguments says where Send goes: the simulated warehouse API, which the app starts by itself for the bundled sample, or the base URL.
- A parameter's own `example` (or the first of its `examples`) is now kept in its argument schema, so agents and the TUI see what a valid value looks like.
- Fixed a rare error when the TUI closed while a tool list update was still queued.

## [0.2.0] - 2026-12-13

- `plumbbridge tui` (also `plumbbridge-tui`): a full-screen terminal app on Textual, installed with the optional extra `plumbbridge[tui]`. Load a description from a file or an https:// URL, browse the tools and their input schemas, expose or hold back each one, dry-run or send a call, start and stop the MCP server with its log, copy the client config snippets, and open the guide with `?` (shown once on the first run). Plumbnote colours, light and dark. Without Textual it prints the install command and exits 3. See `docs/TUI.md`.
- `plumbbridge check SPEC --format markdown|json|junit|html --out FILE`: what a description yields as tools, as a report. Exit 1 when an operation was skipped.
- GitHub Action (`action.yml`): installs PlumbBridge 0.2.0 or later from PyPI (`package` defaults to `plumbbridge>=0.2.0`), runs `check`, writes the job summary, uploads the four reports and posts or updates one pull request comment.
- MCP: the server now answers `resources/list`, `resources/read` (`plumbbridge://guide`, `plumbbridge://spec`, `plumbbridge://examples/warehouse`), `prompts/list` and `prompts/get` (`explore_api`, `plan_call`, `explain_error`), sends `instructions` in its `initialize` reply, and adds a read-only `plumbbridge_get_reference` tool for clients that only support tools.
- `plumbbridge guide [start|bridge|connect]`: step-by-step walkthroughs (one step at a time in a terminal, with `?` for the keys).
- Update check: at most daily, in the background, against GitHub releases; stderr only. Off with `PLUMBBRIDGE_NO_UPDATE_CHECK=1`, `CI`, or `plumbbridge update-check --off`.
- Terminal look in the Plumbnote family style: consistent colours, symbols (✓ ✗ ○, with ASCII fallbacks), aligned tables, headings and one-line errors with a hint, styled `--help` and `guide`, and `check --format text` (the default on a terminal). Plain when `NO_COLOR` is set, when output is not a terminal, or when `TERM=dumb`; `FORCE_COLOR=1` forces colour and `PLUMBNOTE_THEME=light|dark` picks the palette. `serve` stdout stays JSON-RPC only. The docs site uses the Plumbnote theme (Inter, JetBrains Mono, PlumbBridge teal, dark mode). See `docs/LOOK_AND_FEEL.md`.
- Windows installer: installs `plumbbridge[tui]` and adds a per-user Start Menu shortcut, `PlumbBridge`, to the terminal app (`PLUMBBRIDGE_NO_SHORTCUT=1` skips it). Both installers now default to the `v0.2.0` tag.
- Claude Code plugin (`plugins/plumbbridge`, marketplace in `.claude-plugin/marketplace.json`), MCP Registry entry (`server.json`, published after the PyPI upload), docs site (`docs/`, GitHub Pages), `examples/`, `benchmarks/bench.py`, and SUPPORT, ROADMAP, CODE_OF_CONDUCT, CODEOWNERS and a pull request template.

## [0.1.0] - Unreleased

First release. PlumbBridge turns the operations in an OpenAPI 3 description (JSON) into tools an agent can call, served as a local MCP server over stdio. Standard-library Python 3.11+, no dependencies.

Commands:

- `plumbbridge demo`: the bundled warehouse sample end to end against a simulated local API. No account, key or config.
- `plumbbridge tools SPEC`: prints the tool definitions without calling anything, with a report of what is exposed, held back or skipped and why.
- `plumbbridge serve SPEC`: the MCP server (`initialize`, `ping`, `tools/list`, `tools/call`, batches, cancellation; protocol versions 2024-11-05 to 2025-11-25). It performs the HTTP request for each tool call.
- `plumbbridge config SPEC --client {claude-desktop,cursor,gemini,claude-code,codex,opencode,vscode}`: writes the server into Claude Desktop, Cursor or Gemini CLI's config (other servers kept, `.bak` first, invalid JSON refused, idempotent), or prints the Claude Code, Codex or OpenCode command or the VS Code snippet. Secrets stay placeholders. OpenCode's `mcp add` takes no env values: the README shows the `opencode.json` snippet to set them by hand.
- `plumbbridge skill install` / `skill path`: a Claude Skill that teaches an agent to use PlumbBridge.
- One-line installers for Windows (`install.ps1`) and macOS/Linux (`install.sh`). They install the `v0.1.0` tag by default (`PLUMBBRIDGE_REF` overrides).

Safe by default:

- Only GET and HEAD operations are exposed unless you name others with `--tool`. Arguments are validated before any request is sent.
- `--header-env` injects a credential from an environment variable and requires `--base-url`, so credentials never go to a host named only by the description. Redirects are not followed. Path arguments are encoded as one segment.
- A call is refused when a key of an object query argument has the name of another declared parameter, so one argument cannot stand in for another.
- OpenAPI constructs PlumbBridge cannot represent (other serialization styles, required header parameters, non-JSON bodies, external references, per-operation `servers`) skip that operation with a reason instead of producing a tool that sends a wrong request.

Exit codes follow the Plumbnote suite table: `0` success, `1` some operations skipped (`tools`), `2` bad input or options, `3` runtime error (including `serve` when its output closes before its input), `130` Ctrl-C. Errors print one line on stderr; `--debug` or `PLUMB_DEBUG` adds the traceback.

Releases: a release workflow builds the wheel and sdist for `v*` tags and attaches them with `SHA256SUMS.txt` to a GitHub release; a publish workflow then uploads them to PyPI with trusted publishing.

[0.2.0]: https://github.com/plumbnote/plumbbridge/releases/tag/v0.2.0
[0.1.0]: https://github.com/plumbnote/plumbbridge/releases/tag/v0.1.0
