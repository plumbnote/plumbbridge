"""A local MCP server (stdio) that answers tools/list and tools/call for the selected operations."""
from __future__ import annotations

import json
import sys
import urllib.error
import urllib.request
from typing import Any, BinaryIO, Dict, List, Optional
from urllib.parse import quote, urlencode, urlsplit

from . import __version__
from .openapi import BODY, Operation

PROTOCOL_VERSIONS = ("2025-06-18", "2025-03-26", "2024-11-05")  # newest first
MAX_RESPONSE_BYTES = 1_000_000
_TYPES = {"string": str, "integer": int, "number": (int, float), "boolean": bool, "array": list, "object": dict}


def check(value: Any, schema: Any, where: str = "arguments") -> Optional[str]:
    """Return why value does not fit schema, or None.

    shortcut: checks type, enum, required, properties, additionalProperties: false and items only;
    swap in a full JSON Schema validator when specs rely on formats, ranges or oneOf/anyOf.
    """
    if not isinstance(schema, dict):
        return None
    kind = schema.get("type")
    if isinstance(kind, str) and kind in _TYPES:
        is_bool_as_number = kind in ("integer", "number") and isinstance(value, bool)
        if not isinstance(value, _TYPES[kind]) or is_bool_as_number:
            return f"{where} must be of type {kind}"
    if "enum" in schema and value not in schema["enum"]:
        return f"{where} must be one of {json.dumps(schema['enum'])}"
    if isinstance(value, dict):
        properties = schema.get("properties") or {}
        for key in schema.get("required") or []:
            if key not in value:
                return f"{where} is missing required {key!r}"
        for key, item in value.items():
            if key in properties:
                problem = check(item, properties[key], f"{where}.{key}")
                if problem:
                    return problem
            elif schema.get("additionalProperties") is False:
                return f"{where} has unknown {key!r}"
    if isinstance(value, list):
        for index, item in enumerate(value):
            problem = check(item, schema.get("items"), f"{where}[{index}]")
            if problem:
                return problem
    return None


def _text(value: Any) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    return value if isinstance(value, str) else json.dumps(value)


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    # A redirect could carry injected credentials to another host, so it is reported, not followed.
    def redirect_request(self, *args: Any, **kwargs: Any) -> None:
        return None


class Bridge:
    def __init__(self, operations: List[Operation], base_url: str,
                 headers: Optional[Dict[str, str]] = None, timeout: float = 30.0) -> None:
        self.operations = {op.name: op for op in operations}
        self.base_url = base_url.rstrip("/")
        self.headers = headers or {}
        self.timeout = timeout
        self._opener = urllib.request.build_opener(_NoRedirect)

    def call(self, op: Operation, arguments: Dict[str, Any]) -> Dict[str, Any]:
        """Validate arguments, perform the HTTP request, return an MCP tool result."""
        problem = check(arguments, op.input_schema)
        path, query = op.path, []
        for name, value in arguments.items() if not problem else ():
            if op.locations.get(name) == "path":
                text = _text(value)
                # "", "." and ".." would address a different resource than the template says
                if text in ("", ".", ".."):
                    problem = f"arguments.{name} is not a usable path segment"
                path = path.replace("{%s}" % name, quote(text, safe=""))
            elif op.locations.get(name) == "query":
                query += [(name, _text(item)) for item in (value if isinstance(value, list) else [value])]
        if problem:
            return _result(f"Rejected before any request was sent: {problem}", True)

        url = self.base_url + path + ("?" + urlencode(query) if query else "")
        # A path from the description must never move the request, and the credentials, to another host.
        if urlsplit(url)[:2] != urlsplit(self.base_url)[:2]:
            return _result("Rejected before any request was sent: the operation's path leaves the base URL", True)
        headers = {"Accept": "application/json", "User-Agent": f"plumbbridge/{__version__}", **self.headers}
        data = None
        if BODY in arguments:
            data = json.dumps(arguments[BODY]).encode("utf-8")
            headers["Content-Type"] = "application/json"
        try:
            request = urllib.request.Request(url, data=data, headers=headers, method=op.method.upper())
            with self._opener.open(request, timeout=self.timeout) as response:
                return _result(_render(response.status, response.reason, response), False)
        except urllib.error.HTTPError as exc:
            return _result(_render(exc.code, exc.reason, exc), True)
        except OSError as exc:  # URLError and timeouts
            return _result(f"{op.method.upper()} {url} failed: {getattr(exc, 'reason', exc)}", True)
        except ValueError:
            # http.client quotes the offending header value in its message, so the text is not passed on
            return _result(f"{op.method.upper()} {url} failed: the request could not be built", True)

    def handle(self, message: Any) -> Optional[Dict[str, Any]]:
        """Answer one JSON-RPC message. Notifications get no answer."""
        if not isinstance(message, dict) or not isinstance(message.get("method"), str):
            return _error(None, -32600, "Invalid request")
        if "id" not in message:
            return None
        ident, method, params = message["id"], message["method"], message.get("params") or {}
        if not isinstance(params, dict):
            return _error(ident, -32602, "params must be an object")
        if method == "initialize":
            wanted = params.get("protocolVersion")
            version = wanted if wanted in PROTOCOL_VERSIONS else PROTOCOL_VERSIONS[0]
            return _ok(ident, {"protocolVersion": version, "capabilities": {"tools": {}},
                               "serverInfo": {"name": "plumbbridge", "version": __version__}})
        if method == "ping":
            return _ok(ident, {})
        if method == "tools/list":
            return _ok(ident, {"tools": [op.tool() for op in self.operations.values()]})
        if method == "tools/call":
            name = params.get("name")
            op = self.operations.get(name) if isinstance(name, str) else None
            arguments = params.get("arguments") or {}
            if op is None:
                return _error(ident, -32602, f"Unknown tool: {params.get('name')!r}")
            if not isinstance(arguments, dict):
                return _error(ident, -32602, "arguments must be an object")
            return _ok(ident, self.call(op, arguments))
        return _error(ident, -32601, f"Method not found: {method}")

    def serve(self, stdin: BinaryIO, stdout: BinaryIO) -> None:
        """Newline-delimited JSON-RPC until stdin closes. Nothing else is written to stdout."""
        for line in stdin:
            if not line.strip():
                continue
            try:
                response = self.handle(json.loads(line.decode("utf-8")))
            except ValueError:
                response = _error(None, -32700, "Parse error")
            except Exception as exc:  # one bad message or schema must not end the agent's session
                print(f"plumbbridge: internal error: {exc!r}", file=sys.stderr)
                response = _error(None, -32603, "Internal error")
            if response is not None:
                stdout.write(json.dumps(response).encode("ascii") + b"\n")
                stdout.flush()


def _render(status: int, reason: str, body: Any) -> str:
    raw = body.read(MAX_RESPONSE_BYTES + 1)
    text = raw[:MAX_RESPONSE_BYTES].decode("utf-8", errors="replace")
    if len(raw) > MAX_RESPONSE_BYTES:
        text += f"\n[response truncated at {MAX_RESPONSE_BYTES} bytes]"
    return f"HTTP {status} {reason}\n{text}"


def _result(text: str, is_error: bool) -> Dict[str, Any]:
    return {"content": [{"type": "text", "text": text}], "isError": is_error}


def _ok(ident: Any, result: Dict[str, Any]) -> Dict[str, Any]:
    return {"jsonrpc": "2.0", "id": ident, "result": result}


def _error(ident: Any, code: int, message: str) -> Dict[str, Any]:
    return {"jsonrpc": "2.0", "id": ident, "error": {"code": code, "message": message}}
