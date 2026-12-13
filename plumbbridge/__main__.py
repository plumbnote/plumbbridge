"""Command line: inspect the tools an OpenAPI description yields, then serve them over MCP."""
from __future__ import annotations

import argparse
import contextlib
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import traceback
from pathlib import Path
from typing import Dict, List, Optional
from urllib.parse import urlsplit

from . import __version__
from .openapi import Operation, SpecError, build, load, select
from . import updater
from .guide import TOPICS, print_all, walk
from .guide import topics as guide_topics
from .report import FORMATS, MANY_TOOLS, collect, render
from .server import Bridge


_TOKEN = re.compile(r"^[!#$%&'*+.^_`|~0-9A-Za-z-]+$")  # RFC 9110 header field name


def _base_url(spec: dict, override: Optional[str]) -> str:
    servers = spec.get("servers")
    first = servers[0] if isinstance(servers, list) and servers and isinstance(servers[0], dict) else {}
    described = str(first.get("url") or "")
    variables = first.get("variables")
    for name, variable in (variables.items() if isinstance(variables, dict) else ()):
        if isinstance(variable, dict) and "default" in variable:
            described = described.replace("{%s}" % name, str(variable["default"]))
    url = override or described
    if override and described.startswith("/") and urlsplit(override).path in ("", "/"):
        url = override.rstrip("/") + described  # host-only --base-url plus the description's relative server path
    parts = urlsplit(url)
    if parts.username is not None or parts.password is not None or parts.query or parts.fragment or "#" in url:
        # Never echoed: this is where a password or API key would be.
        raise SpecError("the base URL must not contain user:password@, a ?query or a #fragment: the URL is shown "
                        "in logs and tool results. Send credentials with --header-env instead")
    if parts.scheme not in ("http", "https") or not parts.netloc or "{" in url:
        shown = "the --base-url value" if override else repr(url) if url else "the description has no servers entry"
        hint = (f" The description's server is relative ({described}); pass --base-url with the host only "
                "and that path is added." if described.startswith("/") and not override else "")
        raise SpecError(f"no absolute http(s) server URL to call ({shown}).{hint} "
                        "Pass --base-url https://api.example.com")
    return url


def _headers(pairs: List[str], read: bool = True) -> Dict[str, str]:
    """--header-env pairs as headers. read=False (config) checks the pairs but never reads a secret."""
    headers = {}
    for pair in pairs:
        name, _, variable = pair.partition("=")
        if not name or not variable:
            raise SpecError(f"--header-env expects HEADER=ENV_VARIABLE, got {pair!r}")
        if not _TOKEN.match(name):
            raise SpecError(f"header name for {variable} is not a valid HTTP header name")
        if not read:
            continue
        if variable not in os.environ:
            raise SpecError(f"environment variable {variable} (for header {name}) is not set")
        # Secrets read from files in CI often end with one newline: that one is dropped.
        value = os.environ[variable]
        value = value[:-2] if value.endswith("\r\n") else value[:-1] if value.endswith("\n") else value
        # The messages below must never contain the value itself.
        if not value:
            raise SpecError(f"environment variable {variable} (for header {name}) is empty")
        if any(c in value for c in "\r\n\0"):
            raise SpecError(f"environment variable {variable} (for header {name}) contains a "
                            "line break or NUL character, which cannot be sent in an HTTP header")
        try:
            value.encode("latin-1")
        except UnicodeEncodeError:
            raise SpecError(f"environment variable {variable} (for header {name}) contains characters "
                            "that cannot be sent in an HTTP header (only Latin-1)") from None
        headers[name] = value
    return headers


def _report(exposed: List[Operation], operations: List[Operation], skipped: List[str]) -> None:
    for op in operations:
        state = "exposed    " if op in exposed else "not exposed"
        hint = "" if op in exposed else f"  (add --tool {op.name})"
        print(f"{state}  {op.method.upper()} {op.path} -> {op.signature()}{hint}", file=sys.stderr)
        for note in op.notes:
            print(f"               note: {note}", file=sys.stderr)
    for line in skipped:
        print(f"skipped      {line}", file=sys.stderr)
    if len(exposed) > MANY_TOOLS:
        print(f"warning: {len(exposed)} tools exposed. Agents choose less accurately among many tools; "
              "consider naming the ones you need with --tool", file=sys.stderr)


def _seconds(text: str) -> float:
    value = float(text)
    if not 0 < value < float("inf"):  # also refuses nan
        raise argparse.ArgumentTypeError("must be a finite number of seconds above 0")
    return value


