"""Command line: inspect the tools an OpenAPI description yields, then serve them over MCP."""
from __future__ import annotations

import argparse
import contextlib
import json
import os
import re
import sys
import traceback
from typing import Dict, List, Optional
from urllib.parse import urlsplit

from . import __version__
from .openapi import Operation, SpecError, build, load, select
from .server import Bridge


MANY_TOOLS = 40  # above this, agents choose tools less accurately and the definitions cost many tokens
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


def _signature(op: Operation) -> str:
    """lookup_stock(sku, warehouse?): the arguments an agent passes, optional ones marked with ?"""
    required = op.input_schema.get("required", [])
    return f"{op.name}({', '.join(n if n in required else n + '?' for n in op.input_schema.get('properties', {}))})"


def _report(exposed: List[Operation], operations: List[Operation], skipped: List[str]) -> None:
    for op in operations:
        state = "exposed    " if op in exposed else "not exposed"
        hint = "" if op in exposed else f"  (add --tool {op.name})"
        print(f"{state}  {op.method.upper()} {op.path} -> {_signature(op)}{hint}", file=sys.stderr)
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
  plumbbridge serve openapi.json --base-url https://api.example.com --header-env Authorization=API_AUTH

exit codes: 0 success (serve: the client closed its input); 1 tools: some operations were skipped;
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

Prints an "mcpServers" block, the format many MCP clients read, with absolute paths. It runs serve
with the Python that ran this command, so install plumbbridge into it first.
Secret values are never read: fill in the "env" placeholders yourself.""",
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
                       ("serve", "serve the tools to an agent over MCP (stdio)"),
                       ("config", "print an MCP client config entry that runs serve with these options")):
        sub = commands.add_parser(name, help=text, description=text, epilog=EXAMPLES[name],
                                  formatter_class=argparse.RawDescriptionHelpFormatter)
        # --debug also works after the command; SUPPRESS keeps it from resetting a --debug given before it
        sub.add_argument("--debug", action="store_true", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
        sub.add_argument("spec", help="OpenAPI 3 description (JSON file)")
        sub.add_argument("--tool", action="append", default=[], metavar="NAME",
                         help="expose exactly this operation (repeatable). Default: every GET and HEAD operation")
        if name == "tools":
            continue
        sub.add_argument("--base-url", help="API root to call. Default: the first server in the description. "
                                             "Required with --header-env")
        sub.add_argument("--header-env", action="append", default=[], metavar="HEADER=ENV_VARIABLE",
                         help="send HEADER with the value of ENV_VARIABLE on every request (repeatable)")
        sub.add_argument("--timeout", type=_seconds, default=30.0, help="seconds to wait for the API (default 30)")
        if name == "config":
            sub.add_argument("--name", help="server name in the config. Default: from the description's title")
    args = parser.parse_args(argv)  # a bad command line exits 2 here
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


def _run(args: argparse.Namespace) -> int:
    if args.command == "demo":
        from .demo import main as demo
        return demo()
    spec = load(args.spec)
    operations, skipped = build(spec)
    exposed = select(operations, args.tool)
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
        print(json.dumps(_client_config(spec, args), indent=2))
        return 0
    bridge = Bridge(exposed, base_url, _headers(args.header_env), args.timeout)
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
    return {"mcpServers": {name: entry}}


if __name__ == "__main__":
    sys.exit(main())
