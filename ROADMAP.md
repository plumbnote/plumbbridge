# Roadmap

What is done, what is next, and what PlumbBridge will not do. Dates are not promised.

## Done

- 0.1.0: OpenAPI 3 JSON to MCP tools over stdio; read-only by default, writes opt-in with `--tool`;
  credentials from the environment, only to a base URL you name; `config --client` for seven clients;
  a Claude Skill; one-line installers.
- 0.2.0: `check` with Markdown, JSON, JUnit and HTML reports; a GitHub Action;
  MCP resources (`plumbbridge://guide`, `plumbbridge://spec`), prompts and a reference tool; a Claude
  Code plugin; an MCP Registry entry; `plumbbridge guide`; a daily update check you can turn off;
  the Plumbnote terminal look; the full-screen terminal app (`plumbbridge tui`, `plumbbridge[tui]`)
  and a Start Menu shortcut from the Windows installer.

## Next

- YAML descriptions without converting them first.
- Authentication from the description's `securitySchemes`: API keys in a query or cookie, and
  per-operation `security: []`.
- Testing against large public descriptions and more desktop MCP clients.

## Later

- OAuth flows.
- An HTTP transport (Streamable HTTP) besides stdio.
- Header parameters per call.

## Not planned

- A hosted service. PlumbBridge stays a local process.
- Per-call approval inside PlumbBridge: put [PlumbGate](https://github.com/plumbnote/plumbgate)'s
  `mcp-proxy` in front instead.
- Third-party dependencies without a strong reason.

Ideas and votes: [issues](https://github.com/plumbnote/plumbbridge/issues).
