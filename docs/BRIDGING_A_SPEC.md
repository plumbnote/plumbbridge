---
title: Bridging a spec
---

# Bridging a spec

How an OpenAPI description becomes tools, and how to control it.

## Inspect first

```sh
plumbbridge tools openapi.json
```

Nothing is called. stdout is the JSON tool definitions; stderr has one line per operation:

```text
exposed      GET /stock/{sku} -> lookup_stock(sku, warehouse?)
not exposed  POST /stock/{sku}/reservations -> reserve_stock(sku, body)  (add --tool reserve_stock)
```

`?` marks an optional argument; `body` is the JSON request body. `note:` lines name optional parts
left out of a tool (an optional header parameter, for example), and `skipped` lines name operations
that cannot become tools, with the reason.

## Choose the tools

Without `--tool`, every GET and HEAD operation is exposed. With `--tool`, exactly the named ones are,
which is the only way to expose POST, PUT, PATCH, DELETE or TRACE:

```sh
plumbbridge tools openapi.json --tool lookup_stock --tool reserve_stock
```

An unknown name is an error (exit 2) that lists the available ones. Tool names come from
`operationId` (or the method and path when there is none), cut to 64 characters.

## The API root

`serve` and `config` call the first `servers` entry of the description, with variables set to their
`default`. Name it yourself with `--base-url`:

```sh
plumbbridge config openapi.json --base-url https://api.example.com
```

If the description's server is relative (`/api/v1`) and you pass a host only, the path is added. A
base URL with `user:password@`, a query or a fragment is refused.

## Credentials

```sh
plumbbridge config openapi.json --base-url https://api.example.com --header-env Authorization=API_AUTH
```

`serve` reads `API_AUTH` from its environment at startup and sends it as the `Authorization` header
on every request. The value never appears in tool results, errors or logs. `--header-env` without
`--base-url` is refused: the description's `servers` entry may point anywhere.

## What gets skipped, and why

PlumbBridge never sends a request it cannot build faithfully. These operations are skipped with a
reason:

| Reason in the report | Why |
|---|---|
| `parameter name 'id' is used twice` | Two parameters (for example a path and a query `id`) would share one tool argument. PlumbBridge refuses rather than guess where the value goes. |
| `required header parameter ... is not supported` | Headers are static (`--header-env`), not per call. |
| `only JSON request bodies ... are supported` | A required body that is not JSON. |
| `... uses style 'deepObject', which is not supported` | Only the OpenAPI default styles are sent. |
| `operation-level servers are not supported` | The request and its credentials would go to another host. |
| `only local references are supported` | `$ref` to another file or URL. |
| `tool name ... is already used by another operation` | Two operations map to one tool name. |

The full list is in the README's [Limits](https://github.com/plumbnote/plumbbridge#limits).

## Keep a report

```sh
plumbbridge check openapi.json
plumbbridge check openapi.json --format markdown
plumbbridge check openapi.json --tool lookup_stock --format html --out report.html
plumbbridge check openapi.json --format json --out report.json
plumbbridge check openapi.json --format junit --out plumbbridge.xml
```

In a terminal, `check` prints a coloured summary (`--format text`); piped or written with `--out`,
it defaults to Markdown. All five formats hold the same findings: every operation with its signature and whether it is
exposed, every skipped operation with its reason, and a warning above 40 exposed tools. `check`
exits `1` when an operation was skipped and `2` when the description cannot be read. In CI, use the
[GitHub Action](GITHUB_ACTION.md).

## Serve

The client runs `serve`; see [Connect your agent](CONNECT_YOUR_AGENT.md). The startup line on
stderr names the number of tools and the API root:

```text
plumbbridge 0.1.0: serving 1 tool for https://api.example.com on stdio
```
