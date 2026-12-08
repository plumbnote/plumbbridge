"""Turn the operations of an OpenAPI 3 description into agent tool definitions."""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Tuple

METHODS = ("get", "put", "post", "delete", "patch", "head", "options")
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

    def tool(self) -> Dict[str, Any]:
        return {"name": self.name, "description": self.description, "inputSchema": self.input_schema}


def load(path: str) -> Dict[str, Any]:
    try:
        spec = json.loads(Path(path).read_text(encoding="utf-8"))
    except OSError as exc:
        raise SpecError(f"cannot read {path}: {exc.strerror or exc}") from exc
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


def _operation(spec: Dict[str, Any], path: str, method: str, shared: List[Any], raw: Dict[str, Any]) -> Operation:
    op = resolve(spec, raw)
    # operation-level parameters override path-level ones with the same name and location
    merged = {(p.get("name"), p.get("in")): p for p in resolve(spec, shared) + op.get("parameters", [])}
    properties: Dict[str, Any] = {}
    required: List[str] = []
    locations: Dict[str, str] = {}
    for (pname, where), param in merged.items():
        if where not in ("path", "query"):
            if param.get("required"):
                raise SpecError(f"required {where} parameter {pname!r} is not supported")
            continue
        if pname in properties or pname == BODY:
            raise SpecError(f"parameter name {pname!r} is used twice")
        schema = dict(param.get("schema") or {})
        if param.get("description") and "description" not in schema:
            schema["description"] = param["description"]
        properties[pname] = schema
        locations[pname] = where
        if where == "path" or param.get("required"):
            required.append(pname)
    in_template = re.findall(r"\{([^}]+)\}", path)
    declared = [n for n, where in locations.items() if where == "path"]
    if sorted(in_template) != sorted(declared):
        raise SpecError(f"path template names {in_template} but the declared path parameters are {declared}")

    body = op.get("requestBody")
    if body:
        media = (body.get("content") or {}).get("application/json")
        if media is None:
            if body.get("required"):
                raise SpecError("only application/json request bodies are supported")
        else:
            properties[BODY] = media.get("schema") or {}
            if body.get("required"):
                required.append(BODY)

    name = _name(op, method, path)
    if not name:
        raise SpecError("no usable tool name")
    description = op.get("summary") or op.get("description") or f"{method.upper()} {path}"
    schema = {"type": "object", "properties": properties, "required": required, "additionalProperties": False}
    return Operation(name, method, path, str(description), schema, locations)


def build(spec: Dict[str, Any]) -> Tuple[List[Operation], List[str]]:
    """Return the operations that became tools, and one line per operation that did not."""
    operations: List[Operation] = []
    skipped: List[str] = []
    seen = set()
    for path, item in spec["paths"].items():
        label = path
        try:
            if not path.startswith("/"):
                # appended to the base URL as is, anything else could change the host or port
                raise SpecError('path must start with "/"')
            if not isinstance(item, dict) or "$ref" in item:
                raise SpecError("path item is not an inline object")
            for method in METHODS:
                if method not in item:
                    continue
                label = f"{method.upper()} {path}"
                try:
                    op = _operation(spec, path, method, item.get("parameters", []), item[method])
                    if op.name in seen:
                        raise SpecError(f"tool name {op.name!r} is already used by another operation")
                except (SpecError, AttributeError, TypeError) as exc:
                    # AttributeError/TypeError: a malformed operation must not take the whole spec down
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
    return [by_name[n] for n in names]
