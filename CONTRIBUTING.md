# Contributing

PlumbBridge is standard-library Python. There is nothing to install to work on it.

```sh
python -m unittest discover -s tests -v   # all tests, about fifteen seconds
python -m plumbbridge demo                # end-to-end demo on the bundled sample
python -m plumbbridge tools plumbbridge/warehouse.json
python examples/notes-api/run.py          # MCP tools, resources and prompts over stdio
python benchmarks/bench.py                # docs/BENCHMARK.md
```

- Building the wheel or sdist (`python -m build`) needs setuptools 77 or newer for the SPDX `license` field; build isolation fetches it automatically.
- Keep it dependency-free and small. A change that needs a third-party package needs a strong reason.
- New behaviour comes with a test in `tests/test_plumbbridge.py`. Tests that involve HTTP use a real local server, not mocks.
- An OpenAPI construct PlumbBridge cannot represent must skip that operation with a reason, never produce a tool that sends a wrong request.
- `plumbbridge serve` must write nothing but MCP messages to stdout. The update check and the guide only ever write to stderr or to other commands' stdout.
- A command or flag in `docs/`, `examples/` or the guide must exist and run: the tests run every example and every guide command.
- Docs site: `docs/` is built by Jekyll (`.github/workflows/pages.yml`); blog posts go in `docs/_posts/`.
- Report vulnerabilities privately. See [SECURITY.md](SECURITY.md).

PlumbBridge is released under the [MIT licence](LICENSE). Contributions are accepted under the same licence.
