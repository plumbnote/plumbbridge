# Examples

Each folder is one example with its own README and the exact command to run. Run them from the root
of a checkout (`python -m plumbbridge` needs no install there), or replace `python -m plumbbridge`
with `plumbbridge` if you installed it. All of them run on your machine only; none needs a key.

| Example | What it shows | Command |
|---|---|---|
| [warehouse](warehouse/) | The bundled sample: inspect tools, opt in to a write | `python -m plumbbridge tools examples/warehouse/warehouse.json` |
| [notes-api](notes-api/) | A real local API, `serve` over stdio, and an MCP client using tools, resources and prompts | `python examples/notes-api/run.py` |
| [check-report](check-report/) | A description with problems, checked into an HTML, JSON, JUnit or Markdown report | `python -m plumbbridge check examples/check-report/openapi.json --format html --out report.html` |

The tests in `tests/test_plumbbridge.py` (`ExampleTests`) run every command above.
