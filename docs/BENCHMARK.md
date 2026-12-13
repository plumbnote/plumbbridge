---
title: Benchmark
---

# Benchmark

How long PlumbBridge takes to start, to read a large description, and to answer a tool call.
Measured with [`benchmarks/bench.py`](https://github.com/plumbnote/plumbbridge/blob/main/benchmarks/bench.py);
the raw output is [`benchmark/2026-12-13-windows.json`](https://github.com/plumbnote/plumbbridge/blob/main/docs/benchmark/2026-12-13-windows.json).

## Machine and method

- 13 December 2026, PlumbBridge 0.1.0 plus the changes of the pull request that added this page.
- Windows 11 Pro (build 26300), 13th Gen Intel Core i7-13700H (20 logical CPUs), Python 3.11.8,
  on mains power. The laptop was running other work at the same time (several development
  sessions), so these are not best-case numbers.
- Everything local: the "API" is a stdlib HTTP server on 127.0.0.1 that returns a 32-byte JSON body.
  `PLUMBBRIDGE_NO_UPDATE_CHECK=1`, so no network request was made.

| What | Runs | Median | p95 | Min |
|---|---|---|---|---|
| `python -c pass` (the interpreter alone, for comparison) | 20 | 393 ms | 429 ms | 315 ms |
| `plumbbridge tools warehouse.json`, new process each run | 20 | 1100 ms | 1192 ms | 934 ms |
| Building tools from a 1,000-operation description (in process) | 10 | 24.7 ms | 31.3 ms | 20.9 ms |
| Starting `serve` until the `initialize` answer | 20 | 1090 ms | 1206 ms | 994 ms |
| One `tools/call` over stdio, including the HTTP request | 500 | 15.0 ms | 24.7 ms | 1.4 ms |

## What it means

- Start-up dominates: about 0.4 s is the Python interpreter on this machine, most of the rest is
  importing the standard library's HTTP client (`urllib.request`, `http.client`, `email`). An MCP
  client pays it once per session.
- Reading the description is not a bottleneck: 1,000 operations with shared `$ref` parameters
  become tools in about 25 ms.
- A tool call adds a few milliseconds on top of the API's own response time; the median 15 ms here
  includes the local HTTP request and JSON-RPC over pipes on a busy machine.

## Repeat it

```sh
python benchmarks/bench.py
```

It prints the same JSON. Please include your OS, CPU and Python version if you share numbers.
