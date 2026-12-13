# Check report: a description with problems

[`openapi.json`](openapi.json) describes an orders API with four operations. Two of them cannot
become tools, and one loses an optional part:

- `GET /orders/{id}` declares `id` both as a path and a query parameter. A tool argument can only
  have one meaning, so PlumbBridge refuses the operation (`parameter name 'id' is used twice`)
  instead of guessing where the value goes.
- `GET /orders/{id}/label` needs a header parameter, which PlumbBridge cannot send per call.
- `GET /orders` has an optional header parameter: it is left out of the tool and listed as a note.

Check it and write a report:

```sh
python -m plumbbridge check examples/check-report/openapi.json --format html --out report.html
```

The command exits `1` because operations were skipped. The same check in other formats:

```sh
python -m plumbbridge check examples/check-report/openapi.json --format markdown
python -m plumbbridge check examples/check-report/openapi.json --format json --out report.json
python -m plumbbridge check examples/check-report/openapi.json --format junit --out report.xml
```

The repository's own workflow (`.github/workflows/action.yml`) runs the
[GitHub Action](../../docs/GITHUB_ACTION.md) on this file and expects it to report the failure.
