"""`plumbbridge guide`: step-by-step walkthroughs in the terminal.

In a terminal it shows one step at a time (Enter: next, b: back, ?: keys, q: quit); piped or with
--all it prints every step. It is a command of its own, so it never writes to `serve`'s MCP stream.
"""
from __future__ import annotations

from typing import Callable, Dict, List, Tuple

# topic -> (title, [(step title, text)]). Every command shown here exists and is tested to run.
TOPICS: Dict[str, Tuple[str, List[Tuple[str, str]]]] = {
    "start": ("First run: see PlumbBridge work in a minute", [
        ("Run the demo",
         "  plumbbridge demo\n\nIt reads the bundled warehouse description, prints the tools an agent would get, starts\n"
         "the real MCP server and calls a tool over stdio. Only the warehouse API is simulated, on\n"
         "127.0.0.1: nothing leaves your machine."),
        ("Look at the tools of a description",
         "  plumbbridge tools openapi.json\n\nstdout is the tool JSON. stderr says, per operation, whether it is exposed, held back\n"
         "(write operations are opt-in) or skipped, and why. Exit 1 means some were skipped."),
        ("Check a description and keep a report",
         "  plumbbridge check openapi.json --format html --out report.html\n\nThe same findings as a report: "
         "--format markdown, json, junit or html."),
        ("Next", "  plumbbridge guide bridge     bridge your own API\n  plumbbridge guide connect    connect an agent"),
    ]),
    "bridge": ("Bridge your own API's OpenAPI description", [
        ("Get the description as JSON",
         "PlumbBridge reads OpenAPI 3.x JSON. Most APIs publish it (often at /openapi.json). Convert\n"
         "YAML to JSON first. Swagger 2.0 is not supported."),
        ("See what it yields",
         "  plumbbridge tools openapi.json\n\nEvery GET and HEAD operation is exposed by default. Skipped operations name the\n"
         "reason, for example a parameter name used twice or a required header parameter."),
        ("Choose the tools",
         "  plumbbridge tools openapi.json --tool lookup_stock --tool reserve_stock\n\nWith --tool you name exactly "
         "the operations an agent gets. Write operations (POST, PUT,\nPATCH, DELETE) are only exposed this way. "
         "Fewer tools is better: above 40, agents choose\nless accurately."),
        ("Set the API root and credentials",
         "  plumbbridge config openapi.json --base-url https://api.example.com \\\n"
         "      --header-env Authorization=API_AUTH\n\nThe header value is read from the environment variable "
         "when the server starts and is never\nshown to the agent. --header-env needs --base-url."),
        ("Check it in CI",
         "  plumbbridge check openapi.json --format junit --out plumbbridge.xml\n\nExit 1 when an operation is "
         "skipped. See docs/GITHUB_ACTION.md for the GitHub Action."),
    ]),
    "connect": ("Connect an agent (Claude, Cursor, VS Code, Codex, Gemini, OpenCode)", [
        ("Pick your client",
         "  plumbbridge config openapi.json --base-url https://api.example.com --client claude-desktop\n\n"
         "--client claude-desktop, cursor or gemini writes the entry into that client's config\n"
         "(other servers kept, a .bak copy first). Add --print to see it without writing."),
        ("Terminal agents",
         "  plumbbridge config openapi.json --base-url https://api.example.com --client claude-code\n\n"
         "claude-code, codex and opencode print the command to run; vscode prints a .vscode/mcp.json\n"
         "snippet. PlumbBridge never runs them for you."),
        ("Teach the agent",
         "  plumbbridge skill install\n\nInstalls a Claude Skill that tells Claude Code when and how to use PlumbBridge."),
        ("Restart and ask",
         "Restart the client. The server also offers the resource plumbbridge://guide and the prompts\n"
         "explore_api, plan_call and explain_error; clients without resources can call the tool\n"
         "plumbbridge_get_reference."),
    ]),
}
KEYS = "Enter: next   b: back   ?: these keys   q: quit"


def topics() -> str:
    width = max(map(len, TOPICS))
    return "\n".join(["Guided walkthroughs. Run one with: plumbbridge guide TOPIC", ""]
                     + [f"  {name.ljust(width)}  {title}" for name, (title, _) in TOPICS.items()])


def _step(topic: str, index: int) -> str:
    title, steps = TOPICS[topic]
    heading, text = steps[index]
    return f"\n[{index + 1}/{len(steps)}] {heading}\n\n{text}\n"


def print_all(topic: str, write: Callable[[str], None] = print) -> None:
    write(TOPICS[topic][0])
    for index in range(len(TOPICS[topic][1])):
        write(_step(topic, index))


def walk(topic: str, read: Callable[[str], str] = input, write: Callable[[str], None] = print) -> None:
    """One step at a time; read() returns the key line the user typed."""
    title, steps = TOPICS[topic]
    write(f"{title}\n({KEYS})")
    index = 0
    while True:
        write(_step(topic, index))
        while True:
            try:
                key = read("> ").strip().lower()
            except EOFError:
                return
            if key in ("?", "h", "help"):
                write(KEYS)
                continue
            break
        if key in ("q", "quit"):
            return
        if key in ("b", "back"):
            index = max(index - 1, 0)
        elif index == len(steps) - 1:
            write("Done. Other walkthroughs: plumbbridge guide")
            return
        else:
            index += 1
