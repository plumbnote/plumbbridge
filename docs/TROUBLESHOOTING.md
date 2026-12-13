---
title: Troubleshooting
---

# Troubleshooting

Every error is one line on stderr starting with `plumbbridge: error:`. Add `--debug` (or set
`PLUMB_DEBUG=1`) for a traceback when the error says "unexpected".

## `... is not valid JSON ... YAML descriptions must be converted to JSON first.`

PlumbBridge reads JSON only. Convert YAML, for example with
`python -c "import json, sys, yaml; json.dump(yaml.safe_load(open(sys.argv[1])), sys.stdout)" openapi.yaml > openapi.json`
(needs PyYAML).

## `... is not an OpenAPI 3 description`

The file has no `"openapi": "3.x"` field. Swagger 2.0 (`"swagger": "2.0"`) is not supported; convert
it to OpenAPI 3 first.

## An operation I need is `skipped`

The reason is on its `skipped` line, and in the report of
`plumbbridge check openapi.json --format markdown`. [Bridging a spec](BRIDGING_A_SPEC.md#what-gets-skipped-and-why)
explains each reason. The common fixes are in the description: rename one of two parameters that
share a name, or make a header parameter optional and send it with `--header-env`.

## `no operations are exposed, so the agent would get no tools`

The description has no GET or HEAD operation. Name the ones you want with `--tool`; the error lists
the available names.

## `no absolute http(s) server URL to call`

The description has no `servers` entry, or a relative one. Pass `--base-url https://api.example.com`.

## `--header-env needs --base-url`

Credentials are only sent to a host you name. Add `--base-url`.

## `environment variable API_AUTH (for header Authorization) is not set`

`serve` reads the variable when it starts, in the environment the client gives it. Put the value in
the client's config (`env`), not only in your shell.

## The client shows no tools, or the server "failed"

1. Run the exact command from the client's config in a terminal, adding nothing. It should print
   `plumbbridge <version>: serving N tools for <url> on stdio` on stderr and then wait for input.
   Press Ctrl-C (exit code `130`).
2. If the command is not found, use `plumbbridge config` again: it writes the full path of the Python
   that has PlumbBridge installed.
3. Restart the client after changing its config.

## A tool call returns `Rejected before any request was sent`

The arguments do not match the tool's schema (a wrong type, a value outside an enum, an unknown
argument). Nothing reached the API. The agent can call the prompt `explain_error` with the message.

## A tool call returns `HTTP 3xx`

Redirects are reported, not followed, so credentials never move to another host. Point `--base-url`
at the final address.

## A tool call returns `failed: no complete response within 30 s`

Raise `--timeout` (seconds) in the client's config.

## The plugin's MCP server does not start

The Claude Code plugin needs `uvx` ([uv](https://docs.astral.sh/uv/)) and the environment variable
`PLUMBBRIDGE_SPEC` set to the description's path before Claude Code starts.

## "x.y.z is available" on stderr

The daily update check found a newer release. Turn it off with `plumbbridge update-check --off` or
`PLUMBBRIDGE_NO_UPDATE_CHECK=1`. See [Privacy](PRIVACY.md).

## Colours look wrong, or I want plain text

Output is coloured only on a terminal. `NO_COLOR=1` turns colour off, `FORCE_COLOR=1` turns it on
when piped, and `PLUMBNOTE_THEME=light` or `dark` picks the palette if your terminal background is not
detected. `serve` writes only JSON-RPC to stdout whatever these are set to.

## Still stuck

See [SUPPORT.md](https://github.com/plumbnote/plumbbridge/blob/main/SUPPORT.md).
