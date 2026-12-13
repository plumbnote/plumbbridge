---
layout: home
title: PlumbBridge
---

PlumbBridge turns the operations in an OpenAPI description into tools an agent can call, served as a
local MCP server over stdio. Read-only by default: write operations are exposed only when you name
them. Standard-library Python, no dependencies, nothing leaves your machine except the API calls
you configure.

```sh
pipx install plumbbridge
plumbbridge demo
```

## Guides

- [Quickstart](QUICKSTART.md): install, run the demo, bridge your first description.
- [Terminal app](TUI.md): `plumbbridge tui`, browse and try the tools, run the server, copy the config.
- [Connect your agent](CONNECT_YOUR_AGENT.md): Claude Code (plugin or one command), Claude Desktop,
  Cursor, VS Code, Codex, Gemini CLI, OpenCode.
- [Bridging a spec](BRIDGING_A_SPEC.md): choosing tools, base URL, credentials, what is skipped and why.
- [OpenCode](OPENCODE.md): OpenCode's config, including credentials.
- [MCP reference](MCP.md): tools, resources, prompts and the reference tool the server offers.
- [GitHub Action](GITHUB_ACTION.md): check a description in CI with reports and a pull request comment.
- [Troubleshooting](TROUBLESHOOTING.md)
- [Privacy](PRIVACY.md): exactly what PlumbBridge does on the network.
- [Benchmark](BENCHMARK.md): measured on a stated machine, with the script to repeat it.

Source, issues and releases: [github.com/plumbnote/plumbbridge](https://github.com/plumbnote/plumbbridge).