EXAMPLES = {
    None: """examples:
  plumbbridge demo                                     see it work on a bundled sample, no setup
  plumbbridge tools openapi.json                       see which tools an agent would get
  plumbbridge tools openapi.json --tool create_order   expose exactly this one (writes are opt-in)
  plumbbridge config openapi.json --base-url https://api.example.com > mcp.json
                                                       print a ready-to-paste MCP client config
  plumbbridge config openapi.json --base-url https://api.example.com --client claude-desktop
                                                       add it to Claude Desktop (or cursor, gemini, ...)
  plumbbridge skill install                            teach Claude Code how to use PlumbBridge
  plumbbridge check openapi.json --format junit --out plumbbridge.xml
                                                       a report for CI (markdown, json, junit or html)
  plumbbridge guide                                    step-by-step walkthroughs
  plumbbridge serve openapi.json --base-url https://api.example.com --header-env Authorization=API_AUTH

exit codes: 0 success (serve: the client closed its input); 1 tools, check: some operations were skipped;
2 bad option or unreadable/invalid description; 3 I/O or unexpected error; 130 interrupted (Ctrl-C).""",
    "tools": """examples:
  plumbbridge tools openapi.json
  plumbbridge tools openapi.json --tool lookup_stock --tool reserve_stock

The JSON goes to stdout; the report (exposed, not exposed, skipped and why) goes to stderr.""",
    "serve": """examples:
  plumbbridge serve openapi.json
  plumbbridge serve openapi.json --base-url https://api.example.com --header-env Authorization=API_AUTH

Run by an MCP client, not by hand: it reads JSON-RPC on stdin. `plumbbridge config` prints the client entry.""",
    "config": """examples:
  plumbbridge config openapi.json
  plumbbridge config openapi.json --name warehouse --base-url https://api.example.com \\
      --header-env Authorization=WAREHOUSE_AUTH --tool lookup_stock

  plumbbridge config openapi.json --base-url https://api.example.com --client cursor
  plumbbridge config openapi.json --base-url https://api.example.com --client claude-code

Prints an "mcpServers" block, the format many MCP clients read, with absolute paths. It runs serve
with the Python that ran this command, so install plumbbridge into it first.
--client claude-desktop, cursor or gemini adds the entry to that client's config file (other servers
are kept, a .bak copy is made first); add --print to see the JSON without writing. --client
claude-code, codex or opencode prints the command to run; vscode prints a .vscode/mcp.json snippet.
Secret values are never read or written: fill in the "env" placeholders yourself.""",
    "check": """examples:
  plumbbridge check openapi.json
  plumbbridge check openapi.json --tool lookup_stock --format html --out report.html
  plumbbridge check openapi.json --format junit --out plumbbridge.xml

The report says which operations became tools, which are exposed, and which were skipped and why.
Exit 1 when an operation was skipped, 2 when the description cannot be read.""",
    "guide": """examples:
  plumbbridge guide              list the walkthroughs
  plumbbridge guide start        first run (one step at a time in a terminal)
  plumbbridge guide bridge --all print every step at once

In a terminal: Enter next step, b back, ? keys, q quit.""",
    "update-check": """examples:
  plumbbridge update-check       ask GitHub now whether a newer release exists
  plumbbridge update-check --off never check automatically (or set PLUMBBRIDGE_NO_UPDATE_CHECK=1)

Automatic checks run at most once a day in the background and only ever print to stderr.""",
    "skill": """examples:
  plumbbridge skill install      copy the Claude Skill to ~/.claude/skills/plumbbridge/SKILL.md
  plumbbridge skill path         print where the packaged SKILL.md is (zip its folder for Claude.ai)""",
}


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        prog="plumbbridge", description="OpenAPI operations as agent tools.", epilog=EXAMPLES[None],
        formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--version", action="version", version=f"plumbbridge {__version__}")
    parser.add_argument("--debug", action="store_true",
                        help="show a traceback for unexpected errors (or set PLUMB_DEBUG=1)")
    commands = parser.add_subparsers(dest="command", required=True)
    demo = "try it on a bundled sample against a simulated local API (no setup, nothing leaves this machine)"
    commands.add_parser("demo", help=demo, description=demo).add_argument(
        "--debug", action="store_true", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    for name, text in (("tools", "print the tool definitions as JSON, without calling anything"),
                       ("check", "report what a description yields as tools (markdown, json, junit or html)"),
                       ("serve", "serve the tools to an agent over MCP (stdio)"),
                       ("config", "print an MCP client config entry that runs serve with these options")):
        sub = commands.add_parser(name, help=text, description=text, epilog=EXAMPLES[name],
                                  formatter_class=argparse.RawDescriptionHelpFormatter)
        # --debug also works after the command; SUPPRESS keeps it from resetting a --debug given before it
        sub.add_argument("--debug", action="store_true", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
        sub.add_argument("spec", help="OpenAPI 3 description (JSON file)")
        sub.add_argument("--tool", action="append", default=[], metavar="NAME",
                         help="expose exactly this operation (repeatable). Default: every GET and HEAD operation")
        if name == "check":
            sub.add_argument("--format", choices=FORMATS, default="markdown", help="report format (default markdown)")
            sub.add_argument("--out", metavar="FILE", help="write the report to FILE instead of stdout")
        if name in ("tools", "check"):
            continue
        sub.add_argument("--base-url", help="API root to call. Default: the first server in the description. "
                                             "Required with --header-env")
        sub.add_argument("--header-env", action="append", default=[], metavar="HEADER=ENV_VARIABLE",
                         help="send HEADER with the value of ENV_VARIABLE on every request (repeatable)")
        sub.add_argument("--timeout", type=_seconds, default=30.0, help="seconds to wait for the API (default 30)")
        if name == "config":
            sub.add_argument("--name", help="server name in the config. Default: from the description's title")
            sub.add_argument("--client", choices=CLIENTS,
                             help="add the entry to this client's config (claude-desktop, cursor, gemini) or print "
                                  "its setup command or snippet (claude-code, codex, opencode, vscode)")
            sub.add_argument("--print", action="store_true", dest="print_only",
                             help="with --client: print what would be written, change nothing")
    text = "install or locate the Claude Skill that teaches an agent to use PlumbBridge"
    skill = commands.add_parser("skill", help=text, description=text, epilog=EXAMPLES["skill"],
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    skill.add_argument("--debug", action="store_true", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    skill.add_argument("action", choices=("install", "path"),
                       help="install: copy it to ~/.claude/skills/plumbbridge/; path: print the packaged file")
    text = "step-by-step walkthroughs: first run, bridging your API, connecting an agent"
    guide = commands.add_parser("guide", help=text, description=text, epilog=EXAMPLES["guide"],
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    guide.add_argument("topic", nargs="?", choices=sorted(TOPICS), help="the walkthrough to run")
    guide.add_argument("--all", action="store_true", help="print every step at once instead of one at a time")
    text = "check GitHub for a newer PlumbBridge release, or turn the automatic check on or off"
    update = commands.add_parser("update-check", help=text, description=text, epilog=EXAMPLES["update-check"],
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    switch = update.add_mutually_exclusive_group()
    switch.add_argument("--off", action="store_false", dest="on", default=None, help="turn the automatic check off")
    switch.add_argument("--on", action="store_true", dest="on", help="turn the automatic check back on")
    for sub in (guide, update):
        sub.add_argument("--debug", action="store_true", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    args = parser.parse_args(argv)  # a bad command line exits 2 here
    if args.command != "update-check":
        _update_notice()
    try:
        return _run(args)
    except SpecError as exc:  # the user's input: one line, never a traceback
        print(f"plumbbridge: error: {exc}", file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        return 130
    except BrokenPipeError:
        # the reader of stdout went away; point stdout at devnull so the exit flush does not fail again
        with contextlib.suppress(OSError):  # also io.UnsupportedOperation: stdout without a file descriptor
            os.dup2(os.open(os.devnull, os.O_WRONLY), sys.stdout.fileno())
        print("plumbbridge: error: the output was closed while writing", file=sys.stderr)
        return 3
    except Exception as exc:  # noqa: BLE001 - anything else is ours or the environment's, not the user's
        debug = args.debug or os.environ.get("PLUMB_DEBUG", "") not in ("", "0")
        if debug:
            traceback.print_exc()
        # only the type: a message could quote a header value; --debug shows the rest
        print(f"plumbbridge: error: unexpected {type(exc).__name__}"
              f"{'' if debug else ' (run with --debug or PLUMB_DEBUG=1 for details)'}", file=sys.stderr)
        return 3


def _update_notice() -> None:
    """The cached result on stderr (never stdout: serve's stdout is the MCP stream), and a background refresh."""
    if updater.disabled_reason():
        return
    line = updater.notice()
    if line:
        print(line, file=sys.stderr)
    updater.background()


def _update_check(on: Optional[bool]) -> int:
    if on is not None:
        if not updater.set_enabled(on):
            raise OSError(f"could not write {updater.state_dir() / 'settings.json'}")
        print(f"Automatic update check turned {'on' if on else 'off'}.")
        if on and updater.disabled_reason():
            print(f"It still will not run: {updater.disabled_reason()}.")
        return 0
    try:
        result = updater.check_now()
    except updater.UpdaterError as exc:
        print(f"plumbbridge: error: {exc}", file=sys.stderr)
        return 3
    if result["update_available"]:
        print(f"PlumbBridge {result['latest']} is available (you have {__version__}): {result['url']}")
        print("Update with: pipx upgrade plumbbridge  (or: python -m pip install -U plumbbridge)")
    elif result["latest"] is None:
        print(f"No PlumbBridge release is published yet (you have {__version__}).")
    else:
        print(f"PlumbBridge {__version__} is up to date (latest release {result['latest']}).")
    return 0


def _run(args: argparse.Namespace) -> int:
    if args.command == "guide":
        if not args.topic:
            print(guide_topics())
        elif args.all or not (sys.stdin.isatty() and sys.stdout.isatty()):
            print_all(args.topic)
        else:
            walk(args.topic)
        return 0
    if args.command == "update-check":
        return _update_check(args.on)
    if args.command == "demo":
        from .demo import main as demo
        return demo()
    if args.command == "skill":
        return _skill(args.action)
    spec = load(args.spec)
    operations, skipped = build(spec)
    exposed = select(operations, args.tool)
    if args.command == "check":
        text = render(collect(args.spec, spec, operations, exposed, skipped), args.format)
        if args.out:
            Path(args.out).parent.mkdir(parents=True, exist_ok=True)
            Path(args.out).write_text(text, encoding="utf-8")
            print(f"plumbbridge: {args.format} report written to {args.out}", file=sys.stderr)
        else:
            sys.stdout.write(text)
        return 1 if skipped else 0
    _report(exposed, operations, skipped)
    if args.command == "tools":
        print(json.dumps([op.tool() for op in exposed], indent=2))
        if skipped:  # the description has operations that could not become tools: a finding, exit 1
            print(f"plumbbridge: {len(skipped)} operation{'' if len(skipped) == 1 else 's'} skipped "
                  "(see the skipped lines above)", file=sys.stderr)
            return 1
        return 0
    if args.header_env and not args.base_url:
        # Decision: credentials never go to a host named only by the description, which may not be yours.
        raise SpecError("--header-env needs --base-url: credentials are only sent to a host you name "
                        "yourself, never to the description's servers entry")
    if not exposed:
        available = ", ".join(op.name for op in operations) or "none in this description"
        raise SpecError(f"no operations are exposed, so the agent would get no tools. "
                        f"Name one with --tool NAME (available: {available})")
    base_url = _base_url(spec, args.base_url)
    if args.command == "config":
        name, entry = _client_config(spec, args)
        if not args.client:
            print(json.dumps({"mcpServers": {name: entry}}, indent=2))
            return 0
        return _setup_client(args.client, name, entry, args.print_only)
    bridge = Bridge(exposed, base_url, _headers(args.header_env), args.timeout, spec)
    print(f"plumbbridge {__version__}: serving {len(exposed)} tool{'' if len(exposed) == 1 else 's'} for {bridge.base_url} on stdio",
          file=sys.stderr)
    bridge.serve(sys.stdin.buffer, sys.stdout.buffer)
    return 0  # the client closed its input: a normal stop


def _client_config(spec: dict, args: argparse.Namespace) -> dict:
    """The "mcpServers" entry that runs `serve` with the same options, for pasting into an MCP client."""
    _headers(args.header_env, read=False)  # checked like serve; the secret may not be set here
    serve = ["-m", "plumbbridge", "serve", os.path.abspath(args.spec)]
    for name in dict.fromkeys(args.tool):
        serve += ["--tool", name]
    if args.base_url:
        serve += ["--base-url", args.base_url]
    for pair in args.header_env:
        serve += ["--header-env", pair]
    if args.timeout != 30.0:
        serve += ["--timeout", str(args.timeout)]
    info = spec.get("info")
    title = str(info.get("title") or "") if isinstance(info, dict) else ""
    name = args.name or re.sub(r"[^a-z0-9]+", "-", title.lower()).strip("-") or "plumbbridge"
    # this Python, not a bare "plumbbridge": MCP clients often start servers without the shell's PATH
    entry: Dict[str, object] = {"command": sys.executable, "args": serve}
    if args.header_env:
        entry["env"] = {pair.partition("=")[2]: f"<value of the {pair.partition('=')[0]} header>"
                        for pair in args.header_env}
    return name, entry


CLIENTS = ("claude-desktop", "cursor", "gemini", "claude-code", "codex", "opencode", "vscode")
SKILL = Path(__file__).with_name("skill") / "SKILL.md"


def _client_file(client: str) -> Path:
    """The config file of a client that reads an "mcpServers" block."""
    if client == "cursor":
        return Path.home() / ".cursor" / "mcp.json"
    if client == "gemini":
        return Path.home() / ".gemini" / "settings.json"
    if sys.platform == "win32":
        return Path(os.environ.get("APPDATA") or Path.home() / "AppData" / "Roaming") / "Claude" / "claude_desktop_config.json"
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / "Claude" / "claude_desktop_config.json"
    return Path.home() / ".config" / "Claude" / "claude_desktop_config.json"


def _write(path: Path, text: str) -> None:
    """Write text atomically, keeping a .bak copy of a different earlier version; the same text is a no-op."""
    if path.exists():
        if path.read_text(encoding="utf-8") == text:
            return
        shutil.copyfile(path, path.with_name(path.name + ".bak"))
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_text(text, encoding="utf-8")
    os.replace(temporary, path)


def _merged(path: Path, name: str, entry: dict) -> str:
    """The client's config with this server added. Every other key and server is kept."""
    data: dict = {}
    if path.exists():
        text = path.read_text(encoding="utf-8")
        fix = "; fix or move it, then run this again. Nothing was changed"
        try:
            data = json.loads(text) if text.strip() else {}
        except ValueError:
            raise SpecError(f"{path} is not valid JSON{fix}") from None
        if not isinstance(data, dict) or not isinstance(data.get("mcpServers", {}), dict):
            raise SpecError(f'{path} has no JSON object at the top or its "mcpServers" is not an object{fix}')
    data.setdefault("mcpServers", {})[name] = entry
    return json.dumps(data, indent=2) + "\n"


def _command_line(words: List[str]) -> str:
    return subprocess.list2cmdline(words) if sys.platform == "win32" else shlex.join(words)


def _setup_client(client: str, name: str, entry: dict, print_only: bool) -> int:
    env = entry.get("env", {})
    command = [entry["command"], *entry["args"]]
    if client in ("claude-desktop", "cursor", "gemini"):
        path = _client_file(client)
        text = _merged(path, name, entry)
        if print_only:
            print(text, end="")
            print(f"plumbbridge: --print: nothing was written to {path}", file=sys.stderr)
            return 0
        _write(path, text)
        print(f'Added "{name}" to {path}')
        if env:
            print(f"Fill in the env value{'s' if len(env) > 1 else ''} ({', '.join(env)}) in that file; "
                  "PlumbBridge never writes a secret.")
        label = {"claude-desktop": "Claude Desktop", "cursor": "Cursor", "gemini": "Gemini CLI"}[client]
        print(f"Restart {label} to load it.")
        return 0
    if client == "vscode":
        server = {"type": "stdio", "command": entry["command"], "args": entry["args"]}
        if env:
            server["env"] = env
        print(json.dumps({"servers": {name: server}}, indent=2))
        print("Put this in .vscode/mcp.json in your workspace" + (" and fill in the env values." if env else "."),
              file=sys.stderr)
        return 0
    flags = [f"{variable}={value}" for variable, value in env.items()]
    if client == "claude-code":
        words = ["claude", "mcp", "add", "--scope", "user", *[w for f in flags for w in ("--env", f)], name, "--", *command]
    elif client == "codex":
        words = ["codex", "mcp", "add", name, *[w for f in flags for w in ("--env", f)], "--", *command]
    else:  # opencode: its add command takes no env values
        words = ["opencode", "mcp", "add", name, "--", *command]
    print(_command_line(words))
    if env:
        what = "Replace the placeholders: the --env values in this command." if client != "opencode" else \
            f"OpenCode's mcp add takes no env values: set {', '.join(env)} under \"environment\" in opencode.json (see the README)."
        print(f"{what} PlumbBridge never writes a secret.", file=sys.stderr)
    print("Run this command yourself; PlumbBridge does not run it.", file=sys.stderr)
    return 0


def _skill(action: str) -> int:
    if action == "path":
        print(SKILL)
        return 0
    target = Path.home() / ".claude" / "skills" / "plumbbridge" / "SKILL.md"
    _write(target, SKILL.read_text(encoding="utf-8"))
    print(f"Installed the PlumbBridge skill to {target}")
    print("Claude Code loads it in new sessions. For Claude.ai or Claude Desktop, zip the folder of "
          "`plumbbridge skill path` and upload it under Settings > Capabilities > Skills.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
