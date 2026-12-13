"""The notes example end to end: a local API, `plumbbridge serve` over stdio, and an MCP client.

    python examples/notes-api/run.py

It starts the notes API on a free port on 127.0.0.1, starts `python -m plumbbridge serve` with the
write operation create_note opted in, then speaks MCP to it the way an agent's client does: it reads
the guide resource, gets a prompt, lists the tools and calls three of them. Nothing leaves this machine.
"""
import json
import os
import subprocess
import sys
import threading
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from api import start  # noqa: E402

api = start()
threading.Thread(target=api.serve_forever, daemon=True).start()
command = [sys.executable, "-m", "plumbbridge", "serve", str(HERE / "openapi.json"),
           "--base-url", f"http://127.0.0.1:{api.server_port}", "--tool", "list_notes", "--tool", "get_note",
           "--tool", "create_note"]
print("$ plumbbridge serve openapi.json --base-url http://127.0.0.1:<port> --tool list_notes --tool get_note --tool create_note")
server = subprocess.Popen(command, cwd=str(HERE.parent.parent), stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                          stderr=subprocess.DEVNULL, env=dict(os.environ, PLUMBBRIDGE_NO_UPDATE_CHECK="1"))
ident = 0


def ask(method, params=None):
    global ident
    ident += 1
    server.stdin.write(json.dumps({"jsonrpc": "2.0", "id": ident, "method": method, "params": params or {}}).encode() + b"\n")
    server.stdin.flush()
    answer = json.loads(server.stdout.readline())
    if "error" in answer:
        raise SystemExit(f"{method} failed: {answer['error']['message']}")
    return answer["result"]


try:
    init = ask("initialize", {"protocolVersion": "2025-11-25", "capabilities": {}, "clientInfo": {"name": "example", "version": "0"}})
    print("\n-> initialize\n<- instructions: " + init["instructions"][:110] + "...")
    guide = ask("resources/read", {"uri": "plumbbridge://guide"})["contents"][0]["text"]
    print("\n-> resources/read plumbbridge://guide")
    tools_section = guide.split("## Tools")[1].split("##")[0]
    print("<- " + "\n   ".join(line for line in tools_section.splitlines() if line.startswith("- ")))
    prompt = ask("prompts/get", {"name": "plan_call", "arguments": {"goal": "note that A-100 is low"}})
    print("\n-> prompts/get plan_call\n<- " + prompt["messages"][0]["content"]["text"].splitlines()[0])
    print("\n-> tools/list\n<- " + ", ".join(t["name"] for t in ask("tools/list")["tools"]))
    for name, arguments in (("create_note", {"body": {"text": "A-100 is low", "tags": ["stock"]}}),
                            ("list_notes", {"tag": "stock", "limit": 5}),
                            ("get_note", {"id": 99})):
        result = ask("tools/call", {"name": name, "arguments": arguments})
        print(f"\n-> tools/call {name} {json.dumps(arguments)}")
        print("<- " + ("[isError] " if result["isError"] else "") + result["content"][0]["text"].replace("\n", "\n   "))
finally:
    server.stdin.close()
    server.wait(timeout=10)
    api.shutdown()
