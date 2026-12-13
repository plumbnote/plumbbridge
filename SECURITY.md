# Security Policy

## Supported versions

Only the latest release gets security fixes.

## Reporting a vulnerability

Report it privately through GitHub private vulnerability reporting: <https://github.com/plumbnote/plumbbridge/security/advisories/new>. Do not open a public issue or pull request for an unfixed vulnerability. Include what you found, how to reproduce it, and the output of `plumbbridge --version`. You will get a first reply within 7 days.

## What counts as a security issue

- A tool call that reaches a host other than the configured base URL, or a path other than the operation's template (for example through a crafted path argument).
- A call to an operation that was not exposed (a write operation without `--tool`).
- A value passed with `--header-env` appearing in tool definitions, tool results, stdout or stderr.
- Code execution or a crash of the server from a crafted OpenAPI description or JSON-RPC message.

## Design notes

- The agent chooses tool arguments. It never chooses the host, the method or the path template: those come from the description and `--base-url`, which the operator supplies.
- Credentials (`--header-env`) are only sent when `--base-url` is given: a downloaded description's `servers` entry is never trusted with them. Operations or path items with their own `servers`, and description paths with `.`/`..` segments or encoded dots, slashes or backslashes, are skipped. A base URL containing `user:password@`, a query or a fragment is refused without being echoed.
- Path arguments are percent-encoded as one segment. Empty, `.` and `..` are rejected.
- Only GET and HEAD operations are exposed by default. Naming an operation with `--tool` is the operator's decision that an agent may call it. PlumbBridge has no per-call approval step.
- Redirects are reported to the agent as errors and not followed, so an injected credential is only sent to the configured base URL.
- API responses are returned to the agent as text, capped at 1 MB. Treat an API you bridge as able to put text in front of your agent.
- Argument validation covers type, enum, required, properties and array items. It is not a full JSON Schema validator; the API remains responsible for its own validation.
- TLS verification and proxy settings are Python's defaults (`urllib`). There are no third-party dependencies.
