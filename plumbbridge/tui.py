"""`plumbbridge tui`: a full-screen terminal app over the same functions as the command line.

Load a description, browse its tools, try a call, run the MCP server and copy a client config.
Needs Textual (`pip install "plumbbridge[tui]"`); the rest of PlumbBridge stays standard-library only.
Every action calls the CLI's own code: openapi.load/build/select, server.check and Bridge.call,
`plumbbridge serve` as a subprocess, and the config functions of __main__.
"""
from __future__ import annotations

import argparse
import contextlib
import io
import json
import os
import re
import subprocess
import sys
import threading
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path
from typing import Any, Dict, List, Optional
from urllib.parse import urlsplit

from rich.text import Text
from textual import on, work
from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.css.query import NoMatches
from textual.screen import ModalScreen
from textual.theme import Theme
from textual.widgets import (
    Button,
    Footer,
    Input,
    Log,
    OptionList,
    Select,
    Static,
    TabbedContent,
    TabPane,
    TextArea,
)
from textual.widgets.option_list import Option

from . import __version__, style, updater
from .__main__ import _base_url, _client_config, _command_line, _headers, _setup_client
from .demo import SAMPLE, STOCK, SimulatedWarehouse
from .guide import TOPICS, print_all
from .openapi import READ_ONLY, Operation, SpecError, build, load, select
from .server import Bridge, _NoRedirect, check

MAX_SPEC_BYTES = 5_000_000
# Neutrals copied from plumbnote_common.design._NEUTRALS (0.2.x); accent and states come from style.TOKENS.
NEUTRALS = {
    "dark": {"background": "#0e0f12", "surface": "#17181d", "panel": "#1c1e24", "foreground": "#ecedf0"},
    "light": {"background": "#f6f7f9", "surface": "#ffffff", "panel": "#fafbfc", "foreground": "#15171c"},
}


def _themes() -> List[Theme]:
    themes = []
    for index, name in enumerate(("dark", "light")):
        tokens = {role: pair[index] for role, pair in style.TOKENS.items()}
        themes.append(Theme(name=f"plumbnote-{name}", dark=name == "dark", primary=tokens["accent"],
                            secondary=tokens["accent"], accent=tokens["accent"], success=tokens["success"],
                            warning=tokens["warning"], error=tokens["danger"], **NEUTRALS[name],
                            variables={"text-muted": tokens["muted"]}))
    return themes


def fetch(url: str) -> str:
    """Download a description into the state folder and return the local path, so serve and config can use it.

    https only (http only on this machine), no credentials in the URL, redirects refused, 5 MB at most.
    """
    parts = urlsplit(url)
    local = parts.hostname in ("127.0.0.1", "localhost", "::1")
    if parts.scheme != "https" and not (parts.scheme == "http" and local):
        raise SpecError("only https:// URLs are loaded (http:// only from this machine)")
    if parts.username is not None or parts.password is not None:
        raise SpecError("the URL must not contain user:password@")
    request = urllib.request.Request(url, headers={"Accept": "application/json", "User-Agent": f"plumbbridge/{__version__}"})
    try:
        with urllib.request.build_opener(_NoRedirect).open(request, timeout=15) as response:
            raw = response.read(MAX_SPEC_BYTES + 1)
    except urllib.error.HTTPError as exc:
        moved = " (redirects are not followed: use the final URL)" if 300 <= exc.code < 400 else ""
        raise SpecError(f"{parts.netloc} answered HTTP {exc.code}{moved}") from None
    except (OSError, ValueError) as exc:
        raise SpecError(f"cannot download from {parts.netloc}: {getattr(exc, 'reason', exc)}") from None
    if len(raw) > MAX_SPEC_BYTES:
        raise SpecError(f"the description is larger than {MAX_SPEC_BYTES // 1_000_000} MB")
    name = re.sub(r"[^A-Za-z0-9.-]+", "_", parts.netloc + parts.path).strip("_")[:100] or "openapi"
    path = updater.state_dir() / "specs" / (name if name.endswith(".json") else name + ".json")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(raw)
    return str(path)


