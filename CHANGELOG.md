# Changelog

## 0.1.0 (prepared, not released)

First working version. The earlier repository state was a 19-line preview script.

- `plumbbridge tools SPEC` prints the tool definitions an OpenAPI 3 description yields, without calling anything.
- `plumbbridge serve SPEC` serves them to an agent as a local MCP server over stdio (`initialize`, `ping`, `tools/list`, `tools/call`) and performs the HTTP request.
- Specification support: local `$ref` resolution, path-level and operation-level parameters, path and query parameters, JSON request bodies. Operations that cannot be represented are skipped with a reason.
- Deployment controls: only GET and HEAD operations are exposed unless operations are named with `--tool`; `--header-env` injects a credential from an environment variable; redirects are not followed; arguments are validated before any request is sent.
- `demo/run.py` now runs the real server end to end against a simulated local API.
