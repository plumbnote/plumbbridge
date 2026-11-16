"""Translate the fixture's inline OpenAPI path parameters to a tool definition."""
import json
from pathlib import Path

spec = json.loads(Path(__file__).with_name("fixture.json").read_text())
for route, methods in spec["paths"].items():
    for method, operation in methods.items():
        parameters = operation["parameters"]
        tool = {
            "name": operation["operationId"],
            "description": operation["summary"],
            "inputSchema": {
                "type": "object",
                "properties": {p["name"]: p["schema"] for p in parameters},
                "required": [p["name"] for p in parameters if p.get("required")],
            },
        }
        print(f"{method.upper()} {route}")
        print(json.dumps(tool, indent=2))
