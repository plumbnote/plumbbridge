---
title: Quickstart
---

# Quickstart

From nothing to an agent calling your API, step by step. About five minutes.

> `check`, `guide`, `update-check`, the MCP resources and prompts, and the plugin are new since
> 0.1.0. Until the next release, install from `main` (step 1, last command) or run from a checkout
> with `python -m plumbbridge`.

## 1. Install

You need Python 3.11 or later.

```sh
pipx install plumbbridge
```

No pipx? `python -m pip install --user plumbbridge`, or the one-line installers in the
[README](https://github.com/plumbnote/plumbbridge#install). For the newest code:

```sh
pipx install git+https://github.com/plumbnote/plumbbridge.git
```

Check it:

```sh
plumbbridge --version
```

## 2. Run the demo

```sh
plumbbridge demo
```

It prints the tools an agent would get from the bundled warehouse description, starts the real MCP
server, and calls a tool over stdio. Only the warehouse API is simulated, on 127.0.0.1.

Prefer to be walked through it? `plumbbridge guide start` shows one step at a time
(Enter: next, `b`: back, `?`: keys, `q`: quit).

## 3. Get your API's description

PlumbBridge reads OpenAPI 3.x in JSON. Many APIs publish it, often at `/openapi.json` or
`/v3/api-docs`. Save it as `openapi.json`. A YAML description must be converted to JSON first.

## 4. See which tools it yields

```sh
plumbbridge tools openapi.json
```

stdout is the tool JSON. stderr lists each operation as `exposed`, `not exposed` (write operations
are opt-in) or `skipped`, with the reason. Exit code `1` means some operations were skipped; the rest
still work.

For a report you can keep or share:

```sh
plumbbridge check openapi.json --format html --out report.html
```

## 5. Choose the tools

By default every GET and HEAD operation becomes a tool. Name exactly the ones you want instead,
including any write operation:

```sh
plumbbridge tools openapi.json --tool list_orders --tool create_order
```

Fewer tools is better: above 40, agents choose less accurately.

## 6. Connect your agent

One command per client. For Claude Desktop:

```sh
plumbbridge config openapi.json --base-url https://api.example.com --tool list_orders --client claude-desktop
```

If the API needs a key, add `--header-env Authorization=API_AUTH`: the client config gets a
placeholder for `API_AUTH` that you fill in yourself. Restart the client.

Other clients, the Claude Code plugin and the details: [Connect your agent](CONNECT_YOUR_AGENT.md).

## 7. Ask

In the client, ask something the API can answer. Try the prompt `explore_api` first: it asks the
agent to read the `plumbbridge://guide` resource and summarise what each tool does before calling
anything.

## Next

- [Bridging a spec](BRIDGING_A_SPEC.md): base URL, credentials, what gets skipped and why.
- [GitHub Action](GITHUB_ACTION.md): check the description on every pull request.
- [Troubleshooting](TROUBLESHOOTING.md).
