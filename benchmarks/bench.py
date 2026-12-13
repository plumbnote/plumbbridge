"""PlumbBridge benchmark: what docs/BENCHMARK.md reports. Standard library only, nothing leaves the machine.

    python benchmarks/bench.py            # prints a JSON result

0. python_startup_ms: wall time of `python -c pass`, the floor under every command below that starts a process.
1. cli_tools_ms: wall time of `python -m plumbbridge tools warehouse.json` (a new process each run).
2. build_1000_ops_ms: build() on a generated description with 1,000 operations, in process.
3. serve_initialize_ms: from starting `plumbbridge serve` to the answer to `initialize`.
4. tool_call_ms: one tools/call over stdio to a local HTTP API on 127.0.0.1, 500 calls one after another.
"""
import json
import os
import platform
import statistics
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from plumbbridge import __version__  # noqa: E402
from plumbbridge.openapi import build  # noqa: E402

SAMPLE = str(ROOT / "plumbbridge" / "warehouse.json")
ENV = dict(os.environ, PLUMBBRIDGE_NO_UPDATE_CHECK="1")


def summary(samples):
    samples = sorted(samples)
    return {"runs": len(samples), "median": round(statistics.median(samples), 2),
            "p95": round(samples[int(len(samples) * 0.95) - 1], 2), "min": round(samples[0], 2)}


def process_time(argv, runs=20):
    times = []
    for _ in range(runs):
        start = time.perf_counter()
        subprocess.run([sys.executable, *argv], cwd=str(ROOT), env=ENV, capture_output=True, check=True)
        times.append((time.perf_counter() - start) * 1000)
    return summary(times)


def build_large(runs=10, count=1000):
    paths = {f"/things{i}/{{id}}": {"get": {"operationId": f"get_thing_{i}", "summary": "Read one",
                                            "parameters": [{"$ref": "#/components/parameters/Id"},
                                                           {"name": "fields", "in": "query",
                                                            "schema": {"type": "array", "items": {"type": "string"}}}]}}
             for i in range(count)}
    spec = {"openapi": "3.0.3", "paths": paths, "components": {"parameters": {
        "Id": {"name": "id", "in": "path", "required": True, "schema": {"type": "string"}}}}}
    times = []
    for _ in range(runs):
        start = time.perf_counter()
        operations, skipped = build(spec)
        times.append((time.perf_counter() - start) * 1000)
        assert len(operations) == count and not skipped
    return summary(times)


class Api(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def do_GET(self):
        body = b'{"sku": "A-100", "on_hand": 30}'
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


def serve(base, runs):
    process = subprocess.Popen([sys.executable, "-m", "plumbbridge", "serve", SAMPLE, "--base-url", base],
                               cwd=str(ROOT), env=ENV, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                               stderr=subprocess.DEVNULL)

    def ask(ident, method, params):
        process.stdin.write(json.dumps({"jsonrpc": "2.0", "id": ident, "method": method, "params": params}).encode() + b"\n")
        process.stdin.flush()
        return json.loads(process.stdout.readline())
    return process, ask


def serve_initialize(base, runs=20):
    times = []
    for _ in range(runs):
        start = time.perf_counter()
        process, ask = serve(base, runs)
        ask(1, "initialize", {"protocolVersion": "2025-11-25"})
        times.append((time.perf_counter() - start) * 1000)
        process.stdin.close()
        process.wait()
    return summary(times)


def tool_calls(base, calls=500):
    process, ask = serve(base, calls)
    ask(0, "initialize", {"protocolVersion": "2025-11-25"})
    times = []
    for i in range(1, calls + 1):
        start = time.perf_counter()
        answer = ask(i, "tools/call", {"name": "lookup_stock", "arguments": {"sku": "A-100", "warehouse": "north"}})
        times.append((time.perf_counter() - start) * 1000)
        assert answer["result"]["isError"] is False, answer
    process.stdin.close()
    process.wait()
    return summary(times)


def machine():
    cpu = platform.processor()
    if sys.platform == "win32":
        try:
            import winreg
            key = winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"HARDWARE\DESCRIPTION\System\CentralProcessor\0")
            cpu = winreg.QueryValueEx(key, "ProcessorNameString")[0].strip()
        except OSError:
            pass
    return {"os": platform.platform(), "cpu": cpu, "logical_cpus": os.cpu_count(),
            "python": platform.python_version(), "plumbbridge": __version__}


if __name__ == "__main__":
    api = ThreadingHTTPServer(("127.0.0.1", 0), Api)
    threading.Thread(target=api.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{api.server_port}"
    result = {"machine": machine(), "date": time.strftime("%Y-%m-%d"),
              "python_startup_ms": process_time(["-c", "pass"]),
              "cli_tools_ms": process_time(["-m", "plumbbridge", "tools", SAMPLE]), "build_1000_ops_ms": build_large(),
              "serve_initialize_ms": serve_initialize(base), "tool_call_ms": tool_calls(base)}
    api.shutdown()
    print(json.dumps(result, indent=2))
