# Notes API: a real local API, served over MCP

This example has three parts:

- [`api.py`](api.py): a small notes API (list, read, create) using only Python's standard library,
  in memory, bound to 127.0.0.1.
- [`openapi.json`](openapi.json): its OpenAPI description. `NewNote.id` is `readOnly`, so the
  `create_note` tool does not ask for it.
- [`run.py`](run.py): starts the API on a free port, starts `plumbbridge serve` with the write
  operation `create_note` opted in, and talks MCP to it over stdio as an agent's client would.

Run it from the root of a checkout:

```sh
python examples/notes-api/run.py
```

What you see:

1. `initialize`: the server's `instructions` for the agent.
2. `resources/read plumbbridge://guide`: one line per tool, with its arguments.
3. `prompts/get plan_call`: a prompt that asks the agent to plan calls before making any.
4. `tools/list`: the three operations and the read-only `plumbbridge_get_reference` tool.
5. `tools/call`: a note is created (`HTTP 201`), listed by tag, and a missing note comes back as a
   tool error (`HTTP 404`) the agent can read.

To use the API with a real agent instead, run the API in one terminal:

```sh
python examples/notes-api/api.py
```

and connect your client to it (the description's `servers` entry is `http://127.0.0.1:8765`):

```sh
python -m plumbbridge config examples/notes-api/openapi.json --name notes --tool list_notes --tool get_note --tool create_note --client claude-desktop --print
```

Drop `--print` to write the entry into Claude Desktop's config.
