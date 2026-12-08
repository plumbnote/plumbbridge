"""Command line: inspect the tools an OpenAPI description yields, then serve them over MCP."""
from __future__ import annotations

import argparse
import json
import os
import sys
from typing import Dict, List, Optional
from urllib.parse import urlsplit

from . import __version__
from .openapi import Operation, SpecError, build, load, select
from .server import Bridge


def _base_url(spec: dict, override: Optional[str]) -> str:
    servers = spec.get("servers") or [{}]
    url = override or (servers[0].get("url") if isinstance(servers[0], dict) else None) or ""
    parts = urlsplit(url)
    if parts.scheme not in ("http", "https") or not parts.netloc or "{" in url:
        raise SpecError(f"no absolute http(s) server URL to call ({url!r}). Pass --base-url https://api.example.com")
    return url


def _headers(pairs: List[str]) -> Dict[str, str]:
    headers = {}
    for pair in pairs:
        name, _, variable = pair.partition("=")
        if not name or not variable:
            raise SpecError(f"--header-env expects HEADER=ENV_VARIABLE, got {pair!r}")
        if not os.environ.get(variable):
            raise SpecError(f"environment variable {variable} (for header {name}) is not set")
        # Secrets read from files in CI often end with one newline: that one is dropped.
        value = os.environ[variable]
        value = value[:-2] if value.endswith("\r\n") else value[:-1] if value.endswith("\n") else value
        # The messages below must never contain the value itself.
        if any(c in name for c in "\r\n\0: "):
            raise SpecError(f"header name for {variable} contains a space, colon or control character")
        if not value or any(c in value for c in "\r\n\0"):
            raise SpecError(f"environment variable {variable} (for header {name}) is empty or contains a "
                            "line break or NUL character, which cannot be sent in an HTTP header")
        headers[name] = value
    return headers


def _report(exposed: List[Operation], operations: List[Operation], skipped: List[str]) -> None:
    for op in operations:
        state = "exposed    " if op in exposed else "not exposed"
        hint = "" if op in exposed else f"  (add --tool {op.name})"
        print(f"{state}  {op.method.upper()} {op.path} -> {op.name}{hint}", file=sys.stderr)
    for line in skipped:
        print(f"skipped      {line}", file=sys.stderr)


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(prog="plumbbridge", description="OpenAPI operations as agent tools.")
    parser.add_argument("--version", action="version", version=f"plumbbridge {__version__}")
    commands = parser.add_subparsers(dest="command", required=True)
    for name, text in (("tools", "print the tool definitions as JSON, without calling anything"),
                       ("serve", "serve the tools to an agent over MCP (stdio)")):
        sub = commands.add_parser(name, help=text, description=text)
        sub.add_argument("spec", help="OpenAPI 3 description (JSON file)")
        sub.add_argument("--tool", action="append", default=[], metavar="NAME",
                         help="expose exactly this operation (repeatable). Default: every GET and HEAD operation")
    sub.add_argument("--base-url", help="API root to call. Default: the first server in the description")
    sub.add_argument("--header-env", action="append", default=[], metavar="HEADER=ENV_VARIABLE",
                     help="send HEADER with the value of ENV_VARIABLE on every request (repeatable)")
    sub.add_argument("--timeout", type=float, default=30.0, help="seconds to wait for the API (default 30)")
    args = parser.parse_args(argv)

    try:
        spec = load(args.spec)
        operations, skipped = build(spec)
        exposed = select(operations, args.tool)
        _report(exposed, operations, skipped)
        if args.command == "tools":
            print(json.dumps([op.tool() for op in exposed], indent=2))
            return 0
        bridge = Bridge(exposed, _base_url(spec, args.base_url), _headers(args.header_env), args.timeout)
    except SpecError as exc:
        print(f"plumbbridge: error: {exc}", file=sys.stderr)
        return 2
    print(f"plumbbridge {__version__}: serving {len(exposed)} tool(s) for {bridge.base_url} on stdio",
          file=sys.stderr)
    bridge.serve(sys.stdin.buffer, sys.stdout.buffer)
    return 0


if __name__ == "__main__":
    sys.exit(main())
