---
title: GitHub Action
---

# GitHub Action

`plumbnote/plumbbridge` is a GitHub Action. It installs PlumbBridge from PyPI, runs
`plumbbridge check` on your OpenAPI description, writes the report to the job summary, uploads
Markdown, JSON, JUnit and HTML reports as an artifact, and (on pull requests) posts or updates one
results comment.

```yaml
name: API description
on: [pull_request]
permissions:
  contents: read
  pull-requests: write   # only for the comment; leave out with comment: 'false'
jobs:
  plumbbridge:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v5
      - uses: plumbnote/plumbbridge@main
        with:
          spec: openapi.json
          tools: list_orders get_order create_order
```

The step fails when an operation of the description cannot become a tool (a parameter name used
twice, a required header parameter, ...), so a change to the description that would break an agent
is caught in review. Pin a release tag such as `@v0.2.0`, or a commit, instead of `@main`.

The `check` command is in PlumbBridge 0.2.0 and later, so the Action installs `plumbbridge>=0.2.0`
from PyPI. A `package` older than that stops the step with a clear error.

## Inputs

| Input | Default | Meaning |
|---|---|---|
| `spec` | (required) | Path to the OpenAPI 3 description (JSON). |
| `tools` | every GET and HEAD | Operation names to expose, separated by spaces or new lines (like `--tool`). |
| `package` | `plumbbridge>=0.2.0` | What pip installs: the latest from PyPI, a pinned `plumbbridge==X.Y.Z` (0.2.0 or later), or a path such as `.`. |
| `python-version` | `3.12` | Python set up with `actions/setup-python`. Empty: use the runner's Python. |
| `out` | `plumbbridge-report` | Directory for `report.md`, `report.json`, `report.xml` (JUnit) and `report.html`. |
| `summary` | `true` | Add the Markdown report to the job summary. |
| `upload` | `true` | Upload the report directory as an artifact. |
| `artifact-name` | `plumbbridge-report` | Artifact name; also keeps several comments on one pull request apart. |
| `comment` | `auto` | `auto` (pull request events only), `true` or `false`. Needs `pull-requests: write`. |
| `github-token` | `github.token` | Token for the comment. |
| `fail-on-skipped` | `true` | Fail the step when an operation was skipped. `false` only reports. |

## Outputs

| Output | Meaning |
|---|---|
| `passed` | `"true"` when every operation became a tool. |
| `exit-code` | `0` all became tools, `1` some were skipped, `2` invalid input. |
| `report-dir` | The directory with the reports. |

On pull requests from forks the token cannot comment: the step warns and carries on.

## The same check without the Action

```sh
plumbbridge check openapi.json --format junit --out plumbbridge.xml
```

This repository runs the Action on its own examples in
[`.github/workflows/action.yml`](https://github.com/plumbnote/plumbbridge/blob/main/.github/workflows/action.yml).
