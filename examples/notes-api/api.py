"""A tiny notes API for the example: standard library only, in memory, bound to 127.0.0.1.

    python examples/notes-api/api.py            # serves on http://127.0.0.1:8765 until Ctrl-C
"""
import json
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit

NOTES = [{"id": 1, "text": "Order more A-100", "tags": ["stock"]}]


class NotesApi(BaseHTTPRequestHandler):
    def do_GET(self):
        url = urlsplit(self.path)
        query = parse_qs(url.query)
        if url.path == "/notes":
            notes = [n for n in reversed(NOTES) if "tag" not in query or query["tag"][0] in n["tags"]]
            return self._send(200, notes[:int(query.get("limit", ["100"])[0])])
        if url.path.startswith("/notes/") and url.path[7:].isdigit():
            note = next((n for n in NOTES if n["id"] == int(url.path[7:])), None)
            return self._send(200, note) if note else self._send(404, {"error": "no such note"})
        self._send(404, {"error": "not found"})

    def do_POST(self):
        if urlsplit(self.path).path != "/notes":
            return self._send(404, {"error": "not found"})
        body = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}")
        note = {"id": len(NOTES) + 1, "text": str(body.get("text", "")), "tags": list(body.get("tags", []))}
        NOTES.append(note)
        self._send(201, note)

    def _send(self, status, payload):
        data = json.dumps(payload).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *args):
        pass


def start(port=0):
    server = ThreadingHTTPServer(("127.0.0.1", port), NotesApi)
    return server


if __name__ == "__main__":
    api = start(int(sys.argv[1]) if len(sys.argv) > 1 else 8765)
    print(f"Notes API on http://127.0.0.1:{api.server_port} (Ctrl-C to stop)", flush=True)
    try:
        api.serve_forever()
    except KeyboardInterrupt:
        pass
