"""Turn the operations of an OpenAPI 3 description into agent tool definitions."""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Tuple

METHODS = ("get", "put", "post", "delete", "patch", "head", "options", "trace")
READ_ONLY = ("get", "head")
BODY = "body"  # the tool argument that carries a JSON request body


class SpecError(ValueError):
    """The description, or one operation in it, cannot be turned into a tool."""


@dataclass
class Operation:
    name: str
    method: str
    path: str
    description: str
    input_schema: Dict[str, Any]
    # argument name -> "path" or "query"; the request body is the BODY argument
    locations: Dict[str, str] = field(default_factory=dict)
    # query arguments with explode: false (arrays and objects sent as one comma-separated value)
    unexploded: List[str] = field(default_factory=list)
    content_type: str = "application/json"
    title: str = ""
    notes: List[str] = field(default_factory=list)  # parts of the operation left out of the tool

    def signature(self) -> str:
        """lookup_stock(sku, warehouse?): the arguments an agent passes, optional ones marked with ?"""
        required = self.input_schema.get("required", [])
        return f"{self.name}({', '.join(n if n in required else n + '?' for n in self.input_schema.get('properties', {}))})"

    def tool(self) -> Dict[str, Any]:
        tool = {"name": self.name, "description": self.description, "inputSchema": self.input_schema,
                "annotations": {"readOnlyHint": self.method in READ_ONLY,
                                "destructiveHint": self.method == "delete",
                                "idempotentHint": self.method in ("get", "head", "put", "delete", "options", "trace"),
                                "openWorldHint": True}}
        if self.title:
            tool["title"] = tool["annotations"]["title"] = self.title
        return tool


def load(path: str) -> Dict[str, Any]:
    try:
        spec = json.loads(Path(path).read_text(encoding="utf-8"))
    except OSError as exc:
        raise SpecError(f"cannot read {path}: {exc.strerror or exc}") from exc
    except RecursionError as exc:
        raise SpecError(f"{path} is nested too deeply to read") from exc
    except ValueError as exc:
        raise SpecError(f"{path} is not valid JSON ({exc}). YAML descriptions must be converted to JSON first.") from exc
    if not isinstance(spec, dict) or not str(spec.get("openapi", "")).startswith("3."):
        raise SpecError(f"{path} is not an OpenAPI 3 description (no \"openapi\": \"3.x\" field)")
    if not isinstance(spec.get("paths"), dict):
        raise SpecError(f"{path} has no \"paths\" object")
    return spec


MAX_NODES = 20_000  # objects and arrays in one resolved operation; a tool definition beyond this is unusable


def resolve(spec: Dict[str, Any], node: Any, _stack: Tuple[str, ...] = (), _seen: Any = None) -> Any:
    """Return node with every local "$ref" replaced by what it points to."""
    # _seen: resolved references and the running node count, so a schema referenced many times is
    # resolved once and a description that expands exponentially is refused instead of built.
    seen = {"refs": {}, "nodes": 0} if _seen is None else _seen

    def count(nodes: int) -> None:
        seen["nodes"] += nodes
        if seen["nodes"] > MAX_NODES:
            raise SpecError(f"schema is too large once references are resolved (over {MAX_NODES} nodes)")

    if isinstance(node, list):
        count(1)
        return [resolve(spec, item, _stack, seen) for item in node]
    if not isinstance(node, dict):
        return node
    ref = node.get("$ref")
    if ref is None:
        count(1)
        return {key: resolve(spec, value, _stack, seen) for key, value in node.items()}
    if not isinstance(ref, str) or not ref.startswith("#/"):
        raise SpecError(f"only local references are supported, found {ref!r}")
    if ref in _stack:
        raise SpecError(f"recursive reference {ref}")
    if ref in seen["refs"]:
        value, nodes = seen["refs"][ref]
        count(nodes)
        return value
    target: Any = spec
    for part in ref[2:].split("/"):
        part = part.replace("~1", "/").replace("~0", "~")
        if not isinstance(target, dict) or part not in target:
            raise SpecError(f"reference {ref} points to nothing")
        target = target[part]
    before = seen["nodes"]
    value = resolve(spec, target, _stack + (ref,), seen)
    seen["refs"][ref] = (value, seen["nodes"] - before)
    return value


