# Changelog

## 0.1.0 (prepared, not released)

First working version. The earlier repository state was a 19-line preview script.

- `plumbbridge tools SPEC` prints the tool definitions an OpenAPI 3 description yields, without calling anything.
- `plumbbridge serve SPEC` serves them to an agent as a local MCP server over stdio (`initialize`, `ping`, `tools/list`, `tools/call`) and performs the HTTP request.
- Specification support: local `$ref` resolution, path-level and operation-level parameters, path and query parameters, JSON request bodies. Operations that cannot be represented are skipped with a reason.
- Deployment controls: only GET and HEAD operations are exposed unless operations are named with `--tool`; `--header-env` injects a credential from an environment variable; redirects are not followed; arguments are validated before any request is sent.
- `demo/run.py` now runs the real server end to end against a simulated local API.
- Hardening after review: a description path that does not start with `/` is skipped and a request is refused if its URL leaves the base URL; `--header-env` values with line breaks are refused at startup without echoing them, and request-layer error text is never passed to the agent; deeply nested or exponentially expanding `$ref` structures skip the operation instead of crashing or hanging.
