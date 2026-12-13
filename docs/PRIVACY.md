---
title: Privacy
---

# Privacy

PlumbBridge has no account, no server of its own and **no telemetry**: it never sends usage data,
the descriptions you read, tool calls or their results anywhere. This page lists every network
connection it makes.

## 1. The API you configure

`plumbbridge serve` sends one HTTP request per tool call, to the base URL you name with `--base-url`
or, without it, to the first `servers` entry of the description. The request carries the tool's
arguments and the headers you configure with `--header-env`, plus `Accept` and
`User-Agent: plumbbridge/<version>`. Redirects are not followed. The response goes to the agent
that called the tool, and through it to whatever model provider that agent uses: that is the
agent's data flow, not PlumbBridge's.

`plumbbridge demo`, the tests and the examples only connect to servers they start on 127.0.0.1.
Apart from the update check below, `tools`, `check`, `config`, `guide` and `skill` make no network
connection.

The terminal app (`plumbbridge tui`) connects only when you ask it to: **Send** makes the same
request as `serve` would, **Start server** runs `serve` itself, and a description given as a URL is
downloaded once (`GET` with `Accept` and `User-Agent: plumbbridge/<version>`, https only, no
redirects) and saved under `specs/` in the cache folder below.

## 2. The update check

Once a day at most, PlumbBridge asks GitHub whether a newer release exists:

- Request: `GET https://api.github.com/repos/plumbnote/plumbbridge/releases/latest`, no token, no
  cookies, `User-Agent: plumbbridge/<version> update-check`. GitHub sees your IP address and that
  user agent, as with any request to GitHub.
- It runs in a background thread and never delays a command. A redirect to any host other than
  `api.github.com` is refused. Nothing is downloaded or installed.
- The answer (checked time, your version, the latest version and its release URL) is saved in
  `update-check.json` in PlumbBridge's cache folder: `%LOCALAPPDATA%\plumbbridge` on Windows,
  `~/Library/Caches/plumbbridge` on macOS, `$XDG_CACHE_HOME/plumbbridge` or `~/.cache/plumbbridge`
  elsewhere, or `PLUMBBRIDGE_STATE` if set.
- A newer version is mentioned on stderr, never on stdout, so the MCP stream of `serve` is untouched.

It does not run when any of these is true:

- `PLUMBBRIDGE_NO_UPDATE_CHECK` is set to anything other than empty or `0`;
- `CI` is set (GitHub Actions and most CI systems set it);
- you ran `plumbbridge update-check --off` (saved as `"update_check": false` in `settings.json` in
  the same folder; `--on` turns it back).

`plumbbridge update-check` asks GitHub once, right away, and prints the answer.

## 3. The GitHub Action

The Action runs in your workflow: `pip` downloads PlumbBridge from PyPI, and with `comment` on it
reads and writes one comment on the pull request through the GitHub API with the workflow's token.

## Files PlumbBridge writes

Only when you ask: the client config files `config --client` names (with a `.bak` copy), the skill
(`skill install`), reports (`check --out`), plus the two small JSON files above. The terminal app also writes
`tui-first-run` (so the welcome guide shows once) and downloaded descriptions under `specs/`, in
the same cache folder.