def _name(operation: Dict[str, Any], method: str, path: str) -> str:
    raw = operation.get("operationId") or f"{method}{path}"
    # MCP clients accept letters, digits, "_" and "-" in tool names, up to 64 characters
    return re.sub(r"[^A-Za-z0-9_-]+", "_", str(raw)).strip("_")[:64]


def _is_json(media_type: str) -> bool:
    kind = media_type.split(";")[0].strip().lower()
    return kind == "application/json" or (kind.startswith("application/") and kind.endswith("+json"))


def _input(schema: Any) -> Any:
    """The schema as an argument schema: readOnly properties removed, OpenAPI 3.0 nullable as a type list."""
    if isinstance(schema, list):
        return [_input(item) for item in schema]
    if not isinstance(schema, dict):
        return schema
    # enum, const, default and examples hold literal values, not schemas: they are kept as they are
    out = {key: value if key in ("enum", "const", "default", "example", "examples") else _input(value)
           for key, value in schema.items() if key not in ("nullable", "readOnly", "properties")}
    properties = schema.get("properties")
    if isinstance(properties, dict):
        # readOnly fields are set by the server; a request must not have to supply them.
        # The map is keyed by property names, not keywords: a property called "nullable" stays.
        hidden = [k for k, v in properties.items() if isinstance(v, dict) and v.get("readOnly") is True]
        out["properties"] = {k: _input(v) for k, v in properties.items() if k not in hidden}
        if isinstance(schema.get("required"), list):
            out["required"] = [k for k in schema["required"] if k not in hidden]
    elif "properties" in schema:
        out["properties"] = properties
    if schema.get("nullable") is True and isinstance(schema.get("type"), str):
        out["type"] = [schema["type"], "null"]
    return out


def _types(schema: Dict[str, Any]) -> List[str]:
    kind = schema.get("type")
    return kind if isinstance(kind, list) else [kind]


def _operation(spec: Dict[str, Any], path: str, method: str, shared: List[Any], op: Dict[str, Any]) -> Operation:
    if op.get("servers"):
        # The request (and its credentials) would go to a host other than the base URL.
        raise SpecError("operation-level servers are not supported")
    # Only what becomes the input schema is resolved: response schemas never affect the tool.
    seen: Dict[str, Any] = {"refs": {}, "nodes": 0}
    parameters = resolve(spec, shared, _seen=seen) + resolve(spec, op.get("parameters", []), _seen=seen)
    # operation-level parameters override path-level ones with the same name and location
    merged = {(p.get("name"), p.get("in")): p for p in parameters}
    properties: Dict[str, Any] = {}
    required: List[str] = []
    locations: Dict[str, str] = {}
    unexploded: List[str] = []
    notes: List[str] = []
    for (pname, where), param in merged.items():
        if where not in ("path", "query"):
            if param.get("required"):
                raise SpecError(f"required {where} parameter {pname!r} is not supported")
            notes.append(f"optional {where} parameter {pname!r} is left out of the tool")
            continue
        if pname in properties or pname == BODY:
            raise SpecError(f"parameter name {pname!r} is used twice")
        raw_schema = param.get("schema") or {}
        if not isinstance(raw_schema, dict):
            raise SpecError(f"parameter {pname!r} has a schema that is not an object")
        schema = _input(raw_schema)
        structured = {"array", "object"} & set(_types(schema))
        style = param.get("style", "simple" if where == "path" else "form")
        # OpenAPI defaults are simple (path) and form (query); other styles would be sent wrongly
        if style != ("simple" if where == "path" else "form"):
            raise SpecError(f"{where} parameter {pname!r} uses style {style!r}, which is not supported")
        if where == "path" and structured:
            raise SpecError(f"path parameter {pname!r} is an array or object, which is not supported")
        if where == "query" and param.get("explode", True) is False:
            unexploded.append(pname)
        if param.get("description") and "description" not in schema:
            schema["description"] = param["description"]
        # a parameter's own example (or the first of its named examples) tells an agent what a valid value looks like
        named = [e.get("value") for e in (param.get("examples") or {}).values()
                 if isinstance(e, dict) and "value" in e] if isinstance(param.get("examples"), dict) else []
        if "example" not in schema and ("example" in param or named):
            schema["example"] = param["example"] if "example" in param else named[0]
        properties[pname] = schema
        locations[pname] = where
        if where == "path" or param.get("required"):
            required.append(pname)
    in_template = re.findall(r"\{([^}]+)\}", path)
    declared = [n for n, where in locations.items() if where == "path"]
    if sorted(in_template) != sorted(declared):
        raise SpecError(f"path template names {in_template} but the declared path parameters are {declared}")

    body = resolve(spec, op.get("requestBody"), _seen=seen)
    content_type = "application/json"
    if body:
        content = body.get("content") or {}
        matches = [kind for kind in content if _is_json(kind)]
        if not matches:
            if body.get("required"):
                raise SpecError("only JSON request bodies (application/json or */*+json) are supported")
            notes.append(f"optional request body ({', '.join(content) or 'no media type'}) is left out of the tool")
        else:
            content_type = matches[0]
            properties[BODY] = _input(content[content_type].get("schema") or {})
            if body.get("required"):
                required.append(BODY)

    name = _name(op, method, path)
    if not name:
        raise SpecError("no usable tool name")
    summary, details = str(op.get("summary") or "").strip(), str(op.get("description") or "").strip()
    description = "\n\n".join(part for part in (summary, details) if part)
    description = f"{description} ({method.upper()} {path})" if description else f"{method.upper()} {path}"
    schema = {"type": "object", "properties": properties, "required": required, "additionalProperties": False}
    return Operation(name, method, path, description, schema, locations, unexploded, content_type, summary, notes)