def sample_value(name: str, schema: Any, samples: Dict[str, Any]) -> Any:
    """A value that fits schema: a known sample, the description's example, default or first enum value, else one by type."""
    schema = schema if isinstance(schema, dict) else {}
    if name in samples:
        return samples[name]
    for key in ("example", "default", "const"):
        if key in schema:
            return schema[key]
    for key in ("examples", "enum"):
        if isinstance(schema.get(key), list) and schema[key]:
            return schema[key][0]
    kinds = [k for k in (schema.get("type") if isinstance(schema.get("type"), list) else [schema.get("type")]) if k != "null"]
    kind = kinds[0] if kinds else ("object" if "properties" in schema else "string")
    if kind == "object":
        return skeleton(schema, samples)
    if kind == "array":
        return [sample_value(name, schema.get("items"), samples)] if schema.get("minItems") else []
    if kind in ("integer", "number"):
        return schema.get("minimum", 1) if isinstance(schema.get("minimum", 1), (int, float)) else 1
    if kind == "boolean":
        return False
    # never "": an empty path segment is refused before sending, and most APIs reject an empty string
    return FORMATS.get(schema.get("format"), name or "value")


FORMATS = {"date": "2026-01-31", "date-time": "2026-01-31T12:00:00Z", "email": "name@example.com",
           "uuid": "00000000-0000-4000-8000-000000000000", "uri": "https://example.com", "url": "https://example.com"}


