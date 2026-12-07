# Contributing

PlumbBridge is standard-library Python. There is nothing to install to work on it.

```sh
python -m unittest discover -s tests -v   # all tests, about five seconds
python demo/run.py                        # end-to-end demo
python -m plumbbridge tools demo/fixture.json
```

- Keep it dependency-free and small. A change that needs a third-party package needs a strong reason.
- New behaviour comes with a test in `tests/test_plumbbridge.py`. Tests that involve HTTP use a real local server, not mocks.
- An OpenAPI construct PlumbBridge cannot represent must skip that operation with a reason, never produce a tool that sends a wrong request.
- `plumbbridge serve` must write nothing but MCP messages to stdout.
- Report vulnerabilities privately. See [SECURITY.md](SECURITY.md).

The project has no licence file yet, so the terms for contributions are not settled. Until one is added, open an issue before sending a pull request.
