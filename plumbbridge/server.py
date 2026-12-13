"""A local MCP server (stdio): tools/list and tools/call for the selected operations, plus reference
resources and prompts (and a read-only reference tool for clients that only support tools)."""
from __future__ import annotations

import http.client
import json
import sys
import threading
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any, BinaryIO, Dict, List, Optional, Tuple
from urllib.parse import quote, urlsplit

from . import __version__
from .openapi import BODY, Operation, _types

PROTOCOL_VERSIONS = ("2025-11-25", "2025-06-18", "2025-03-26", "2024-11-05")  # newest first
MAX_RESPONSE_BYTES = 1_000_000
MAX_LINE_BYTES = 10_000_000  # one JSON-RPC message; a larger line is refused, not read into memory
WORKERS = 4  # tools/call requests in flight at once; ping and the rest are answered meanwhile
MAX_PENDING = 16  # tool calls running or queued; beyond this a call is refused, so memory and shutdown stay bounded
_TYPES = {"string": str, "integer": int, "number": (int, float), "boolean": bool, "array": list, "object": dict,
          "null": type(None)}
_TEXT_TYPES = ("application/json", "application/xml", "application/javascript", "application/x-www-form-urlencoded",
               "application/yaml", "application/x-yaml")


def check(value: Any, schema: Any, where: str = "arguments") -> Optional[str]:
    """Return why value does not fit schema, or None.

    shortcut: checks type, enum, required, properties, additionalProperties: false and items only;
    swap in a full JSON Schema validator when specs rely on formats, ranges or oneOf/anyOf.
    """
    if not isinstance(schema, dict):
        return None
    kind = schema.get("type")
    kinds = [k for k in (kind if isinstance(kind, list) else [kind]) if k in _TYPES]
    if kinds and not any(_fits(value, k) for k in kinds):
        return f"{where} must be of type {' or '.join(kinds)}"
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


def _fits(value: Any, kind: str) -> bool:
    if isinstance(value, bool):
        return kind == "boolean"
    if kind == "integer":  # JSON Schema: 1.0 is an integer
        return isinstance(value, int) or (isinstance(value, float) and value.is_integer())
    return isinstance(value, _TYPES[kind])


def _ints(value: Any, schema: Any) -> Any:
    """value with integral floats turned into ints where schema says integer: check() accepts 1.0, strict APIs do not."""
    if not isinstance(schema, dict):
        return value
    if isinstance(value, float) and value.is_integer() and "integer" in _types(schema) and "number" not in _types(schema):
        return int(value)
    if isinstance(value, dict):
        properties = schema.get("properties") or {}
        return {k: _ints(v, properties.get(k)) for k, v in value.items()}
    if isinstance(value, list):
        return [_ints(v, schema.get("items")) for v in value]
    return value


def _text(value: Any) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return value if isinstance(value, str) else json.dumps(value)


def _query(name: str, value: Any, explode: bool) -> Optional[List[Tuple[str, str]]]:
    """OpenAPI form style: name=a&name=b, or name=a,b without explode; objects as k=v pairs. None: not representable."""
    if isinstance(value, dict):
        pairs = [(k, v) for k, v in value.items() if v is not None]  # null: the key is left out
        if any(isinstance(v, (dict, list)) for _, v in pairs):
            return None
        if explode:
            return [(str(k), _text(v)) for k, v in pairs]
        return [(name, ",".join(quote(_text(x), safe="") for kv in pairs for x in kv))]
    if isinstance(value, list):
        if any(isinstance(v, (dict, list)) or v is None for v in value):
            return None
        if explode:
            return [(name, _text(v)) for v in value]
        return [(name, ",".join(quote(_text(v), safe="") for v in value))]
    return [(name, _text(value))]


REFERENCE_TOOL = "plumbbridge_get_reference"
INSTRUCTIONS = ("The tools of this server are operations of one HTTP API, bridged by PlumbBridge from its OpenAPI "
                "description: each call sends one real request to {base}. Read the resource plumbbridge://guide "
                "(or call plumbbridge_get_reference with topic \"guide\" if resources are unavailable) for what each tool "
                "does and how results and errors look; plumbbridge://spec is the description itself. Tools whose "
                "readOnlyHint is false change data: call one only when the user asked for that change.")