def skeleton(schema: Dict[str, Any], samples: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """Starting arguments for a call: every required argument, filled with a value that fits its schema."""
    properties = schema.get("properties") or {}
    return {name: sample_value(name, properties.get(name), samples or {}) for name in schema.get("required") or []}


def guide_text() -> str:
    lines: List[str] = []
    for topic in TOPICS:
        print_all(topic, lines.append)  # any writer but print gets plain text
        lines.append("")
    return "\n".join(lines)


KEYS = ("Keys: ? this guide  ·  d light/dark  ·  e expose or hold back the highlighted tool  ·  "
        "ctrl+r dry run  ·  ctrl+s send  ·  q quit")


class GuideScreen(ModalScreen):
    """The `plumbbridge guide` walkthroughs; shown once on the first run, then with ?."""

    BINDINGS = [Binding("escape,question_mark,q", "dismiss", "Close")]

    def __init__(self, welcome: bool = False) -> None:
        super().__init__()
        self.welcome = welcome

    def compose(self) -> ComposeResult:
        intro = ("Welcome to PlumbBridge. It turns the operations in an OpenAPI description into tools an agent "
                 "can call. The bundled warehouse sample is loaded, with a simulated API on 127.0.0.1: try a call, "
                 "start the server, then copy a config from Connect.\n\n") if self.welcome else ""
        with Vertical(id="guide"):
            yield Static(Text("PlumbBridge guide", style="bold"), id="guide-title")
            with VerticalScroll():
                yield Static(Text(intro + KEYS + "\n\n" + guide_text()), id="guide-body")
            yield Button("Close (Esc)", id="guide-close", variant="primary")

    @on(Button.Pressed, "#guide-close")
    def close(self) -> None:
        self.dismiss()


class BridgeApp(App):
    TITLE = "PlumbBridge"
    CSS = """
    #title { height: 1; padding: 0 1; background: $panel; color: $primary; text-style: bold; }
    #source { height: auto; padding: 0 1; }
    #source Input { width: 1fr; }
    #spec { width: 2fr; }
    #message { height: auto; padding: 0 1; color: $text-muted; }
    #summary { height: 1; padding: 0 1; }
    #tools { width: 60; }
    #detail-scroll, #response-scroll { padding: 0 1; border: round $panel; }
    .bar { height: auto; }
    .bar > * { margin-right: 1; }
    #call-tool { width: 40; }
    #args { height: 8; }
    #request, #api { height: auto; padding: 0 1; }
    #server-status { padding: 1 1; width: 1fr; }
    GuideScreen { align: center middle; }
    #guide { width: 90%; height: 90%; border: round $primary; background: $surface; padding: 0 1; }
    #guide-title { color: $primary; padding: 1 0; }
    """
    BINDINGS = [
        Binding("question_mark", "guide", "Guide"),
        Binding("d", "toggle_dark", "Light/dark"),
        Binding("e", "toggle_tool", "Expose/hold back"),
        Binding("ctrl+r", "dry_run", "Dry run"),
        Binding("ctrl+s", "send", "Send"),
        Binding("q", "quit", "Quit"),
    ]

    def __init__(self, spec: Optional[str] = None, base_url: Optional[str] = None,
                 tools: Optional[List[str]] = None, header_env: Optional[List[str]] = None) -> None:
        super().__init__()
        self.initial = (spec or SAMPLE, base_url or "", " ".join(header_env or []), list(tools or []))
        self.path = ""
        self.spec: Dict[str, Any] = {}
        self.operations: List[Operation] = []
        self.skipped: List[str] = []
        self.names: List[str] = []  # the exposed operations, in description order
        self.simulated: Optional[ThreadingHTTPServer] = None
        self.server: Optional[subprocess.Popen] = None

    # layout --------------------------------------------------------------------------------------
    def compose(self) -> ComposeResult:
        spec, base, headers, _ = self.initial
        yield Static(f"◆ PlumbBridge {__version__}  ·  OpenAPI operations as agent tools", id="title")
        with Horizontal(id="source"):
            yield Input(spec, placeholder="OpenAPI JSON file or https:// URL", id="spec")
            yield Input(base, placeholder="Base URL (default: the description's server)", id="base")
            yield Input(headers, placeholder="HEADER=ENV_VARIABLE ...", id="headers")
            yield Button("Load", id="load", variant="primary")
        yield Static(id="summary")
        yield Static(id="message")
        with TabbedContent(id="tabs"):
            with TabPane("Tools", id="tab-tools"):
                with Horizontal():
                    yield OptionList(id="tools")
                    with VerticalScroll(id="detail-scroll"):
                        yield Static(id="detail")
            with TabPane("Try a call", id="tab-call"):
                with Horizontal(classes="bar"):
                    yield Select([], prompt="Tool", id="call-tool")
                    yield Button("Dry run", id="dry")
                    yield Button("Send", id="send", variant="warning")
                yield Static(id="api")
                yield TextArea("{}", id="args")
                yield Static(id="request")
                with VerticalScroll(id="response-scroll"):
                    yield Static(id="response")
            with TabPane("Server", id="tab-server"):
                with Horizontal(classes="bar"):
                    yield Button("Start server", id="start", variant="success")
                    yield Button("Stop", id="stop", variant="error", disabled=True)
                    yield Static("○ stopped", id="server-status")
                yield Log(id="server-log", highlight=False)
            with TabPane("Connect", id="tab-connect"):
                with VerticalScroll():
                    yield Static(id="connect")
        yield Footer()

    def on_mount(self) -> None:
        for theme in _themes():
            self.register_theme(theme)
        self.theme = "plumbnote-light" if style._theme() else "plumbnote-dark"
        self.load_source(self.initial[0], self.initial[3])
        self.query_one("#tools", OptionList).focus()  # not the file field, which would take ? d e q as text
        marker = updater.state_dir() / "tui-first-run"
        if not marker.exists():
            with contextlib.suppress(OSError):
                marker.parent.mkdir(parents=True, exist_ok=True)
                marker.write_text("shown\n", encoding="utf-8")
            self.push_screen(GuideScreen(welcome=True))

    def on_unmount(self) -> None:
        self.stop_server()
        if self.simulated:
            self.simulated.shutdown()
            self.simulated.server_close()

    def later(self, callback: Any, *args: Any) -> None:
        """call_from_thread that is quiet once the app has closed (a server or call can finish after that)."""
        with contextlib.suppress(RuntimeError):
            self.call_from_thread(callback, *args)

    def say(self, text: str, role: str = "muted") -> None:
        colour = {"muted": "", "danger": "bold red", "success": "green", "warning": "yellow"}[role]
        self.query_one("#message", Static).update(Text(text, style=colour))

    # loading --------------------------------------------------------------------------------------
    @on(Button.Pressed, "#load")
    @on(Input.Submitted, "#spec, #base, #headers")
    def reload(self) -> None:
        self.load_source(self.query_one("#spec", Input).value.strip() or SAMPLE)

    def load_source(self, source: str, tools: Optional[List[str]] = None) -> None:
        if re.match(r"^[a-z][a-z0-9+.-]*://", source, re.I):
            self.say(f"Downloading {source} ...")
            self.download(source)
        else:
            self.open_spec(source, tools)

    @work(thread=True, exclusive=True)
    def download(self, url: str) -> None:
        try:
            path = fetch(url)
        except SpecError as exc:
            self.later(self.say, str(exc), "danger")
            return
        self.later(self.open_spec, path)

    def open_spec(self, path: str, tools: Optional[List[str]] = None) -> None:
        try:
            spec = load(path)
            operations, skipped = build(spec)
            names = [op.name for op in select(operations, tools or [])]
        except SpecError as exc:
            self.say(str(exc), "danger")
            return
        self.path, self.spec, self.operations, self.skipped, self.names = path, spec, operations, skipped, names
        self.say(f"Loaded {Path(path).name}. Press ? for the guide.", "success")
        self.refresh_all()
        self.refresh_select(self.names[0] if self.names else None)

    def refresh_select(self, value: Optional[str] = None) -> None:
        """The tool picker of Try a call, marked exposed or held back; keeps the chosen tool."""
        picker = self.query_one("#call-tool", Select)
        value = value or (picker.value if isinstance(picker.value, str) else None)
        with picker.prevent(Select.Changed):
            picker.set_options((self._label(op), op.name) for op in self.operations)
            if value in {op.name for op in self.operations}:
                picker.value = value
        if value:
            self.pick_call(value)

    def exposed(self) -> List[Operation]:
        return [op for op in self.operations if op.name in self.names]

    def _label(self, op: Operation) -> str:
        return f"{'✓' if op.name in self.names else '○'} {op.name}"

    def refresh_all(self) -> None:
        tools = self.query_one("#tools", OptionList)
        highlighted = tools.highlighted
        tools.clear_options()
        for op in self.operations:
            shown = op.name in self.names
            row = Text.assemble(("✓ " if shown else "○ ", "green" if shown else "dim"), (op.name, "bold"),
                                (f"  {op.method.upper()} {op.path}", "dim"))
            tools.add_option(Option(row, id=op.name))
        for line in self.skipped:
            tools.add_option(Option(Text("✗ " + line, style="red"), disabled=True))
        if self.operations:
            tools.highlighted = min(highlighted or 0, len(self.operations) - 1)
        held = len(self.operations) - len(self.names)
        self.query_one("#summary", Static).update(Text.assemble(
            (Path(self.path).name, "bold"), f"  ·  {len(self.operations)} operations  ·  ",
            (f"{len(self.names)} exposed", "green"), "  ·  ", (f"{held} held back", "dim"),
            *(("  ·  ", (f"{len(self.skipped)} skipped", "red")) if self.skipped else ())))
        self.show_detail()
        self.show_connect()
        self.show_api()

    # tools ------------------------------------------------------------------------------------------
    def highlighted_op(self) -> Optional[Operation]:
        try:
            index = self.query_one("#tools", OptionList).highlighted
        except NoMatches:  # a highlight event that arrives while the app closes
            return None
        return self.operations[index] if index is not None and index < len(self.operations) else None

    @on(OptionList.OptionHighlighted, "#tools")
    def show_detail(self) -> None:
        op = self.highlighted_op()
        if op is None:
            for detail in self.query("#detail"):
                detail.update("No operations in this description.")
            return
        shown = op.name in self.names
        state = ("exposed: an agent gets this tool", "green") if shown else (
            "held back: press e to expose it" + (" (writes are opt-in, like --tool)" if op.method not in READ_ONLY else ""),
            "yellow")
        self.query_one("#detail", Static).update(Text.assemble(
            (op.signature(), "bold"), "\n", (f"{op.method.upper()} {op.path}", "dim"), "\n", state, "\n\n",
            op.description or "(no description)", "\n",
            *(("\nnote: " + note, "dim") for note in op.notes),
            ("\n\nInput schema\n", "bold"), json.dumps(op.input_schema, indent=2)))

    def action_toggle_tool(self) -> None:
        op = self.highlighted_op()
        if op is None or self.query_one("#tabs", TabbedContent).active != "tab-tools":
            return
        wanted = set(self.names) ^ {op.name}
        self.names = [o.name for o in self.operations if o.name in wanted]
        self.refresh_all()
        self.refresh_select()
        verb = "Exposed" if op.name in self.names else "Held back"
        self.say(f"{verb} {op.name}." + (" Restart the server to apply." if self.server else ""), "success")

    # base URL and credentials ---------------------------------------------------------------------------
    def is_sample(self) -> bool:
        return bool(self.path) and Path(self.path).resolve() == Path(SAMPLE).resolve()

    def show_api(self) -> None:
        """Say in Try a call where Send goes, and that the sample's simulated API is already running."""
        try:
            base = self.base_url()
        except SpecError as exc:
            line = (f"API: not set. {exc}", "yellow")
        else:
            line = (f"API: simulated warehouse at {base}, started by the app; nothing leaves this machine. "
                    f"Known SKUs: {', '.join(STOCK)}.", "green") if self.simulated and not \
                self.query_one("#base", Input).value.strip() else (f"API: {base}. Send makes a real request to it.", "")
        self.query_one("#api", Static).update(Text(*line))

    def base_url(self) -> str:
        """The API to call. The bundled sample has no server, so it gets the demo's simulated API on 127.0.0.1."""
        given = self.query_one("#base", Input).value.strip()
        if not given and self.is_sample():
            if self.simulated is None:
                self.simulated = ThreadingHTTPServer(("127.0.0.1", 0), SimulatedWarehouse)
                threading.Thread(target=self.simulated.serve_forever, daemon=True).start()
            return f"http://127.0.0.1:{self.simulated.server_port}"
        return _base_url(self.spec, given or None)

    def header_pairs(self) -> List[str]:
        pairs = self.query_one("#headers", Input).value.split()
        if pairs and not self.query_one("#base", Input).value.strip():
            raise SpecError("--header-env needs --base-url: credentials are only sent to a host you name "
                            "yourself, never to the description's servers entry")
        return pairs

    # try a call ------------------------------------------------------------------------------------------
    @on(Select.Changed, "#call-tool")
    def picked(self, event: Select.Changed) -> None:
        if isinstance(event.value, str):
            self.pick_call(event.value)

    def pick_call(self, name: str) -> None:
        op = next((o for o in self.operations if o.name == name), None)
        if op:
            # the bundled sample's simulated API knows only the demo's SKUs
            samples = {"sku": next(iter(STOCK))} if self.is_sample() else {}
            self.query_one("#args", TextArea).text = json.dumps(skeleton(op.input_schema, samples), indent=2)
            self.query_one("#request", Static).update(Text(f"{op.method.upper()} {op.path}  ·  {op.signature()}", style="dim"))

    def _call_input(self):
        value = self.query_one("#call-tool", Select).value
        op = next((o for o in self.operations if o.name == value), None)
        if op is None:
            raise SpecError("choose a tool first")
        try:
            arguments = json.loads(self.query_one("#args", TextArea).text or "{}")
        except ValueError as exc:
            raise SpecError(f"the arguments are not valid JSON ({exc})") from None
        if not isinstance(arguments, dict):
            raise SpecError("the arguments must be a JSON object")
        return op, arguments

    @on(Button.Pressed, "#dry")
    def action_dry_run(self) -> None:
        """Validate exactly as the server does before any request, and show what would be sent. Nothing is sent."""
        try:
            op, arguments = self._call_input()
            base = self.base_url()
        except SpecError as exc:
            self.say(str(exc), "danger")
            return
        problem = check(arguments, op.input_schema)
        verdict = (f"✗ would be rejected before any request was sent: {problem}", "red") if problem else (
            "✓ the arguments fit the input schema. Dry run: nothing was sent.", "green")
        self.query_one("#request", Static).update(Text.assemble(
            ("→ ", "bold"), (f"{op.method.upper()} {base}{op.path}", "bold"), "\n",
            json.dumps(arguments, indent=2), "\n", verdict))
        self.say("Dry run done.")

    @on(Button.Pressed, "#send")
    def action_send(self) -> None:
        try:
            op, arguments = self._call_input()
            if op.name not in self.names:
                raise SpecError(f"{op.name} is held back, so an agent could not call it either. Expose it in "
                                "Tools (e) first" + (": writes are opt-in." if op.method not in READ_ONLY else "."))
            bridge = Bridge(self.exposed(), self.base_url(), _headers(self.header_pairs()), 30.0, self.spec)
        except SpecError as exc:
            self.say(str(exc), "danger")
            return
        self.query_one("#request", Static).update(Text.assemble(
            ("→ tools/call ", "bold"), (op.name, "bold"), f"  {op.method.upper()} {bridge.base_url}{op.path}\n",
            json.dumps(arguments, indent=2)))
        self.query_one("#response", Static).update(Text("waiting for the API ...", style="dim"))
        self.send_call(bridge, op, arguments)

    @work(thread=True, exclusive=True, group="call")
    def send_call(self, bridge: Bridge, op: Operation, arguments: Dict[str, Any]) -> None:
        result = bridge.call(op, arguments)
        text = result["content"][0]["text"]
        shown = Text.assemble(("← isError\n" if result["isError"] else "← ", "red" if result["isError"] else "green"), text)
        self.later(self.query_one("#response", Static).update, shown)
        self.later(self.say, "The API answered." if not result["isError"] else "The call failed: see the response.",
                              "danger" if result["isError"] else "success")

    # server ------------------------------------------------------------------------------------------
    @on(Button.Pressed, "#start")
    def start_server(self) -> None:
        if self.server:
            return
        try:
            if not self.names:
                raise SpecError("no operations are exposed, so the agent would get no tools. Expose one in Tools (e)")
            command = [sys.executable, "-m", "plumbbridge", "serve", self.path, "--base-url", self.base_url()]
            for name in self.names:
                command += ["--tool", name]
            for pair in self.header_pairs():
                _headers([pair])  # the same checks serve makes, before starting it
                command += ["--header-env", pair]
        except SpecError as exc:
            self.say(str(exc), "danger")
            return
        log = self.query_one("#server-log", Log)
        log.write_line("$ " + _command_line(["plumbbridge", *command[3:]]))
        # the parent of the package, so `-m plumbbridge` works from a checkout as well as when installed
        self.server = subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                       cwd=str(Path(__file__).resolve().parent.parent),
                                       env=dict(os.environ, PLUMBBRIDGE_NO_UPDATE_CHECK="1", NO_COLOR="1"))
        self.query_one("#start", Button).disabled, self.query_one("#stop", Button).disabled = True, False
        self.set_status(f"● starting (pid {self.server.pid})", "yellow")
        self.watch_server(self.server)

    @work(thread=True, group="server")
    def watch_server(self, server: subprocess.Popen) -> None:
        """Speak to it as an agent does (initialize, tools/list), stream its log, report when it exits."""
        log = self.query_one("#server-log", Log)
        threading.Thread(target=lambda: [self.later(log.write_line, line.decode(errors="replace").rstrip())
                                         for line in server.stderr], daemon=True).start()

        def ask(ident: int, method: str, params: Dict[str, Any]) -> Optional[Dict[str, Any]]:
            message = {"jsonrpc": "2.0", "id": ident, "method": method, "params": params}
            self.later(log.write_line, f"→ {method}")
            server.stdin.write(json.dumps(message).encode() + b"\n")
            server.stdin.flush()
            line = server.stdout.readline()
            return json.loads(line) if line else None

        try:
            ask(1, "initialize", {"protocolVersion": "2025-06-18", "capabilities": {},
                                  "clientInfo": {"name": "plumbbridge-tui", "version": __version__}})
            listed = ask(2, "tools/list", {})
            if listed and "result" in listed:
                names = [tool["name"] for tool in listed["result"]["tools"]]
                self.later(log.write_line, "← tools: " + ", ".join(names))
                self.later(self.set_status, f"● running (pid {server.pid}) · answers tools/list with "
                                                       f"{len(names)} tools · stdio", "green")
        except (OSError, ValueError):
            pass  # it exited or closed its pipes: the exit code below says why
        code = server.wait()
        self.later(self.server_stopped, server, code)

    def set_status(self, text: str, colour: str) -> None:
        self.query_one("#server-status", Static).update(Text(text, style=colour))

    def server_stopped(self, server: subprocess.Popen, code: int) -> None:
        if self.server is server:
            self.server = None
        self.query_one("#start", Button).disabled, self.query_one("#stop", Button).disabled = False, True
        self.set_status(f"○ stopped (exit code {code})", "red" if code else "dim")
        self.query_one("#server-log", Log).write_line(f"server exited with code {code}")

    @on(Button.Pressed, "#stop")
    def stop_server(self) -> None:
        """Close its input, as an MCP client does when it ends the session; kill it if it does not stop."""
        server, self.server = self.server, None
        if server is None:
            return
        with contextlib.suppress(OSError):
            server.stdin.close()
        try:
            server.wait(timeout=5)
        except subprocess.TimeoutExpired:
            server.kill()

    # connect ------------------------------------------------------------------------------------------
    def show_connect(self) -> None:
        base = self.query_one("#base", Input).value.strip()
        default = [op.name for op in select(self.operations, [])]
        args = argparse.Namespace(spec=self.path, tool=[] if self.names == default else self.names,
                                  base_url=base or None, header_env=self.query_one("#headers", Input).value.split(),
                                  timeout=30.0, name=None)
        try:
            name, entry = _client_config(self.spec, args)
        except SpecError as exc:
            self.query_one("#connect", Static).update(Text(str(exc), style="red"))
            return
        snippets = []
        for client in ("claude-code", "codex", "vscode"):
            printed = io.StringIO()
            with contextlib.redirect_stdout(printed), contextlib.redirect_stderr(io.StringIO()):
                _setup_client(client, name, entry, True)
            snippets.append((client, printed.getvalue().strip()))
        try:
            _base_url(self.spec, base or None)
            warning = ""
        except SpecError as exc:
            warning = f"! Before this works for an agent: {exc}\n\n"
        command = _command_line(["plumbbridge", "config", self.path, *(["--base-url", base] if base else []),
                                 *[w for n in args.tool for w in ("--tool", n)],
                                 *[w for p in args.header_env for w in ("--header-env", p)], "--client", "claude-desktop"])
        parts: List[Any] = [(warning, "yellow"), ("mcpServers entry", "bold"),
                            " (Claude Desktop, Cursor, Gemini and most clients)\n",
                            json.dumps({"mcpServers": {name: entry}}, indent=2), "\n\n",
                            ("Write it into a client's config", "bold"), " (cursor and gemini work the same way)\n",
                            command, "\n"]
        for client, text in snippets:
            parts += ["\n", (client, "bold"), "\n", text, "\n"]
        parts.append(("\nSecret values are never read or written: fill in the env placeholders yourself.", "dim"))
        self.query_one("#connect", Static).update(Text.assemble(*parts))

    @on(Input.Changed, "#base, #headers")
    def inputs_changed(self) -> None:
        if self.operations:
            self.show_connect()
            self.show_api()

    # app ----------------------------------------------------------------------------------------------
    def action_guide(self) -> None:
        if not isinstance(self.screen, GuideScreen):
            self.push_screen(GuideScreen())

    def action_toggle_dark(self) -> None:
        self.theme = "plumbnote-light" if self.theme == "plumbnote-dark" else "plumbnote-dark"


def run(args: argparse.Namespace) -> int:
    BridgeApp(args.spec, args.base_url, args.tool, args.header_env).run()
    return 0
