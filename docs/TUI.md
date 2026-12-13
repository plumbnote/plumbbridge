---
title: Terminal app
---

# The terminal app

`plumbbridge tui` is a full-screen app in your terminal for everything the commands do: load a
description, browse the tools it yields, try a call, run the MCP server and copy the config for
your agent. It drives the same code as the commands; nothing in it is simulated except the
warehouse API of the bundled sample.

![PlumbBridge terminal app: the Tools tab with the warehouse sample](https://raw.githubusercontent.com/plumbnote/plumbbridge/main/assets/tui.svg)

## Install and start

The app needs [Textual](https://textual.textualize.io/), an optional extra, so PlumbBridge itself
stays standard-library only:

```sh
pipx install "plumbbridge[tui]"          # or: pip install "plumbbridge[tui]"
plumbbridge tui                          # the bundled warehouse sample
plumbbridge tui openapi.json --base-url https://api.example.com
plumbbridge tui https://api.example.com/openapi.json
```

`plumbbridge-tui` is the same command. Without Textual, `plumbbridge tui` prints the install command
and exits with code 3. `--tool NAME` and `--header-env HEADER=ENV_VARIABLE` work as in `serve`.

## The tabs

| Tab | What it does | Same as |
|---|---|---|
| Tools | Every operation: exposed (✓), held back (○) or skipped (✗, with the reason). The highlighted one shows its signature, description, notes and input schema. `e` exposes or holds it back. | `plumbbridge tools` / `check`, `--tool` |
| Try a call | Pick a tool and its arguments come pre-filled with a working example: the description's own example, default or first enum value, else a value of the right type (never an empty string). Edit them, then **Dry run** (`ctrl+r`) or **Send** (`ctrl+s`). A line above the arguments says where Send goes. | `tools/call` through the server's own code |
| Server | Starts `plumbbridge serve` with the current options, speaks to it as an agent does (`initialize`, `tools/list`) and shows its log. **Stop** closes its input, as a client does. | `plumbbridge serve` |
| Connect | The `mcpServers` entry, the `plumbbridge config ... --client claude-desktop` command, and the Claude Code, Codex and VS Code snippets. | `plumbbridge config` |

The file field at the top takes a path or a URL; the base URL and `HEADER=ENV_VARIABLE` fields
apply to calls, the server and the config. Press Enter in any of them, or **Load**, to reload.

## Safety, as in the commands

- **Writes are opt-in.** Only GET and HEAD operations are exposed at first. A held-back tool cannot
  be sent from the app either, just as an agent could not call it; expose it in Tools first.
- **Dry run sends nothing.** It checks the arguments with the same validation the server runs before
  every request and shows the method and URL template the call would use.
- **Send** runs the server's own call code: validation, no redirects, the path may not leave the
  base URL, responses cut at 1 MB, 30 s timeout.
- **Credentials** are read from the environment variables you name, only with a base URL you typed
  yourself, and never shown. The config snippets carry placeholders, never values.
- **The bundled sample** has no server of its own: calls and the server go to the demo's simulated
  warehouse API on 127.0.0.1, which the app starts by itself when it loads the sample (nothing to start
  first). Its arguments are pre-filled with a SKU it knows, so the first Send answers HTTP 200. For your own description, set the base URL (or let the description's
  first server be used).
- **URLs**: only `https://` (or `http://` on this machine), no `user:password@`, no redirects, 5 MB at
  most. The file is saved in PlumbBridge's cache folder under `specs/` so `serve` and the config can
  use it. See [Privacy](PRIVACY.md).

## Keys

| Key | Action |
|---|---|
| `?` | The guide (the `plumbbridge guide` walkthroughs). It opens by itself on the first run. |
| `d` | Light or dark theme (starts from `PLUMBNOTE_THEME` or your terminal) |
| `e` | Expose or hold back the highlighted tool (Tools tab) |
| `ctrl+r` / `ctrl+s` | Dry run / send the call (Try a call) |
| `tab` | Move between fields |
| `q` | Quit (a running server is stopped) |

The colours are the Plumbnote tokens (PlumbBridge teal), as in the [terminal look](LOOK_AND_FEEL.md).