def _unsafe_path(path: str) -> bool:
    # "." and ".." segments (or encoded dots and slashes) would leave the base URL's path prefix
    lowered = path.lower()
    return any(seg in (".", "..") for seg in path.split("/")) or any(t in lowered for t in ("%2e", "%2f", "%5c", "\\"))


def build(spec: Dict[str, Any]) -> Tuple[List[Operation], List[str]]:
    """Return the operations that became tools, and one line per operation that did not."""
    operations: List[Operation] = []
    skipped: List[str] = []
    seen = set()
    for path, item in spec["paths"].items():
        label = path
        if path.startswith("x-"):
            continue  # specification extension, not a path
        try:
            if not path.startswith("/"):
                # appended to the base URL as is, anything else could change the host or port
                raise SpecError('path must start with "/"')
            if _unsafe_path(path):
                raise SpecError('path contains a "." or ".." segment or an encoded dot, slash or backslash')
            if not isinstance(item, dict) or "$ref" in item:
                raise SpecError("path item is not an inline object")
            if item.get("servers"):
                raise SpecError("path-level servers are not supported")
            for method in METHODS:
                if method not in item:
                    continue
                label = f"{method.upper()} {path}"
                try:
                    op = _operation(spec, path, method, item.get("parameters", []), item[method])
                    if op.name in seen:
                        cut = " (names are cut to 64 characters)" if len(op.name) == 64 else ""
                        raise SpecError(f"tool name {op.name!r} is already used by another operation{cut}")
                except (ValueError, AttributeError, TypeError) as exc:
                    # ValueError includes SpecError; the others: a malformed operation must not take the whole spec down
                    skipped.append(f"{label}: {exc}")
                    continue
                except RecursionError:
                    skipped.append(f"{label}: references are nested too deeply")
                    continue
                seen.add(op.name)
                operations.append(op)
        except SpecError as exc:
            skipped.append(f"{label}: {exc}")
    return operations, skipped


def select(operations: List[Operation], names: List[str]) -> List[Operation]:
    """Without names: the read-only operations. With names: exactly those operations."""
    if not names:
        return [op for op in operations if op.method in READ_ONLY]
    by_name = {op.name: op for op in operations}
    missing = [n for n in names if n not in by_name]
    if missing:
        raise SpecError(f"no such operation: {', '.join(missing)}. Available: {', '.join(sorted(by_name)) or 'none'}")
    return [by_name[n] for n in dict.fromkeys(names)]