GUIDE = """# Using the tools of {title}

These tools were made by PlumbBridge from the API's OpenAPI description. Each tool is one operation;
calling it sends one HTTP request to {base} and returns the response.

## Tools

{tools}

Signatures list the arguments; `?` marks an optional one. `body` is the JSON request body.

## Arguments

Pass arguments as one JSON object that matches the tool's inputSchema. Path and query parameters
are top-level arguments; a JSON request body goes in `body`. Unknown arguments, a wrong type or a
value outside an enum are refused before any request is sent.

## Results

A result starts with `HTTP <status> <reason>`, then the Content-Type, Location and Retry-After
headers when present, then the response body as text (cut at 1 MB). A non-text body is summarised
as `[<n> bytes of <type>]`.

## Errors

- `Rejected before any request was sent: ...`: the arguments do not fit the schema. Fix the named
  argument and call again; nothing reached the API.
- `HTTP 4xx` or `HTTP 5xx` with isError: the API answered with an error. Read the body.
- `... failed: ...`: the API could not be reached or did not answer within the timeout.
- Redirects are reported, never followed.

## Safety

Tools with readOnlyHint false (POST, PUT, PATCH, DELETE) change data on a real system. Call one only
when the user asked for that exact change. Credentials are added by PlumbBridge and never shown.
"""
PROMPTS = {
    "explore_api": ("Summarise what this API lets you do with the bridged tools.", [],
                    "Read the resource plumbbridge://guide (or call plumbbridge_get_reference with topic \"guide\"). "
                    "Then summarise, grouped by resource, what each tool of this API does, which ones only read and "
                    "which ones change data, and which arguments each needs. Do not call any tool yet."),
    "plan_call": ("Plan the tool calls that reach a goal, before making any.", [("goal", "What the user wants done")],
                  "Goal: {goal}\n\nUsing the tools of this API (see plumbbridge://guide), plan the calls that reach "
                  "this goal: which tool, with which arguments, in which order, and what you need to know first. Use "
                  "read-only tools to look things up. List any call that changes data separately and ask the user "
                  "before making it."),
    "explain_error": ("Explain a PlumbBridge tool error and how to fix the call.", [("error", "The tool result text")],
                      "A call to a tool bridged by PlumbBridge returned:\n\n{error}\n\nUsing the Errors section of "
                      "plumbbridge://guide, explain in plain words what went wrong (the arguments, the API, or the "
                      "network) and how to change the call so it succeeds. Do not retry a call that changes data "
                      "without the user's go-ahead."),
}


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    # A redirect could carry injected credentials to another host, so it is reported, not followed.
    def redirect_request(self, *args: Any, **kwargs: Any) -> None:
        return None


