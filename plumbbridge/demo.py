"""`plumbbridge demo`: the bundled warehouse.json -> tool definitions -> real MCP server -> HTTP call.

The PlumbBridge server is the real one, started as a subprocess and spoken to over stdio exactly as
an agent would. Only the warehouse API is SIMULATED: a tiny local HTTP server bound to 127.0.0.1.
Nothing leaves this machine.
"""
import json
import subprocess
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from .style import out

SAMPLE = str(Path(__file__).with_name("warehouse.json"))
STOCK = {"A-100": {"north": 30, "south": 12}}


class SimulatedWarehouse(BaseHTTPRequestHandler):
    def do_GET(self):
        url = urlsplit(self.path)
        sku = url.path[len("/stock/"):]
        if not url.path.startswith("/stock/") or sku not in STOCK:
            return self._send(404, {"error": "unknown sku"})
        warehouse = parse_qs(url.query).get("warehouse", [None])[0]
        on_hand = STOCK[sku][warehouse] if warehouse else sum(STOCK[sku].values())
        self._send(200, {"sku": sku, "warehouse": warehouse or "all", "on_hand": on_hand})

    def _send(self, status, payload):
        body = json.dumps(payload).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


def main() -> int:
    api = ThreadingHTTPServer(("127.0.0.1", 0), SimulatedWarehouse)
    threading.Thread(target=api.serve_forever, daemon=True).start()
    # the parent of the package, so `-m plumbbridge` works from a checkout as well as when installed
    command, cwd = [sys.executable, "-m", "plumbbridge"], str(Path(__file__).resolve().parent.parent)

    look = out()
    arrow, back = (look.symbol("arrow"), look.symbol("back")) if look.color else ("->", "<-")

    def step(text, shell):
        print(look.heading(text))
        print(look.paint("$ ", "muted") + look.command(shell))

    step("1. Inspect the tools before connecting an agent", "plumbbridge tools warehouse.json")
    sys.stdout.flush()
    subprocess.run(command + ["tools", SAMPLE], cwd=cwd, check=True, stderr=subprocess.STDOUT)

    print()
    step("2. Serve them over MCP and call one (simulated warehouse API on 127.0.0.1)",
         "plumbbridge serve warehouse.json --base-url http://127.0.0.1:<port>")
    server = subprocess.Popen(
        command + ["serve", SAMPLE, "--base-url", "http://127.0.0.1:%d" % api.server_port],
        cwd=cwd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)

    def ask(ident, method, params):
        request = {"jsonrpc": "2.0", "id": ident, "method": method, "params": params}
        server.stdin.write(json.dumps(request).encode() + b"\n")
        server.stdin.flush()
        return json.loads(server.stdout.readline())

    def call(ident, name, arguments):
        print("\n%s %s %s" % (look.paint(arrow, "accent"), look.bold("tools/call " + name), json.dumps(arguments)))
        answer = ask(ident, "tools/call", {"name": name, "arguments": arguments})
        if "error" in answer:
            print(look.paint(back + " protocol error: ", "danger") + answer["error"]["message"])
        elif answer["result"]["isError"]:
            print(look.paint(back + " [isError] ", "danger") + answer["result"]["content"][0]["text"])
        else:
            print(look.paint(back + " ", "success") + answer["result"]["content"][0]["text"])

    try:
        ask(1, "initialize", {"protocolVersion": "2025-06-18", "capabilities": {},
                              "clientInfo": {"name": "demo", "version": "0"}})
        listed = ask(2, "tools/list", {})["result"]["tools"]
        print("\n%s %s" % (look.paint(arrow, "accent"), look.bold("tools/list")))
        print(look.paint(back + " ", "success") + ", ".join(tool["name"] for tool in listed))
        call(3, "lookup_stock", {"sku": "A-100", "warehouse": "north"})
        call(4, "lookup_stock", {"sku": "A-100", "warehouse": "east"})
        call(5, "reserve_stock", {"sku": "A-100", "body": {"units": 5}})
    finally:
        server.stdin.close()
        server.wait(timeout=10)
        api.shutdown()
    print("\nThe write operation reserve_stock was never exposed: pass %s to opt in." % look.command("--tool reserve_stock"))
    print("%s %s" % (look.bold("Next:"), look.command("plumbbridge tools your-openapi.json")))
    return 0
