# PlumbBridge

![PlumbBridge — Give an agent a typed API tool](assets/logo.png)

![openapi](https://img.shields.io/badge/openapi-79CCF3?style=flat-square) ![model-context-protocol](https://img.shields.io/badge/model--context--protocol-79CCF3?style=flat-square) ![tool-calling](https://img.shields.io/badge/tool--calling-79CCF3?style=flat-square)

**OpenAPI operations as agent tools.** A warehouse already has an inventory API. Turn one operation from its description into a tool definition a developer can inspect before connecting an agent.

## See it run

![Animated terminal output from the included PlumbBridge demo](assets/preview.gif)

From the repository root, run the preview with Python 3.8 or newer. It uses the standard library and a local fixture.

```sh
python demo/run.py
```

<details>
<summary>Read the demo output</summary>

```text
GET /stock/{sku}
{
  "name": "lookup_stock",
  "description": "Look up stock by SKU",
  "inputSchema": {
    "type": "object",
    "properties": {
      "sku": {
        "type": "string"
      }
    },
    "required": [
      "sku"
    ]
  }
}
```

</details>

## Explore the fixture

Read an inventory operation → Build the input contract → Inspect the generated definition.

Add a second inline parameter to the operation and rerun it to see the input schema change. The example emits a tool definition locally. Serving it over MCP is on the roadmap.

[Edit the sample input](demo/fixture.json) · [Inspect the demo source](demo/run.py)

## Roadmap

The repository currently contains the standalone preview. Planned milestones follow in implementation order.

- [ ] **Specification support** — Resolve references and validate path and query parameters.
- [ ] **Local MCP server** — Expose selected operations with tools/list and tools/call.
- [ ] **Deployment controls** — Add credential injection, per-tool permissions and transport tests.

Built by [Plumbnote](https://plumbnote.com).