class Bridge:
    def __init__(self, operations: List[Operation], base_url: str,
                 headers: Optional[Dict[str, str]] = None, timeout: float = 30.0,
                 spec: Optional[Dict[str, Any]] = None) -> None:
        self.operations = {op.name: op for op in operations}
        self.base_url = base_url.rstrip("/")
        self.headers = headers or {}
        self.timeout = timeout
        self.spec = spec  # the bridged description, served as plumbbridge://spec
        self.initialized = False
        self._opener = urllib.request.build_opener(_NoRedirect)

    def _resources(self) -> List[Dict[str, str]]:
        found = [{"uri": "plumbbridge://guide", "name": "guide", "mimeType": "text/markdown",
                  "description": "How the bridged tools work: each tool, its arguments, results and errors"},
                 {"uri": "plumbbridge://examples/warehouse", "name": "example-warehouse", "mimeType": "application/json",
                  "description": "PlumbBridge's bundled example OpenAPI description (a warehouse API)"}]
        if self.spec is not None:
            found.insert(1, {"uri": "plumbbridge://spec", "name": "spec", "mimeType": "application/json",
                             "description": "The OpenAPI description these tools were made from"})
        return found

    def reference(self, uri: str) -> Optional[str]:
        """The text of a plumbbridge:// resource, or None. Also behind the reference tool."""
        if uri == "plumbbridge://guide":
            info = (self.spec or {}).get("info")
            title = str(info.get("title") or "") if isinstance(info, dict) else ""
            tools = "\n".join(f"- `{op.signature()}`: {op.method.upper()} {op.path}"
                              f"{'' if op.method in ('get', 'head') else ' (changes data)'}. {op.title}".rstrip(". ") + "."
                              for op in self.operations.values()) or "- none exposed"
            return GUIDE.format(title=title or "this API", base=self.base_url, tools=tools)
        if uri == "plumbbridge://spec" and self.spec is not None:
            return json.dumps(self.spec, indent=2)
        if uri == "plumbbridge://examples/warehouse":
            return Path(__file__).with_name("warehouse.json").read_text(encoding="utf-8")
        return None

    def _tools(self) -> List[Dict[str, Any]]:
        tools = [op.tool() for op in self.operations.values()]
        if REFERENCE_TOOL not in self.operations:  # an API operation of that name wins
            tools.append({"name": REFERENCE_TOOL, "title": "PlumbBridge reference",
                          "description": "Read PlumbBridge reference text: the guide to these tools, the OpenAPI "
                                         "description they come from, or the bundled example. Same content as the "
                                         "plumbbridge:// resources, for clients that only support tools. Sends no request.",
                          "inputSchema": {"type": "object", "properties": {"topic": {"type": "string", "enum": [
                              "guide", "spec", "example"]}}, "required": ["topic"], "additionalProperties": False},
                          "annotations": {"title": "PlumbBridge reference", "readOnlyHint": True,
                                          "destructiveHint": False, "idempotentHint": True, "openWorldHint": False}})
        return tools

    def _prompt(self, ident: Any, params: Dict[str, Any]) -> Dict[str, Any]:
        name, arguments = params.get("name"), params.get("arguments") or {}
        if not isinstance(name, str) or name not in PROMPTS:
            return _error(ident, -32602, f"Unknown prompt: {name!r}")
        description, wanted, text = PROMPTS[name]
        if not isinstance(arguments, dict):
            return _error(ident, -32602, "arguments must be an object")
        missing = [a for a, _ in wanted if not isinstance(arguments.get(a), str) or not arguments[a].strip()]
        if missing:
            return _error(ident, -32602, f"Missing required argument: {missing[0]}")
        text = text.format(**{a: arguments[a] for a, _ in wanted})
        return _ok(ident, {"description": description,
                           "messages": [{"role": "user", "content": {"type": "text", "text": text}}]})

    def call(self, op: Operation, arguments: Dict[str, Any]) -> Dict[str, Any]:
        """Validate arguments, perform the HTTP request, return an MCP tool result."""
        problem = check(arguments, op.input_schema)
        path, query = op.path, []
        for name, value in arguments.items() if not problem else ():
            if op.locations.get(name) == "path":
                text = "" if value is None or isinstance(value, (dict, list)) else _text(value)
                # "", "." and ".." would address a different resource than the template says
                if text in ("", ".", ".."):
                    problem = f"arguments.{name} is not a usable path segment"
                path = path.replace("{%s}" % name, quote(text, safe=""))
            elif op.locations.get(name) == "query" and value is not None:  # null: the parameter is left out
                pairs = _query(name, value, name not in op.unexploded)
                # an exploded object's keys become query names: one must not stand in for another parameter
                exploded_object = isinstance(value, dict) and name not in op.unexploded
                clash = [k for k in value if k != name and k in op.locations] if exploded_object else []
                if clash:
                    problem = f"arguments.{name}.{clash[0]} has the name of another declared parameter"
                elif pairs is None:
                    problem = f"arguments.{name} contains nested arrays, objects or nulls, which cannot be sent in a query"
                else:
                    # an array or object already joined with literal commas (explode: false) is not quoted again;
                    # a plain value always is, or "a&admin=1" would add a parameter the schema does not have
                    joined = name in op.unexploded and isinstance(value, (list, dict))
                    query += [quote(k, safe="") + "=" + (v if joined and k == name else quote(v, safe=""))
                              for k, v in pairs]
        if problem:
            return _result(f"Rejected before any request was sent: {problem}", True)

        url = self.base_url + path + ("?" + "&".join(query) if query else "")
        # A path from the description must never move the request, and the credentials, to another host.
        if urlsplit(url)[:2] != urlsplit(self.base_url)[:2]:
            return _result("Rejected before any request was sent: the operation's path leaves the base URL", True)
        headers = {"Accept": "application/json", "User-Agent": f"plumbbridge/{__version__}", **self.headers}
        data = None
        if BODY in arguments:
            data = json.dumps(_ints(arguments[BODY], (op.input_schema.get("properties") or {}).get(BODY))).encode("utf-8")
            headers["Content-Type"] = op.content_type
        where = f"{op.method.upper()} {url.split('?', 1)[0]}"  # never the query: it may hold values
        deadline = time.monotonic() + self.timeout
        try:
            request = urllib.request.Request(url, data=data, headers=headers, method=op.method.upper())
            try:
                response, is_error = self._opener.open(request, timeout=self.timeout), False
            except urllib.error.HTTPError as exc:
                response, is_error = exc, True
            with response:
                return _result(_render(response.status if not is_error else response.code,
                                       response.reason, response, deadline), is_error)
        except TimeoutError:
            return _result(f"{where} failed: no complete response within {self.timeout:g} s", True)
        except http.client.HTTPException as exc:  # not OSError: a malformed status line, headers or chunks
            return _result(f"{where} failed: the API sent an invalid HTTP response ({type(exc).__name__})", True)
        except OSError as exc:  # URLError and timeouts
            return _result(f"{where} failed: {getattr(exc, 'reason', exc)}", True)
        except ValueError:
            # http.client quotes the offending header value in its message, so the text is not passed on
            return _result(f"{where} failed: the request could not be built", True)

    def handle(self, message: Any) -> Optional[Dict[str, Any]]:
        """Answer one JSON-RPC message. Notifications and responses get no answer."""
        if not isinstance(message, dict):
            return _error(None, -32600, "Invalid request")
        ident = message.get("id")
        valid_id = isinstance(ident, (str, int)) and not isinstance(ident, bool)
        if "method" not in message and ("result" in message or "error" in message):
            return None  # a response from the client: never answered
        if message.get("jsonrpc") != "2.0" or not isinstance(message.get("method"), str) \
                or ("id" in message and not valid_id):
            return _error(ident if valid_id else None, -32600, "Invalid request")
        if "id" not in message:
            return None
        method, params = message["method"], message.get("params") or {}
        if not isinstance(params, dict):
            return _error(ident, -32602, "params must be an object")
        if method == "initialize":
            if self.initialized:
                return _error(ident, -32600, "Already initialized")
            wanted = params.get("protocolVersion")
            version = wanted if wanted in PROTOCOL_VERSIONS else PROTOCOL_VERSIONS[0]
            self.initialized = True
            return _ok(ident, {"protocolVersion": version,
                               "capabilities": {"tools": {}, "resources": {}, "prompts": {}},
                               "serverInfo": {"name": "plumbbridge", "version": __version__},
                               "instructions": INSTRUCTIONS.format(base=self.base_url)})
        if method == "ping":
            return _ok(ident, {})
        if not self.initialized:
            return _error(ident, -32002, "Server not initialized: send initialize first")
        if method == "tools/list":
            return _ok(ident, {"tools": self._tools()})
        if method == "resources/list":
            return _ok(ident, {"resources": self._resources()})
        if method == "resources/templates/list":
            return _ok(ident, {"resourceTemplates": []})
        if method == "resources/read":
            uri = params.get("uri")
            text = self.reference(uri) if isinstance(uri, str) else None
            if text is None:
                return _error(ident, -32002, f"Resource not found: {uri!r}")
            kind = next(r["mimeType"] for r in self._resources() if r["uri"] == uri)
            return _ok(ident, {"contents": [{"uri": uri, "mimeType": kind, "text": text}]})
        if method == "prompts/list":
            return _ok(ident, {"prompts": [{"name": n, "description": d,
                                            "arguments": [{"name": a, "description": t, "required": True} for a, t in w]}
                                           for n, (d, w, _) in PROMPTS.items()]})
        if method == "prompts/get":
            return self._prompt(ident, params)
        if method == "tools/call":
            name = params.get("name")
            op = self.operations.get(name) if isinstance(name, str) else None
            arguments = params.get("arguments") or {}
            if op is None and name == REFERENCE_TOOL:
                if not isinstance(arguments, dict):
                    return _error(ident, -32602, "arguments must be an object")
                problem = check(arguments, self._tools()[-1]["inputSchema"])
                if problem:
                    return _ok(ident, _result(f"Rejected: {problem}", True))
                uri = {"guide": "plumbbridge://guide", "spec": "plumbbridge://spec",
                       "example": "plumbbridge://examples/warehouse"}[arguments["topic"]]
                text = self.reference(uri)
                return _ok(ident, _result(text if text is not None else "No description was given to this server", text is None))
            if op is None:
                return _error(ident, -32602, f"Unknown tool: {params.get('name')!r}")
            if not isinstance(arguments, dict):
                return _error(ident, -32602, "arguments must be an object")
            return _ok(ident, self.call(op, arguments))
        return _error(ident, -32601, f"Method not found: {method}")

    def _answer(self, message: Any) -> Any:
        """handle(), plus batches (2025-03-26) and an internal error that keeps the request id."""
        if isinstance(message, list):
            # one level only: a nested array is an invalid request, not a deeper batch (no recursion)
            answers = [a for a in (self._one(m) for m in message) if a is not None]
            return (answers or None) if message else _error(None, -32600, "Invalid request")
        return self._one(message)

    def _one(self, message: Any) -> Any:
        try:
            return self.handle(message)
        except Exception as exc:  # one bad message or schema must not end the agent's session
            print(f"plumbbridge: internal error: {exc!r}", file=sys.stderr)
            ident = message.get("id") if isinstance(message, dict) else None
            if isinstance(message, dict) and "id" not in message:
                return None
            return _error(ident if isinstance(ident, (str, int)) else None, -32603, "Internal error")

    def serve(self, stdin: BinaryIO, stdout: BinaryIO) -> None:
        """Newline-delimited JSON-RPC until stdin closes. Nothing else is written to stdout.

        tools/call runs on a small pool so ping and other requests are answered during a slow API call.
        """
        lock = threading.Lock()
        pending = set()  # ids of tool calls running or queued
        cancelled = set()  # always a subset of pending, so a client cannot grow it without limit
        closed = threading.Event()  # stdout failed, maybe in a worker thread, where an exception would be lost

        def send(response: Any) -> None:
            if response is not None:
                with lock:
                    try:
                        stdout.write(json.dumps(response).encode("ascii") + b"\n")
                        stdout.flush()
                    except OSError:  # a closed pipe: EPIPE, or EINVAL on Windows
                        closed.set()

        def call(message: Dict[str, Any]) -> None:
            with lock:
                skip = message["id"] in cancelled  # cancelled while queued: the request is never sent
            response = None if skip else self._answer(message)  # never raises: _one turns exceptions into -32603
            with lock:
                pending.discard(message["id"])
                if message["id"] in cancelled:
                    cancelled.discard(message["id"])
                    return  # the client cancelled: no answer
            send(response)

        pool = ThreadPoolExecutor(WORKERS)
        try:
            while not closed.is_set():
                line = stdin.readline(MAX_LINE_BYTES + 1)
                if not line:
                    break
                if len(line) > MAX_LINE_BYTES and not line.endswith(b"\n"):
                    while line and not line.endswith(b"\n"):  # drop the rest of the oversized message
                        line = stdin.readline(MAX_LINE_BYTES)
                    send(_error(None, -32600, f"Message larger than {MAX_LINE_BYTES} bytes"))
                    continue
                if not line.strip():
                    continue
                try:
                    message = json.loads(line.decode("utf-8"))
                except (ValueError, RecursionError):  # RecursionError: nested too deeply to parse
                    send(_error(None, -32700, "Parse error"))
                    continue
                if isinstance(message, dict) and message.get("method") == "notifications/cancelled":
                    request_id = (message.get("params") or {}).get("requestId") \
                        if isinstance(message.get("params"), dict) else None
                    with lock:
                        if isinstance(request_id, (str, int)) and request_id in pending:  # unknown/finished: ignored
                            cancelled.add(request_id)
                    continue
                ident = message.get("id") if isinstance(message, dict) else None
                if isinstance(message, dict) and message.get("method") == "tools/call" \
                        and isinstance(ident, (str, int)) and not isinstance(ident, bool):
                    with lock:
                        # a reused in-flight id is refused too: a set would count it once and the queue would be unbounded
                        refusal = (_error(ident, -32600, f"Request id {ident!r} is already used by a call in progress")
                                   if ident in pending else
                                   _error(ident, -32000, f"Too many tool calls in progress (limit {MAX_PENDING}); "
                                                         "retry when one has been answered")
                                   if len(pending) >= MAX_PENDING else None)
                        if refusal is None:
                            pending.add(ident)
                    if refusal is not None:
                        send(refusal)
                    else:
                        pool.submit(call, message)
                else:
                    send(self._answer(message))
            if closed.is_set():
                raise BrokenPipeError("stdout was closed")
        except BaseException:
            pool.shutdown(wait=False, cancel_futures=True)  # Ctrl-C or a closed stdout: queued calls are dropped
            raise
        pool.shutdown(wait=True)  # end of input: calls already received are finished and answered
        if closed.is_set():  # closed while those last calls were answered
            raise BrokenPipeError("stdout was closed")


