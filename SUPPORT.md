# Support

PlumbBridge is maintained by Plumbnote as open source, on a best-effort basis.

- **Something does not work:** read [docs/TROUBLESHOOTING.md](docs/TROUBLESHOOTING.md) first, then
  [open a bug report](https://github.com/plumbnote/plumbbridge/issues/new/choose). Include
  `plumbbridge --version`, your OS and Python version, the command you ran, and its stderr
  (`--debug` adds a traceback). Leave out secrets: PlumbBridge never prints them, so they should not
  be in its output.
- **A description PlumbBridge skips:** run
  `plumbbridge check openapi.json --format markdown` and attach the report (or the relevant part of
  the description).
- **An idea:** [open a feature request](https://github.com/plumbnote/plumbbridge/issues/new/choose).
  See [ROADMAP.md](ROADMAP.md) for what is planned.
- **A vulnerability:** report it privately, never in a public issue. See [SECURITY.md](SECURITY.md).
- **Getting started:** [docs/QUICKSTART.md](docs/QUICKSTART.md), or `plumbbridge guide` in your terminal.
