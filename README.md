# PlumbBridge

![PlumbBridge — Give an agent a typed API tool](assets/logo.png)

![openapi](https://img.shields.io/badge/openapi-79CCF3?style=flat-square) ![model-context-protocol](https://img.shields.io/badge/model--context--protocol-79CCF3?style=flat-square) ![tool-calling](https://img.shields.io/badge/tool--calling-79CCF3?style=flat-square)

**OpenAPI operations as agent tools.** A warehouse already has an inventory API. PlumbBridge turns the operations in its OpenAPI description into tool definitions a developer can inspect, then serves the ones they select to an agent as a local MCP server that makes the HTTP calls.

For developers who want an agent to use an existing HTTP API without writing a tool wrapper per endpoint. Standard-library Python, no dependencies, nothing leaves your machine except the API calls you configure.

> **Status: early (0.1.0, unreleased).** The workflow below works and is tested. It has been exercised against the included fixture and local test servers, not yet against large public API descriptions or a range of MCP clients. See [Limits](#limits).

## See it run

![Animated terminal output from the second half of the included PlumbBridge demo](assets/preview.gif)

From the repository root, with Python 3.9 or newer:

```sh
python demo/run.py
```

The demo starts the real PlumbBridge server as a subprocess and talks to it over stdio the way an agent does. Only the warehouse API is simulated: a small local HTTP server inside `demo/run.py`, bound to 127.0.0.1.

<details>
<summary>Read the demo output</summary>

```text
1. Inspect the tools before connecting an agent
$ plumbbridge tools demo/fixture.json
exposed      GET /stock/{sku} -> lookup_stock
not exposed  POST /stock/{sku}/reservations -> reserve_stock  (add --tool reserve_stock)
[
  {
    "name": "lookup_stock",
    "description": "Look up stock by SKU",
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
    }
  }
]

2. Serve them over MCP and call one (simulated warehouse API on 127.0.0.1)
$ plumbbridge serve demo/fixture.json --base-url http://127.0.0.1:<port>

-> tools/list
<- lookup_stock

-> tools/call lookup_stock {"sku": "A-100", "warehouse": "north"}
<- HTTP 200 OK
{"sku": "A-100", "warehouse": "north", "on_hand": 30}

-> tools/call lookup_stock {"sku": "A-100", "warehouse": "east"}
<- [isError] Rejected before any request was sent: arguments.warehouse must be one of ["north", "south"]

-> tools/call reserve_stock {"sku": "A-100", "body": {"units": 5}}
<- protocol error: Unknown tool: 'reserve_stock'

The write operation reserve_stock was never exposed: pass --tool reserve_stock to opt in.
```

</details>

## Use it with your API

No install is needed from a checkout (`python -m plumbbridge ...`). To get the `plumbbridge` command, run `python -m pip install .` in the repository root. It is not on PyPI.

**1. Inspect.** Print the tool definitions without calling anything. A report on stderr lists what is exposed, what is held back, and what was skipped and why.

```sh
plumbbridge tools openapi.json
```

**2. Select.** By default only GET and HEAD operations become tools. To expose anything else, name exactly the operations you want:

```sh
plumbbridge tools openapi.json --tool lookup_stock --tool reserve_stock
```

**3. Serve.** Point your MCP client at the `serve` command. For example, in a client that reads an `mcpServers` block:

```json
{
  "mcpServers": {
    "warehouse": {
      "command": "plumbbridge",
      "args": ["serve", "/path/to/openapi.json", "--header-env", "Authorization=WAREHOUSE_AUTH"],
      "env": { "WAREHOUSE_AUTH": "Bearer ..." }
    }
  }
}
```

| Option | Meaning |
| --- | --- |
| `--tool NAME` | Expose exactly this operation. Repeatable. Without it: every GET and HEAD operation. |
| `--base-url URL` | API root to call. Default: the first `servers` entry of the description. |
| `--header-env HEADER=ENV_VARIABLE` | Send `HEADER` with the value of `ENV_VARIABLE` on every request. The value is never shown to the agent. Repeatable. |
| `--timeout SECONDS` | How long to wait for the API. Default 30. |

Without `--base-url`, the host that receives your requests and credentials comes from the description's `servers` entry, so always pass `--base-url` for a description you did not write. One trailing newline in a `--header-env` value is dropped; any other line break is refused at startup.

When the agent calls a tool, PlumbBridge checks the arguments against the input schema, builds the request from the operation's method and path template, and returns `HTTP <status>` plus the response body as text. Bad arguments are rejected before any request is sent. API errors, redirects and network failures come back as tool errors the agent can read.

## Explore the fixture

Read an inventory operation → Build the input contract → Inspect the generated definition → Call it.

Add a second query parameter to `lookup_stock` in the fixture and rerun the demo to see the input schema change.

[Edit the sample input](demo/fixture.json) · [Inspect the demo source](demo/run.py)

## Limits

- OpenAPI 3.x in **JSON** only. Convert YAML first. Swagger 2.0 is not supported.
- Only local references (`#/...`). An operation that uses an external or recursive reference is skipped with a reason.
- Path and query parameters and `application/json` request bodies. Operations with required header or cookie parameters, or a required body of another media type, are skipped. Optional ones are left out of the tool.
- Query arrays are sent as repeated keys. Other OpenAPI serialization styles are not implemented.
- Argument checking covers type, enum, required fields, properties and array items. It is not a full JSON Schema validator.
- Authentication is static headers from environment variables. No OAuth flows.
- MCP over stdio only, tools only. Protocol versions 2024-11-05, 2025-03-26 and 2025-06-18. Tested with the project's own protocol tests, not yet against specific MCP clients.
- Responses are returned as text and cut at 1 MB.

## Roadmap

- [x] **Specification support** — Resolve references and validate path and query parameters.
- [x] **Local MCP server** — Expose selected operations with tools/list and tools/call.
- [ ] **Deployment controls** — Credential injection from the environment, operation selection and stdio transport tests are in. Still open: per-call approval or policy, OAuth, an HTTP transport.

## Development

```sh
python -m unittest discover -s tests -v
```

See [CONTRIBUTING.md](CONTRIBUTING.md), [SECURITY.md](SECURITY.md) and [CHANGELOG.md](CHANGELOG.md). Released under the [MIT licence](LICENSE).

Built by [Plumbnote](https://plumbnote.com).