def _render(status: int, reason: str, body: Any, deadline: float) -> str:
    # The socket timeout limits each read; the deadline limits the whole body, so a trickling API cannot
    # hold the call past --timeout. shortcut: connecting and the headers are limited per socket operation only.
    read = getattr(body, "read1", body.read)
    raw = b""
    while len(raw) <= MAX_RESPONSE_BYTES:
        if time.monotonic() > deadline:
            raise TimeoutError
        chunk = read(min(65536, MAX_RESPONSE_BYTES + 1 - len(raw)))
        if not chunk:
            break
        raw += chunk
    truncated = len(raw) > MAX_RESPONSE_BYTES
    if not truncated and getattr(body, "length", None):
        # the connection closed before Content-Length was reached; read1 returns b"" instead of raising
        raise http.client.IncompleteRead(raw)
    raw = raw[:MAX_RESPONSE_BYTES]
    headers = body.headers
    kind = headers.get_content_type()
    lines = [f"HTTP {status} {reason}"]
    lines += [f"{name}: {headers[name]}" for name in ("Content-Type", "Location", "Retry-After") if headers.get(name)]
    if kind.startswith("text/") or kind in _TEXT_TYPES or kind.endswith(("+json", "+xml")):
        try:
            text = raw.decode(headers.get_content_charset() or "utf-8", errors="replace")
        except LookupError:  # unknown charset name
            text = raw.decode("utf-8", errors="replace")
    else:
        text = f"[{len(raw)}{'+' if truncated else ''} bytes of {kind}]"
        truncated = False
    if truncated:
        text += f"\n[response truncated at {MAX_RESPONSE_BYTES} bytes]"
    return "\n".join(lines) + "\n" + text


def _result(text: str, is_error: bool) -> Dict[str, Any]:
    return {"content": [{"type": "text", "text": text}], "isError": is_error}


def _ok(ident: Any, result: Dict[str, Any]) -> Dict[str, Any]:
    return {"jsonrpc": "2.0", "id": ident, "result": result}


def _error(ident: Any, code: int, message: str) -> Dict[str, Any]:
    return {"jsonrpc": "2.0", "id": ident, "error": {"code": code, "message": message}}
