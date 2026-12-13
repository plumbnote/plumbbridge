---
title: MCP reference
---

# MCP reference

What `plumbbridge serve` offers an MCP client. Transport: stdio, newline-delimited JSON-RPC.
Protocol versions 2024-11-05, 2025-03-26, 2025-06-18 and 2025-11-25.

## initialize

The reply has `capabilities` `tools`, `resources` and `prompts`, and `instructions` telling the
agent that each tool sends one real request to the API root, where to read the guide, and that tools
whose `readOnlyHint` is false change data.

## Tools

- One tool per exposed operation, named by `operationId`, with `title`, `annotations`
  (`readOnlyHint` for GET and HEAD, `destructiveHint` for DELETE) and an `inputSchema` built from the
  path and query parameters and the JSON body (`body`).
- `plumbbridge_get_reference` (read-only, sends no request): argument `topic`, one of `guide`,
  `spec`, `example`. The same text as the resources below, for clients that only support tools. If
  the API itself has an operation with this name, the API's operation wins and this tool is left out.

## Resources

| URI | Type | Content |
|---|---|---|
| `plumbbridge://guide` | text/markdown | Every exposed tool with its signature, method and path; how arguments, results and errors look; the safety rule for write tools. |
| `plumbbridge://spec` | application/json | The OpenAPI description being bridged. |
| `plumbbridge://examples/warehouse` | application/json | PlumbBridge's bundled example description. |

`resources/read` with another URI returns error `-32002`.

## Prompts

| Name | Arguments | Asks the agent to |
|---|---|---|
| `explore_api` | none | read the guide and summarise what each tool does, which only read and which change data, before calling anything |
| `plan_call` | `goal` (required) | plan the calls that reach the goal, look things up with read-only tools, and ask before any call that changes data |
| `explain_error` | `error` (required) | explain a tool error (arguments, API or network) and how to change the call |

## Try it

The [notes-api example](https://github.com/plumbnote/plumbbridge/tree/main/examples/notes-api)
starts a local API and `serve`, then calls `initialize`, `resources/read`, `prompts/get`,
`tools/list` and `tools/call` over stdio:

```sh
python examples/notes-api/run.py
```
