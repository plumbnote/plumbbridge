"""`plumbbridge guide`: step-by-step walkthroughs in the terminal.

In a terminal it shows one step at a time (Enter: next, b: back, ?: keys, q: quit); piped or with
--all it prints every step. It is a command of its own, so it never writes to `serve`'s MCP stream.
"""
from __future__ import annotations

import re
from typing import Callable, Dict, List, Optional, Tuple

from .style import Style, out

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
         "--format text (the terminal default), markdown, json, junit or html."),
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


def _look(write: Callable[[str], None]) -> Style:
    """Colour only when writing to the terminal's stdout; tests and other writers get plain text."""
    return out() if write is print else Style.plain()


def topics(look: Optional[Style] = None) -> str:
    look = look or Style.plain()
    width = max(map(len, TOPICS))
    return "\n".join([look.heading("Guided walkthroughs"),
                      f"Run one with: {look.command('plumbbridge guide TOPIC')}", ""]
                     + [f"  {look.paint(name.ljust(width), 'accent', bold=True)}  {title}"
                        for name, (title, _) in TOPICS.items()])


def _text(text: str, look: Style) -> str:
    """Commands in the accent colour, a trailing comment muted."""
    lines = []
    for line in text.split("\n"):
        command = re.match(r"^(  )(plumbbridge \S.*?|      \S.*?)(\s{2,}\S.*)?$", line)
        if command and (command.group(2).startswith("plumbbridge") or (lines and "\\" in lines[-1])):
            line = command.group(1) + look.command(command.group(2)) + look.paint(command.group(3) or "", "muted")
        lines.append(line)
    return "\n".join(lines)


def _title(text: str, look: Style) -> str:
    return text if not look.color else f"{look.heading(text)}\n{look.rule(len(text))}"


def _step(topic: str, index: int, look: Optional[Style] = None) -> str:
    look = look or Style.plain()
    title, steps = TOPICS[topic]
    heading, text = steps[index]
    counter = f"[{index + 1}/{len(steps)}]"
    if look.color:
        counter = look.paint(f"Step {index + 1} of {len(steps)}" + (" ·" if look.unicode else " |"), "muted")
    return f"\n{counter} {look.bold(heading)}\n\n{_text(text, look)}\n"


def _keys(look: Style) -> str:
    if not look.color:
        return KEYS
    sep = look.paint(" · " if look.unicode else " | ", "muted")
    return sep.join(f"{look.bold(k)} {look.paint(v, 'muted')}"
                    for k, v in (("Enter", "next"), ("b", "back"), ("?", "these keys"), ("q", "quit")))


def print_all(topic: str, write: Callable[[str], None] = print) -> None:
    look = _look(write)
    write(_title(TOPICS[topic][0], look))
    for index in range(len(TOPICS[topic][1])):
        write(_step(topic, index, look))


def walk(topic: str, read: Callable[[str], str] = input, write: Callable[[str], None] = print) -> None:
    """One step at a time; read() returns the key line the user typed."""
    look = _look(write)
    title, steps = TOPICS[topic]
    write(f"{_title(title, look)}\n" + (_keys(look) if look.color else f"({KEYS})"))
    index = 0
    while True:
        write(_step(topic, index, look))
        while True:
            try:
                key = read(look.paint("> ", "accent", bold=True)).strip().lower()
            except EOFError:
                return
            if key in ("?", "h", "help"):
                write(_keys(look))
                continue
            break
        if key in ("q", "quit"):
            return
        if key in ("b", "back"):
            index = max(index - 1, 0)
        elif index == len(steps) - 1:
            done = "Done. Other walkthroughs: plumbbridge guide"
            write(f"{look.paint(look.symbol('ok') + ' Done.', 'success', bold=True)} Other walkthroughs: "
                  f"{look.command('plumbbridge guide')}" if look.color else done)
            return
        else:
            index += 1
