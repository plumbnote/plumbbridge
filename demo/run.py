"""End-to-end demo: fixture.json -> tool definitions -> real MCP server -> HTTP call.

The PlumbBridge server below is the real one, started as a subprocess and spoken to over
stdio exactly as an agent would. Only the warehouse API is SIMULATED: a tiny local HTTP
server in this file, bound to 127.0.0.1. Nothing leaves this machine.
"""
import json
import subprocess
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

ROOT = Path(__file__).resolve().parent.parent
FIXTURE = str(Path(__file__).with_name("fixture.json"))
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


def main():
    api = ThreadingHTTPServer(("127.0.0.1", 0), SimulatedWarehouse)
    threading.Thread(target=api.serve_forever, daemon=True).start()
    command = [sys.executable, "-m", "plumbbridge"]

    print("1. Inspect the tools before connecting an agent")
    print("$ plumbbridge tools demo/fixture.json")
    sys.stdout.flush()
    subprocess.run(command + ["tools", FIXTURE], cwd=ROOT, check=True, stderr=subprocess.STDOUT)

    print("\n2. Serve them over MCP and call one (simulated warehouse API on 127.0.0.1)")
    print("$ plumbbridge serve demo/fixture.json --base-url http://127.0.0.1:<port>")
    server = subprocess.Popen(
        command + ["serve", FIXTURE, "--base-url", "http://127.0.0.1:%d" % api.server_port],
        cwd=ROOT, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)

    def ask(ident, method, params):
        request = {"jsonrpc": "2.0", "id": ident, "method": method, "params": params}
        server.stdin.write(json.dumps(request).encode() + b"\n")
        server.stdin.flush()
        return json.loads(server.stdout.readline())

    def call(ident, name, arguments):
        print("\n-> tools/call %s %s" % (name, json.dumps(arguments)))
        answer = ask(ident, "tools/call", {"name": name, "arguments": arguments})
        if "error" in answer:
            print("<- protocol error: " + answer["error"]["message"])
        else:
            print("<- %s%s" % ("[isError] " if answer["result"]["isError"] else "",
                               answer["result"]["content"][0]["text"]))

    try:
        ask(1, "initialize", {"protocolVersion": "2025-06-18", "capabilities": {},
                              "clientInfo": {"name": "demo", "version": "0"}})
        listed = ask(2, "tools/list", {})["result"]["tools"]
        print("\n-> tools/list")
        print("<- " + ", ".join(tool["name"] for tool in listed))
        call(3, "lookup_stock", {"sku": "A-100", "warehouse": "north"})
        call(4, "lookup_stock", {"sku": "A-100", "warehouse": "east"})
        call(5, "reserve_stock", {"sku": "A-100", "body": {"units": 5}})
    finally:
        server.stdin.close()
        server.wait(timeout=10)
        api.shutdown()
    print("\nThe write operation reserve_stock was never exposed: pass --tool reserve_stock to opt in.")


if __name__ == "__main__":
    main()
