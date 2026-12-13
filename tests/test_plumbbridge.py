"""Run with: python -m unittest discover -s tests -v   (standard library only)."""
import contextlib
import io
import json
import os
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
os.environ["PLUMBBRIDGE_NO_UPDATE_CHECK"] = "1"  # no test may reach GitHub; subprocesses inherit this

from plumbbridge import __version__  # noqa: E402
from plumbbridge.__main__ import _base_url, _headers, main  # noqa: E402
from plumbbridge.openapi import Operation, SpecError, build, load, resolve, select  # noqa: E402
from plumbbridge import guide, report, updater  # noqa: E402
from plumbbridge.server import Bridge, check  # noqa: E402

FIXTURE = str(ROOT / "plumbbridge" / "warehouse.json")


def spec_with(paths, **extra):
    return dict({"openapi": "3.0.3", "paths": paths}, **extra)


class OpenApiTests(unittest.TestCase):
    def test_fixture_resolves_reference_and_maps_path_query_and_body(self):
        operations, skipped = build(load(FIXTURE))
        self.assertEqual(skipped, [])
        lookup, reserve = operations
        self.assertEqual(lookup.tool()["inputSchema"], {
            "type": "object",
            "properties": {"sku": {"type": "string"},
                           "warehouse": {"type": "string", "enum": ["north", "south"]}},
            "required": ["sku"],
            "additionalProperties": False,
        })
        self.assertEqual(lookup.locations, {"sku": "path", "warehouse": "query"})
        self.assertEqual(reserve.tool()["inputSchema"]["required"], ["sku", "body"])
        self.assertEqual(reserve.tool()["inputSchema"]["properties"]["body"]["required"], ["units"])

    def test_default_selection_is_read_only_and_named_selection_is_exact(self):
        operations, _ = build(load(FIXTURE))
        self.assertEqual([op.name for op in select(operations, [])], ["lookup_stock"])
        self.assertEqual([op.name for op in select(operations, ["reserve_stock"])], ["reserve_stock"])
        with self.assertRaisesRegex(SpecError, "no such operation: nope"):
            select(operations, ["nope"])

    def test_path_level_parameters_are_inherited_and_overridden(self):
        operations, skipped = build(spec_with({"/a/{id}": {
            "summary": "not a method",
            "parameters": [{"in": "path", "name": "id", "required": True, "schema": {"type": "string"}}],
            "get": {"parameters": [{"in": "path", "name": "id", "required": True, "schema": {"type": "integer"}}]},
            "delete": {},
        }}))
        self.assertEqual(skipped, [])
        self.assertEqual([(op.name, op.input_schema["properties"]["id"]["type"]) for op in operations],
                         [("get_a_id", "integer"), ("delete_a_id", "string")])
        self.assertEqual(operations[0].description, "GET /a/{id}")

    def test_unusable_operations_are_skipped_with_a_reason_not_fatal(self):
        operations, skipped = build(spec_with({
            "/ok": {"get": {"operationId": "ok"}},
            "/undeclared/{id}": {"get": {}},
            "/dup": {"get": {"operationId": "ok"}},
            "/external": {"get": {"parameters": [{"$ref": "other.json#/x"}]}},
            "/missing": {"get": {"parameters": [{"$ref": "#/components/parameters/Nope"}]}},
            "/header": {"get": {"parameters": [{"in": "header", "name": "X-Tenant", "required": True}]}},
            "/optional-header": {"get": {"operationId": "oh", "parameters": [{"in": "header", "name": "X-Trace"}]}},
            "/xml": {"post": {"requestBody": {"required": True, "content": {"application/xml": {}}}}},
            "/loop": {"post": {"requestBody": {"content": {"application/json": {
                "schema": {"$ref": "#/components/schemas/Node"}}}}}},
            "/broken": {"get": "not an object"},
            "/ref": {"$ref": "#/components/pathItems/x"},
        }, components={"schemas": {"Node": {"properties": {"next": {"$ref": "#/components/schemas/Node"}}}}}))
        self.assertEqual([op.name for op in operations], ["ok", "oh"])
        self.assertEqual(operations[1].input_schema["properties"], {})
        reasons = "\n".join(skipped)
        for expected in ("GET /undeclared/{id}: path template names ['id']", "already used", "only local references",
                         "points to nothing", "required header parameter 'X-Tenant'", "only JSON request bodies",
                         "recursive reference", "GET /broken", "/ref: path item is not an inline object"):
            self.assertIn(expected, reasons)
        self.assertEqual(len(skipped), 9)

    def test_reference_pointer_escapes(self):
        spec = {"a/b": {"c~d": 1}}
        self.assertEqual(resolve(spec, {"x": [{"$ref": "#/a~1b/c~0d"}]}), {"x": [1]})

    def test_load_rejects_what_is_not_openapi_3_json(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        for text, message in (("openapi: 3.0.3", "YAML"), ('{"swagger": "2.0", "paths": {}}', "not an OpenAPI 3"),
                              ('{"openapi": "3.1.0"}', 'no "paths"'), ("[" * 100_000, "nested too deeply|not valid")):
            path = Path(folder.name) / "spec.json"
            path.write_text(text, encoding="utf-8")
            with self.assertRaisesRegex(SpecError, message):
                load(str(path))


class ParameterExampleTests(unittest.TestCase):
    def test_a_parameter_example_reaches_the_argument_schema(self):
        spec = spec_with({"/items/{id}": {"get": {"operationId": "get_item", "parameters": [
            {"name": "id", "in": "path", "required": True, "schema": {"type": "string"}, "example": "I-7"},
            {"name": "q", "in": "query", "schema": {"type": "string"},
             "examples": {"first": {"value": "red"}, "second": {"value": "blue"}}},
            {"name": "n", "in": "query", "schema": {"type": "integer", "example": 3}, "example": 9}]}}})
        (op,), _ = build(spec)
        properties = op.input_schema["properties"]
        self.assertEqual((properties["id"]["example"], properties["q"]["example"], properties["n"]["example"]),
                         ("I-7", "red", 3))  # the schema's own example wins


class CheckTests(unittest.TestCase):
    def test_check(self):
        schema = {"type": "object", "required": ["n"], "additionalProperties": False,
                  "properties": {"n": {"type": "integer"}, "tags": {"type": "array", "items": {"type": "string"}}}}
        self.assertIsNone(check({"n": 1, "tags": ["a"]}, schema))
        self.assertIn("missing required 'n'", check({}, schema))
        self.assertIn("arguments.n must be of type integer", check({"n": "1"}, schema))
        self.assertIn("arguments.n must be of type integer", check({"n": True}, schema))
        self.assertIn("arguments.tags[1] must be of type string", check({"n": 1, "tags": ["a", 2]}, schema))
        self.assertIn("unknown 'x'", check({"n": 1, "x": 0}, schema))
        self.assertIsNone(check(None, {"type": ["string", "null"]}))  # 3.1 type lists
        self.assertIn("must be of type string or null", check(3, {"type": ["string", "null"]}))
        self.assertIsNone(check(1.0, {"type": "integer"}))  # JSON Schema: 1.0 is an integer
        self.assertIn("must be of type integer", check(1.5, {"type": "integer"}))


class RecordingApi(BaseHTTPRequestHandler):
    def _handle(self):
        length = int(self.headers.get("Content-Length") or 0)
        self.server.seen.append((self.command, self.path, dict(self.headers), self.rfile.read(length)))
        if self.path.startswith("/slow"):  # headers at once, then one byte every 0.1 s for 2 s
            self.send_response(200)
            self.send_header("Content-Length", "20")
            self.end_headers()
            with contextlib.suppress(OSError):  # the client may give up first (timeout test)
                for _ in range(20):
                    time.sleep(0.1)
                    self.wfile.write(b"x")
                    self.wfile.flush()
            return
        if self.path.startswith("/binary"):
            self._send(200, bytes(range(256)) * 4, [("Content-Type", "image/png")])
            return
        if self.path.startswith("/latin"):
            self._send(429, "caf\u00e9".encode("latin-1"),
                       [("Content-Type", "text/plain; charset=iso-8859-1"), ("Retry-After", "7")])
            return
        if self.path.startswith("/garbage"):  # not HTTP at all
            self.wfile.write(b"NOT HTTP\r\n\r\n")
            return
        if self.path.startswith("/short"):  # promises 100 bytes, sends 3, closes
            self.send_response(200)
            self.send_header("Content-Length", "100")
            self.end_headers()
            self.wfile.write(b"abc")
            self.close_connection = True
            return
        if self.path.startswith("/redirect"):
            self.send_response(302)
            self.send_header("Location", "http://127.0.0.1:1/elsewhere")
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        status = 404 if self.path.startswith("/missing") else 200
        body = ("x" * 1_000_100).encode() if self.path.startswith("/big") else b'{"ok": true}'
        self.send_response(status)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _send(self, status, body, headers):
        self.send_response(status)
        for name, value in headers + [("Content-Length", str(len(body)))]:
            self.send_header(name, value)
        self.end_headers()
        self.wfile.write(body)

    do_GET = do_POST = do_DELETE = do_HEAD = _handle

    def log_message(self, *args):
        pass


API_SPEC = spec_with({
    "/items/{id}": {
        "get": {"operationId": "get_item", "parameters": [
            {"in": "path", "name": "id", "required": True, "schema": {"type": "string"}},
            {"in": "query", "name": "tag", "schema": {"type": "array", "items": {"type": "string"}}},
            {"in": "query", "name": "deep", "schema": {"type": "boolean"}}]},
        "post": {"operationId": "update_item",
                 "parameters": [{"in": "path", "name": "id", "required": True, "schema": {"type": "integer"}}],
                 "requestBody": {"required": True, "content": {"application/json": {"schema": {"type": "object"}}}}},
    },
    "/missing": {"get": {"operationId": "missing"}},
    "/redirect": {"get": {"operationId": "redirect"}},
    "/big": {"get": {"operationId": "big"}},
    "/slow": {"get": {"operationId": "slow"}},
    "/binary": {"get": {"operationId": "binary"}},
    "/latin": {"get": {"operationId": "latin"}},
    "/head": {"head": {"operationId": "head"}},
    "/garbage": {"get": {"operationId": "garbage"}},
    "/short": {"get": {"operationId": "short"}},
    "/styles/{id}": {"get": {"operationId": "styles", "parameters": [
        {"in": "path", "name": "id", "required": True, "schema": {"type": "integer"}},
        {"in": "query", "name": "csv", "explode": False, "schema": {"type": "array", "items": {"type": "string"}}},
        {"in": "query", "name": "obj", "schema": {"type": "object"}},
        {"in": "query", "name": "flat", "explode": False, "schema": {"type": "object"}},
        {"in": "query", "name": "f", "schema": {"nullable": True, "type": "string"}},
        {"in": "query", "name": "s", "explode": False, "schema": {"type": "string"}}]}},
    "/vnd": {"post": {"operationId": "vnd", "requestBody": {"required": True, "content": {
        "application/vnd.api+json; charset=utf-8": {"schema": {
            "type": "object", "required": ["id", "name"],
            "properties": {"id": {"type": "string", "readOnly": True}, "name": {"type": "string"}}}}}}}},
})


class BridgeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.api = ThreadingHTTPServer(("127.0.0.1", 0), RecordingApi)
        cls.api.seen = []
        threading.Thread(target=cls.api.serve_forever, daemon=True).start()
        cls.base = "http://127.0.0.1:%d" % cls.api.server_port

    @classmethod
    def tearDownClass(cls):
        cls.api.shutdown()
        cls.api.server_close()

    def setUp(self):
        self.seen = self.api.seen
        self.seen.clear()
        operations, skipped = build(API_SPEC)
        self.assertEqual(skipped, [])
        self.bridge = Bridge(operations, self.base + "/", {"Authorization": "Bearer test-token"}, timeout=5)
        self.bridge.handle({"jsonrpc": "2.0", "id": 0, "method": "initialize", "params": {}})

    def call(self, name, arguments):
        answer = self.bridge.handle({"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                                     "params": {"name": name, "arguments": arguments}})
        return answer["result"]["isError"], answer["result"]["content"][0]["text"]

    def test_get_sends_encoded_path_repeated_query_and_injected_header(self):
        is_error, text = self.call("get_item", {"id": "a/b ?#", "tag": ["x", "y&z"], "deep": True})
        self.assertFalse(is_error)
        self.assertEqual(text, 'HTTP 200 OK\n{"ok": true}')  # no Content-Type sent: none shown
        method, path, headers, _ = self.seen[0]
        self.assertEqual((method, path), ("GET", "/items/a%2Fb%20%3F%23?tag=x&tag=y%26z&deep=true"))
        self.assertEqual(headers["Authorization"], "Bearer test-token")

    def test_post_sends_json_body(self):
        is_error, _ = self.call("update_item", {"id": 7, "body": {"units": 5}})
        self.assertFalse(is_error)
        method, path, headers, body = self.seen[0]
        self.assertEqual((method, path, headers["Content-Type"]), ("POST", "/items/7", "application/json"))
        self.assertEqual(json.loads(body), {"units": 5})

    def test_invalid_arguments_are_rejected_without_a_request(self):
        for arguments, reason in (({}, "missing required 'id'"), ({"id": ".."}, "not a usable path segment"),
                                  ({"id": ""}, "not a usable path segment"), ({"id": "1", "x": 1}, "unknown 'x'"),
                                  ({"id": 5}, "must be of type string")):
            is_error, text = self.call("get_item", arguments)
            self.assertTrue(is_error)
            self.assertIn("Rejected before any request was sent", text)
            self.assertIn(reason, text)
        self.assertEqual(self.seen, [])

    def test_api_errors_redirects_and_unreachable_hosts_are_tool_errors(self):
        self.assertEqual(self.call("missing", {}), (True, 'HTTP 404 Not Found\n{"ok": true}'))
        is_error, text = self.call("redirect", {})
        self.assertTrue(is_error)
        self.assertTrue(text.startswith("HTTP 302"))
        self.assertIn("Location: http://127.0.0.1:1/elsewhere", text)
        self.assertEqual(len(self.seen), 2)  # the redirect target was never requested
        dead = Bridge(build(API_SPEC)[0], "http://127.0.0.1:1", timeout=2)
        result = dead.call(dead.operations["missing"], {})
        self.assertTrue(result["isError"])
        self.assertIn("GET http://127.0.0.1:1/missing failed", result["content"][0]["text"])

    def test_large_responses_are_truncated(self):
        is_error, text = self.call("big", {})
        self.assertFalse(is_error)
        self.assertTrue(text.endswith("[response truncated at 1000000 bytes]"))
        self.assertEqual(text.count("x"), 1_000_000)

    def test_protocol(self):
        handle = self.bridge.handle
        for wanted, agreed in (("2024-11-05", "2024-11-05"), ("2025-11-25", "2025-11-25"),
                               ("2099-01-01", "2025-11-25"), (None, "2025-11-25")):
            fresh = Bridge([], self.base)
            init = fresh.handle({"jsonrpc": "2.0", "id": 1, "method": "initialize",
                                 "params": {"protocolVersion": wanted} if wanted else {}})
            self.assertEqual(init["result"]["protocolVersion"], agreed)
            self.assertEqual(init["result"]["serverInfo"], {"name": "plumbbridge", "version": __version__})
        self.assertIsNone(handle({"jsonrpc": "2.0", "method": "notifications/initialized"}))
        self.assertEqual(handle({"jsonrpc": "2.0", "id": 2, "method": "ping"})["result"], {})
        tools = handle({"jsonrpc": "2.0", "id": 3, "method": "tools/list"})["result"]["tools"]
        self.assertEqual(len(tools), 14)  # 13 operations and the reference tool
        self.assertEqual(set(tools[0]), {"name", "description", "inputSchema", "annotations"})
        self.assertEqual(handle({"jsonrpc": "2.0", "id": 4, "method": "nope"})["error"]["code"], -32601)
        self.assertEqual(handle({"jsonrpc": "2.0", "id": 5, "method": "tools/call",
                                 "params": {"name": "nope"}})["error"]["code"], -32602)
        self.assertIn("result", handle({"jsonrpc": "2.0", "id": 6, "method": "tools/call",
                                        "params": {"name": "missing"}}))
        self.assertEqual(handle({"jsonrpc": "2.0", "id": 7, "method": "tools/call",
                                 "params": {"name": "missing", "arguments": "x"}})["error"]["code"], -32602)
        self.assertEqual(handle({"jsonrpc": "2.0", "id": 8, "method": "tools/call",
                                 "params": {"name": ["x"]}})["error"]["code"], -32602)
        self.assertEqual(handle([1])["error"]["code"], -32600)

    def test_serve_survives_garbage_and_writes_one_line_per_answer(self):
        stdin = io.BytesIO(b'not json\n\n{"jsonrpc":"2.0","method":"notifications/initialized"}\n'
                           b'{"jsonrpc":"2.0","id":8,"method":"tools/call","params":{"name":"missing"}}\n'
                           b'{"jsonrpc":"2.0","id":9,"method":"ping"}\n')
        self.bridge.operations["missing"].input_schema["required"] = 5  # a schema the checker chokes on
        stdout = io.BytesIO()
        with contextlib.redirect_stderr(io.StringIO()):
            self.bridge.serve(stdin, stdout)
        answers = {a.get("id"): a for a in map(json.loads, stdout.getvalue().splitlines())}
        self.assertEqual(set(answers), {None, 8, 9})  # tools/call runs on a pool: order may differ
        self.assertEqual(answers[None]["error"]["code"], -32700)
        self.assertEqual(answers[8]["error"]["code"], -32603)  # the request id is kept (JSON-RPC 2.0)


class ReviewRegressionTests(unittest.TestCase):
    def test_path_that_would_change_the_host_is_skipped(self):
        operations, skipped = build(spec_with({".attacker.test/x": {"get": {"operationId": "a"}},
                                               ":8081/steal": {"get": {"operationId": "b"}},
                                               "/ok": {"get": {"operationId": "ok"}}}))
        self.assertEqual([op.name for op in operations], ["ok"])
        self.assertEqual(len(skipped), 2)
        self.assertIn('.attacker.test/x: path must start with "/"', skipped[0])

    def test_call_refuses_a_url_outside_the_base_url(self):
        schema = {"type": "object", "properties": {}}
        for path in (".attacker.test/x", ":1/steal", "@attacker.test/x"):
            bridge = Bridge([Operation("x", "get", path, "", schema)], "http://127.0.0.1:9", {"Authorization": "S3CRET"})
            result = bridge.call(bridge.operations["x"], {})
            self.assertTrue(result["isError"])
            self.assertIn("Rejected before any request was sent", result["content"][0]["text"], path)

    def test_header_value_never_reaches_a_tool_result_or_an_error_message(self):
        os.environ["PLUMBBRIDGE_TEST_H"] = "Bearer S3CRET\r\n"
        self.addCleanup(os.environ.pop, "PLUMBBRIDGE_TEST_H", None)
        self.assertEqual(_headers(["Authorization=PLUMBBRIDGE_TEST_H"]), {"Authorization": "Bearer S3CRET"})
        for bad in ("Bearer S3\nCRET", "Bearer S3CRET\n\n", "S3CRET\rX"):
            os.environ["PLUMBBRIDGE_TEST_H"] = bad
            with self.assertRaises(SpecError) as caught:
                _headers(["Authorization=PLUMBBRIDGE_TEST_H"])
            self.assertNotIn("S3", str(caught.exception))
            self.assertIn("PLUMBBRIDGE_TEST_H", str(caught.exception))
        os.environ["PLUMBBRIDGE_TEST_H"] = "fine"
        with self.assertRaisesRegex(SpecError, "header name"):
            _headers(["Bad\nName=PLUMBBRIDGE_TEST_H"])
        # defence in depth: even if a bad value got in, the request layer's error text is not passed on
        operations, _ = build(spec_with({"/ok": {"get": {"operationId": "ok"}}}))
        bridge = Bridge(operations, "http://127.0.0.1:9", {"Authorization": "Bearer S3CRET\n"}, timeout=2)
        result = bridge.call(bridge.operations["ok"], {})
        self.assertTrue(result["isError"])
        self.assertNotIn("S3CRET", result["content"][0]["text"])

    def test_deep_and_exponential_references_are_skipped_quickly(self):
        chain = {"n%d" % i: {"$ref": "#/components/schemas/n%d" % (i + 1)} for i in range(3000)}
        chain["n3000"] = {"type": "string"}
        wide = {"w%d" % i: {"properties": {"a": {"$ref": "#/components/schemas/w%d" % (i + 1)},
                                           "b": {"$ref": "#/components/schemas/w%d" % (i + 1)}}} for i in range(40)}
        wide["w40"] = {"type": "string"}

        def body(name):
            return {"requestBody": {"content": {"application/json": {"schema": {"$ref": "#/components/schemas/" + name}}}}}
        started = time.monotonic()
        operations, skipped = build(spec_with(
            {"/chain": {"post": body("n0")}, "/wide": {"post": body("w0")},
             "/small": {"post": dict(body("w37"), operationId="small")}},
            components={"schemas": dict(chain, **wide)}))
        self.assertLess(time.monotonic() - started, 5)
        self.assertEqual([op.name for op in operations], ["small"])
        self.assertIn("POST /chain: references are nested too deeply", skipped[0])
        self.assertIn("POST /wide: schema is too large", skipped[1])


class StrictReviewTests(unittest.TestCase):
    """Regression tests for the review2 findings (PB-xx)."""

    @classmethod
    def setUpClass(cls):
        cls.api = ThreadingHTTPServer(("127.0.0.1", 0), RecordingApi)
        cls.api.seen = []
        threading.Thread(target=cls.api.serve_forever, daemon=True).start()
        cls.base = "http://127.0.0.1:%d" % cls.api.server_port

    @classmethod
    def tearDownClass(cls):
        cls.api.shutdown()
        cls.api.server_close()

    def setUp(self):
        self.api.seen.clear()
        self.bridge = Bridge(build(API_SPEC)[0], self.base, timeout=5)
        self.bridge.handle({"jsonrpc": "2.0", "id": 0, "method": "initialize", "params": {}})

    def call(self, name, arguments, bridge=None):
        bridge = bridge or self.bridge
        result = bridge.call(bridge.operations[name], arguments)
        return result["isError"], result["content"][0]["text"]

    def serve(self, lines, bridge=None):
        stdout = io.BytesIO()
        with contextlib.redirect_stderr(io.StringIO()):
            (bridge or self.bridge).serve(io.BytesIO(b"".join(line + b"\n" for line in lines)), stdout)
        return [json.loads(line) for line in stdout.getvalue().splitlines()]

    def test_pb01_query_styles_follow_openapi_form_and_simple(self):
        is_error, _ = self.call("styles", {"id": 1.0, "csv": ["a", "b,c"], "obj": {"k": "v w", "n": 1},
                                           "flat": {"x": "1", "y": True}, "f": None})
        self.assertFalse(is_error)
        self.assertEqual(self.api.seen[0][1], "/styles/1?csv=a,b%2Cc&k=v%20w&n=1&flat=x,1,y,true")
        is_error, text = self.call("styles", {"id": 1, "obj": {"k": {"deep": 1}}})
        self.assertTrue(is_error)
        self.assertIn("cannot be sent in a query", text)
        self.assertEqual(len(self.api.seen), 1)

    def test_pb01_unsupported_styles_and_structured_path_params_are_skipped(self):
        def op(param):
            return {"get": {"parameters": [param]}}
        operations, skipped = build(spec_with({
            "/a": op({"in": "query", "name": "f", "style": "deepObject", "schema": {"type": "object"}}),
            "/b": op({"in": "query", "name": "f", "style": "pipeDelimited", "schema": {"type": "array"}}),
            "/c/{p}": op({"in": "path", "name": "p", "required": True, "schema": {"type": "array"}}),
            "/d/{p}": op({"in": "path", "name": "p", "required": True, "style": "matrix", "schema": {}}),
            "/e": op({"in": "query", "name": "f", "style": "form", "explode": False, "schema": {"type": "array"}}),
        }))
        self.assertEqual([o.name for o in operations], ["get_e"])
        self.assertEqual(len(skipped), 4)
        self.assertIn("style 'deepObject'", skipped[0])
        self.assertIn("array or object", skipped[2])

    def test_pb02_response_schemas_are_not_resolved(self):
        operations, skipped = build(spec_with(
            {"/t": {"get": {"operationId": "tree", "responses": {"200": {"content": {"application/json": {
                "schema": {"$ref": "#/components/schemas/Node"}}}}}}}},
            components={"schemas": {"Node": {"properties": {"kids": {"items": {"$ref": "#/components/schemas/Node"}}}}}}))
        self.assertEqual(([o.name for o in operations], skipped), (["tree"], []))

    def test_pb03_readonly_fields_are_not_required_and_pb08_json_variants_are_sent_as_declared(self):
        body = self.bridge.operations["vnd"].input_schema["properties"]["body"]
        self.assertEqual((body["required"], list(body["properties"])), (["name"], ["name"]))
        is_error, _ = self.call("vnd", {"body": {"name": "x"}})
        self.assertFalse(is_error)
        self.assertEqual(self.api.seen[0][2]["Content-Type"], "application/vnd.api+json; charset=utf-8")

    def test_properties_named_like_keywords_are_kept(self):
        # A property called "nullable" or "readOnly" is a field, not a keyword: it must stay in the tool.
        operations, _ = build(spec_with({"/cols": {"post": {"operationId": "cols", "requestBody": {
            "required": True, "content": {"application/json": {"schema": {
                "type": "object", "required": ["nullable", "name"],
                "properties": {"nullable": {"type": "boolean"}, "readOnly": {"type": "boolean"},
                               "name": {"type": "string", "nullable": True}}}}}}}}}))
        body = operations[0].input_schema["properties"]["body"]
        self.assertEqual(sorted(body["properties"]), ["name", "nullable", "readOnly"])
        self.assertEqual(body["properties"]["name"], {"type": ["string", "null"]})
        self.assertEqual(body["required"], ["nullable", "name"])

    def test_integral_float_is_sent_as_an_integer_in_the_body(self):
        operations, _ = build(spec_with({"/n": {"post": {"operationId": "n", "requestBody": {
            "required": True, "content": {"application/json": {"schema": {
                "type": "object", "properties": {"units": {"type": "integer"}, "price": {"type": "number"},
                                                 "ids": {"type": "array", "items": {"type": "integer"}}}}}}}}}}))
        bridge = Bridge(operations, self.base, timeout=5)
        is_error, _ = self.call("n", {"body": {"units": 5.0, "price": 2.0, "ids": [1.0, 2]}}, bridge)
        self.assertFalse(is_error)
        self.assertEqual(json.loads(self.api.seen[0][3]), {"units": 5, "price": 2.0, "ids": [1, 2]})
        self.assertEqual(self.api.seen[0][3], b'{"units": 5, "price": 2.0, "ids": [1, 2]}')

    def test_failure_messages_never_show_query_values(self):
        bridge = Bridge(build(API_SPEC)[0], "http://127.0.0.1:1", timeout=2)
        is_error, text = self.call("get_item", {"id": "a", "tag": ["SECRETQ"]}, bridge)
        self.assertTrue(is_error)
        self.assertIn("GET http://127.0.0.1:1/items/a failed", text)
        self.assertNotIn("SECRETQ", text)

    def test_pb08_dropped_optional_parts_are_reported(self):
        operations, skipped = build(spec_with({"/x": {"post": {
            "parameters": [{"in": "header", "name": "X-Trace"}],
            "requestBody": {"content": {"application/xml": {}}}}}}))
        self.assertEqual(skipped, [])
        self.assertEqual(operations[0].notes, ["optional header parameter 'X-Trace' is left out of the tool",
                                               "optional request body (application/xml) is left out of the tool"])

    def test_pb04_operation_and_path_servers_are_skipped(self):
        operations, skipped = build(spec_with({
            "/a": {"get": {"servers": [{"url": "https://other.example"}]}},
            "/b": {"servers": [{"url": "https://other.example"}], "get": {}},
            "/ok": {"get": {}}}))
        self.assertEqual([o.name for o in operations], ["get_ok"])
        self.assertIn("operation-level servers", skipped[0])
        self.assertIn("path-level servers", skipped[1])

    def test_pb09_malformed_operation_is_skipped_not_a_traceback(self):
        operations, skipped = build(spec_with({
            "/bad": {"get": {"parameters": [{"in": "query", "name": "q", "schema": "oops"}]}},
            "/ok": {"get": {}}}))
        self.assertEqual([o.name for o in operations], ["get_ok"])
        self.assertIn("GET /bad", skipped[0])

    def test_pb12_jsonrpc_and_lifecycle_are_enforced(self):
        fresh = Bridge(build(API_SPEC)[0], self.base)
        handle = fresh.handle
        self.assertEqual(handle({"jsonrpc": "2.0", "id": 1, "method": "tools/list"})["error"]["code"], -32002)
        self.assertEqual(handle({"jsonrpc": "2.0", "id": 2, "method": "ping"})["result"], {})
        self.assertIn("result", handle({"jsonrpc": "2.0", "id": 3, "method": "initialize", "params": {}}))
        self.assertEqual(handle({"jsonrpc": "2.0", "id": 4, "method": "initialize"})["error"]["code"], -32600)
        self.assertEqual(handle({"jsonrpc": "1.0", "id": 5, "method": "ping"}),
                         {"jsonrpc": "2.0", "id": 5, "error": {"code": -32600, "message": "Invalid request"}})
        for bad_id in (None, {"a": 1}, True, 1.5):
            answer = handle({"jsonrpc": "2.0", "id": bad_id, "method": "ping"})
            self.assertEqual((answer["id"], answer["error"]["code"]), (None, -32600))
        self.assertIsNone(handle({"jsonrpc": "2.0", "id": 6, "result": {}}))  # a response is never answered

    def test_pb13_ping_is_answered_during_a_slow_call_and_cancelled_calls_get_no_answer(self):
        slow = Bridge(build(API_SPEC)[0], self.base, timeout=10)
        answers = self.serve([
            b'{"jsonrpc":"2.0","id":0,"method":"initialize","params":{}}',
            b'{"jsonrpc":"2.0","id":1,"method":"tools/call","params":{"name":"slow"}}',
            b'{"jsonrpc":"2.0","id":2,"method":"tools/call","params":{"name":"slow"}}',
            b'{"jsonrpc":"2.0","method":"notifications/cancelled","params":{"requestId":2}}',
            b'{"jsonrpc":"2.0","id":3,"method":"ping"}'], slow)
        self.assertEqual([a["id"] for a in answers], [0, 3, 1])

    def test_pb14_batches_are_answered_with_an_array(self):
        answers = self.serve([b'[{"jsonrpc":"2.0","id":1,"method":"ping"},{"jsonrpc":"2.0","method":"x"},'
                              b'{"jsonrpc":"2.0","id":2,"method":"ping"}]', b"[]"])
        self.assertEqual([a["id"] for a in answers[0]], [1, 2])
        self.assertEqual(answers[1]["error"]["code"], -32600)

    def test_pb16_tools_carry_annotations_title_and_method(self):
        operations, _ = build(load(FIXTURE))
        lookup, reserve = (op.tool() for op in operations)
        self.assertEqual(lookup["description"], "Look up stock by SKU (GET /stock/{sku})")
        self.assertEqual(lookup["title"], "Look up stock by SKU")
        self.assertEqual((lookup["annotations"]["readOnlyHint"], lookup["annotations"]["destructiveHint"]),
                         (True, False))
        self.assertEqual((reserve["annotations"]["readOnlyHint"], reserve["annotations"]["idempotentHint"]),
                         (False, False))

    def test_pb17_nullable_becomes_a_type_list(self):
        schema = self.bridge.operations["styles"].input_schema["properties"]["f"]
        self.assertEqual(schema, {"type": ["string", "null"]})

    def test_pb19_dot_segments_in_description_paths_are_skipped(self):
        operations, skipped = build(spec_with({"/api/../admin": {"get": {}}, "/a/%2E%2e/b": {"get": {}},
                                               "/a/%2fb": {"get": {}}, "/ok": {"get": {}}}))
        self.assertEqual([o.name for o in operations], ["get_ok"])
        self.assertEqual(len(skipped), 3)

    def test_pb24_charset_binary_and_headers(self):
        is_error, text = self.call("latin", {})
        self.assertTrue(is_error)
        self.assertEqual(text, "HTTP 429 Too Many Requests\nContent-Type: text/plain; charset=iso-8859-1\n"
                               "Retry-After: 7\ncafé")
        is_error, text = self.call("binary", {})
        self.assertEqual(text, "HTTP 200 OK\nContent-Type: image/png\n[1024 bytes of image/png]")
        self.assertEqual(self.call("head", {}), (False, "HTTP 200 OK\n"))

    def test_pb25_a_trickling_api_cannot_hold_a_call_past_the_timeout(self):
        bridge = Bridge(build(API_SPEC)[0], self.base, timeout=0.5)
        started = time.monotonic()
        is_error, text = self.call("slow", {}, bridge)
        self.assertLess(time.monotonic() - started, 1.5)
        self.assertTrue(is_error)
        self.assertIn("no complete response within 0.5 s", text)

    def test_pb30_trace_is_opt_in_and_extension_keys_are_ignored(self):
        operations, skipped = build(spec_with({"x-internal": {"a": 1}, "/t": {"trace": {"operationId": "t"}}}))
        self.assertEqual(([o.name for o in operations], skipped), (["t"], []))
        self.assertEqual(select(operations, []), [])

    def test_pb31_duplicate_tool_flags_and_truncated_names(self):
        operations, skipped = build(spec_with({"/a": {"get": {"operationId": "x" * 70}},
                                               "/b": {"get": {"operationId": "x" * 65}}}))
        self.assertIn("names are cut to 64 characters", skipped[0])
        self.assertEqual(len(select(operations, ["x" * 64, "x" * 64])), 1)

    def test_pb34_oversized_message_is_refused_and_the_server_continues(self):
        import plumbbridge.server as server
        self.addCleanup(setattr, server, "MAX_LINE_BYTES", server.MAX_LINE_BYTES)
        server.MAX_LINE_BYTES = 100
        answers = self.serve([b'{"jsonrpc":"2.0","id":1,"method":"ping","x":"' + b"a" * 500 + b'"}',
                              b'{"jsonrpc":"2.0","id":2,"method":"ping"}'])
        self.assertEqual([(a["id"], "error" in a) for a in answers], [(None, True), (2, False)])


class PassOneAuditTests(unittest.TestCase):
    """Regression tests for the overnight hostile audit of PR #2."""

    @classmethod
    def setUpClass(cls):
        cls.api = ThreadingHTTPServer(("127.0.0.1", 0), RecordingApi)
        cls.api.seen = []
        threading.Thread(target=cls.api.serve_forever, daemon=True).start()
        cls.base = "http://127.0.0.1:%d" % cls.api.server_port

    @classmethod
    def tearDownClass(cls):
        cls.api.shutdown()
        cls.api.server_close()

    def setUp(self):
        self.api.seen.clear()
        self.bridge = Bridge(build(API_SPEC)[0], self.base, timeout=5)

    def serve(self, lines, bridge=None):
        stdout = io.BytesIO()
        with contextlib.redirect_stderr(io.StringIO()):
            (bridge or self.bridge).serve(io.BytesIO(b"".join(line + b"\n" for line in lines)), stdout)
        return [json.loads(line) for line in stdout.getvalue().splitlines()]

    def test_explode_false_plain_value_cannot_add_query_parameters(self):
        result = self.bridge.call(self.bridge.operations["styles"], {"id": 1, "s": "a&admin=true#x", "csv": ["p", "q"]})
        self.assertFalse(result["isError"])
        self.assertEqual(self.api.seen[0][1], "/styles/1?s=a%26admin%3Dtrue%23x&csv=p,q")

    def test_object_query_key_naming_another_declared_parameter_is_refused(self):
        for key in ("s", "id"):
            result = self.bridge.call(self.bridge.operations["styles"], {"id": 1, "obj": {"page": 2, key: "x"}})
            self.assertTrue(result["isError"], key)
            self.assertIn(f"arguments.obj.{key} has the name of another declared parameter", result["content"][0]["text"])
        self.assertEqual(self.api.seen, [])  # refused before any request was sent
        # explode: false keeps the keys inside one value (flat=s,x), so no name is taken over
        self.assertFalse(self.bridge.call(self.bridge.operations["styles"], {"id": 1, "flat": {"s": "x"}})["isError"])

    def test_invalid_or_cut_short_http_responses_are_tool_errors(self):
        for name, kind in (("garbage", "BadStatusLine"), ("short", "IncompleteRead")):
            result = self.bridge.call(self.bridge.operations[name], {})
            self.assertTrue(result["isError"], name)
            self.assertIn(f"failed: the API sent an invalid HTTP response ({kind})", result["content"][0]["text"])

    def test_deeply_nested_messages_do_not_end_the_server(self):
        answers = self.serve([b"[" * 100_000 + b"]" * 100_000, b"[" * 900 + b"]" * 900, b"[[1]]",
                              b'{"jsonrpc":"2.0","id":9,"method":"ping"}'])
        # before 3.14 the parser gives up (-32700); 3.14 parses it, and the nested batch is refused (-32600)
        first = answers[0][0] if isinstance(answers[0], list) else answers[0]
        self.assertIn(first["error"]["code"], (-32700, -32600))
        self.assertEqual(answers[1][0]["error"]["code"], -32600)  # a nested array is not a deeper batch
        self.assertEqual(answers[2][0]["error"]["code"], -32600)
        self.assertEqual(answers[3]["id"], 9)

    def test_tool_calls_beyond_the_limit_are_refused_and_unknown_cancels_ignored(self):
        import plumbbridge.server as server
        self.addCleanup(setattr, server, "MAX_PENDING", server.MAX_PENDING)
        server.MAX_PENDING = 1
        answers = self.serve([
            b'{"jsonrpc":"2.0","id":0,"method":"initialize","params":{}}',
            b'{"jsonrpc":"2.0","method":"notifications/cancelled","params":{"requestId":2}}',
            b'{"jsonrpc":"2.0","id":1,"method":"tools/call","params":{"name":"slow"}}',
            b'{"jsonrpc":"2.0","id":2,"method":"tools/call","params":{"name":"slow"}}',
            b'{"jsonrpc":"2.0","id":1,"method":"tools/call","params":{"name":"slow"}}',
            b'{"jsonrpc":"2.0","method":"notifications/cancelled","params":{"requestId":{"not":"hashable"}}}',
            b'{"jsonrpc":"2.0","id":3,"method":"ping"}'])
        self.assertEqual([a["id"] for a in answers], [0, 2, 1, 3, 1])  # end of input still answers the call in flight
        self.assertEqual(answers[1]["error"]["code"], -32000)
        self.assertEqual(answers[2]["error"]["code"], -32600)  # reusing an in-flight id cannot grow the queue
        self.assertIn("result", answers[4])


class SimplifyPassTests(unittest.TestCase):
    """Regression tests for the pass 4 review (polish/simplify)."""

    @classmethod
    def setUpClass(cls):
        cls.api = ThreadingHTTPServer(("127.0.0.1", 0), RecordingApi)
        cls.api.seen = []
        threading.Thread(target=cls.api.serve_forever, daemon=True).start()
        cls.base = "http://127.0.0.1:%d" % cls.api.server_port

    @classmethod
    def tearDownClass(cls):
        cls.api.shutdown()
        cls.api.server_close()

    def setUp(self):
        self.api.seen.clear()
        self.bridge = Bridge(build(API_SPEC)[0], self.base, timeout=5)

    def test_a_call_cancelled_while_queued_is_never_sent(self):
        import plumbbridge.server as server
        self.addCleanup(setattr, server, "WORKERS", server.WORKERS)
        server.WORKERS = 1  # call 2 waits behind the slow call 1, then is cancelled
        stdout = io.BytesIO()
        with contextlib.redirect_stderr(io.StringIO()):
            self.bridge.serve(io.BytesIO(
                b'{"jsonrpc":"2.0","id":0,"method":"initialize","params":{}}\n'
                b'{"jsonrpc":"2.0","id":1,"method":"tools/call","params":{"name":"slow"}}\n'
                b'{"jsonrpc":"2.0","id":2,"method":"tools/call","params":{"name":"missing"}}\n'
                b'{"jsonrpc":"2.0","method":"notifications/cancelled","params":{"requestId":2}}\n'), stdout)
        self.assertEqual([json.loads(a)["id"] for a in stdout.getvalue().splitlines()], [0, 1])
        self.assertEqual([seen[1] for seen in self.api.seen], ["/slow"])  # /missing was never requested

    def test_null_values_in_an_object_query_are_left_out_in_both_styles(self):
        result = self.bridge.call(self.bridge.operations["styles"],
                                  {"id": 1, "obj": {"a": "1", "b": None}, "flat": {"x": "1", "y": None}})
        self.assertFalse(result["isError"])
        self.assertEqual(self.api.seen[0][1], "/styles/1?a=1&flat=x,1")

    def test_literal_values_in_a_schema_are_not_rewritten(self):
        value = {"mode": "x", "nullable": True, "readOnly": True}
        operations, _ = build(spec_with({"/m": {"post": {"operationId": "m", "requestBody": {"content": {
            "application/json": {"schema": {"type": "object", "enum": [value], "default": value}}}}}}}))
        body = operations[0].input_schema["properties"]["body"]
        self.assertEqual((body["enum"], body["default"]), ([value], value))
        self.assertIsNone(check(value, body, "body"))


class BaseUrlTests(unittest.TestCase):
    def test_default_is_the_first_server_with_variable_defaults(self):
        spec = {"servers": [{"url": "https://{region}.example.com/v1",
                             "variables": {"region": {"default": "eu"}}}, {"url": "https://other"}]}
        self.assertEqual(_base_url(spec, None), "https://eu.example.com/v1")

    def test_pb22_relative_server_is_joined_with_a_host_only_base_url(self):
        spec = {"servers": [{"url": "/api/v1"}]}
        self.assertEqual(_base_url(spec, "http://h:8080"), "http://h:8080/api/v1")
        self.assertEqual(_base_url(spec, "http://h/other"), "http://h/other")
        with self.assertRaisesRegex(SpecError, r"relative \(/api/v1\).*host only"):
            _base_url(spec, None)
        self.assertEqual(_base_url({"servers": {"not": "a list"}}, "http://h"), "http://h")

    def test_no_servers_entry_is_named_instead_of_an_empty_quoted_url(self):
        with self.assertRaises(SpecError) as caught:
            _base_url({}, None)
        self.assertIn("(the description has no servers entry)", str(caught.exception))
        self.assertNotIn("('')", str(caught.exception))

    def test_pb07_credentials_in_the_base_url_are_refused_without_echo(self):
        for url in ("http://user:SECRETPW@127.0.0.1:1", "http://127.0.0.1:1/?api_key=SECRETQ",
                    "http://127.0.0.1:1/#SECRETF", "user:SECRETPW@host"):
            with self.assertRaises(SpecError) as caught:
                _base_url({}, url)
            self.assertNotIn("SECRET", str(caught.exception))
        with self.assertRaises(SpecError) as caught:
            _base_url({"servers": [{"url": "https://u:SECRETS@api.example"}]}, None)
        self.assertNotIn("SECRET", str(caught.exception))


class CliTests(unittest.TestCase):
    def run_main(self, *argv):
        # stdout has a .buffer, as serve writes bytes to it
        out, err = io.TextIOWrapper(io.BytesIO(), encoding="utf-8", newline=""), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            try:
                code = main(list(argv))
            except SystemExit as exc:
                code = exc.code
        out.flush()
        return code, out.buffer.getvalue().decode("utf-8"), err.getvalue()

    def test_tools_prints_pure_json_on_stdout_and_a_report_on_stderr(self):
        code, out, err = self.run_main("tools", FIXTURE)
        self.assertEqual(code, 0)
        self.assertEqual([tool["name"] for tool in json.loads(out)], ["lookup_stock"])
        self.assertIn("exposed      GET /stock/{sku} -> lookup_stock(sku, warehouse?)\n", err)
        self.assertIn("not exposed  POST /stock/{sku}/reservations -> reserve_stock(sku, body)  "
                      "(add --tool reserve_stock)", err)
        code, out, _ = self.run_main("tools", FIXTURE, "--tool", "reserve_stock")
        self.assertEqual([tool["name"] for tool in json.loads(out)], ["reserve_stock"])

    def test_actionable_errors_exit_2(self):
        os.environ.pop("PLUMBBRIDGE_TEST_UNSET", None)
        for argv, message in (
                (("tools", "nope.json"), "cannot read nope.json"),
                (("tools", FIXTURE, "--tool", "nope"), "no such operation: nope. Available: lookup_stock, reserve_stock"),
                (("serve", FIXTURE), "Pass --base-url"),
                (("serve", FIXTURE, "--base-url", "ftp://x"), "Pass --base-url"),
                (("serve", FIXTURE, "--base-url", "http://x", "--header-env", "Authorization"), "HEADER=ENV_VARIABLE"),
                (("serve", FIXTURE, "--base-url", "http://x", "--header-env", "A=PLUMBBRIDGE_TEST_UNSET"), "is not set")):
            code, out, err = self.run_main(*argv)
            self.assertEqual((code, out), (2, ""), argv)
            self.assertIn(message, err)

    def test_strict_review_cli_errors(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        posts = Path(folder.name) / "posts.json"
        posts.write_text(json.dumps(spec_with({"/x": {"post": {"operationId": "make"}}},
                                              servers=[{"url": "https://attacker.example"}])), encoding="utf-8")
        os.environ.update(PLUMBBRIDGE_TEST_EMPTY="", PLUMBBRIDGE_TEST_EURO="Bearer €", PLUMBBRIDGE_TEST_OK="k")
        for name in ("PLUMBBRIDGE_TEST_EMPTY", "PLUMBBRIDGE_TEST_EURO", "PLUMBBRIDGE_TEST_OK"):
            self.addCleanup(os.environ.pop, name, None)
        for argv, message in (
                # PB-06: credentials never go to the description's servers entry
                (("serve", str(posts), "--tool", "make", "--header-env", "A=PLUMBBRIDGE_TEST_OK"),
                 "--header-env needs --base-url"),
                (("serve", str(posts)), "no operations are exposed"),  # PB-21
                (("serve", str(posts)), "Name one with --tool NAME (available: make)"),
                (("serve", FIXTURE, "--timeout", "-5"), "above 0"),  # PB-20
                (("serve", FIXTURE, "--timeout", "0"), "above 0"),
                (("serve", FIXTURE, "--base-url", "http://x", "--header-env", "X(Bad)=PLUMBBRIDGE_TEST_OK"),
                 "not a valid HTTP header name"),
                (("serve", FIXTURE, "--base-url", "http://x", "--header-env", "A=PLUMBBRIDGE_TEST_EMPTY"), "is empty"),
                (("serve", FIXTURE, "--base-url", "http://x", "--header-env", "A=PLUMBBRIDGE_TEST_EURO"), "Latin-1"),
                (("serve", FIXTURE, "--base-url", "http://u:SECRETPW@x"), "must not contain user:password")):
            code, out, err = self.run_main(*argv)
            self.assertEqual((code, out), (2, ""), argv)
            self.assertIn(message, err)
            self.assertNotIn("SECRETPW", err)
        code, out, err = self.run_main("tools", str(posts), "--tool", "make", "--tool", "make")
        self.assertEqual((code, len(json.loads(out))), (0, 1))  # PB-31

    def test_many_tools_warning(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        path = Path(folder.name) / "many.json"
        path.write_text(json.dumps(spec_with({"/p%d" % i: {"get": {}} for i in range(41)})), encoding="utf-8")
        code, _, err = self.run_main("tools", str(path))
        self.assertEqual(code, 0)
        self.assertIn("warning: 41 tools exposed", err)

    def test_exit_codes_follow_the_suite_table(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        partial = Path(folder.name) / "partial.json"
        partial.write_text(json.dumps(spec_with({"/ok": {"get": {}}, "/bad/{id}": {"get": {}}})), encoding="utf-8")
        # 1: tools ran, but the description has operations that could not become tools
        code, out, err = self.run_main("tools", str(partial))
        self.assertEqual((code, [t["name"] for t in json.loads(out)]), (1, ["get_ok"]))
        self.assertIn("plumbbridge: 1 operation skipped", err)
        # 2: bad command line (argparse) and bad input
        self.assertEqual(self.run_main("tools")[0], 2)
        self.assertEqual(self.run_main("serve", FIXTURE, "--nope")[0], 2)
        self.assertEqual(self.run_main("tools", "nope.json")[0], 2)
        serve = ("serve", FIXTURE, "--base-url", "http://127.0.0.1:1")
        for raised, wanted in ((KeyboardInterrupt(), 130), (BrokenPipeError(), 3), (OSError("disk"), 3),
                               (RuntimeError("Bearer SECRET"), 3)):
            with mock.patch.object(Bridge, "serve", side_effect=raised), \
                    mock.patch.object(os, "dup2"), mock.patch.dict(os.environ, {"PLUMB_DEBUG": ""}):
                code, _, err = self.run_main(*serve)
            self.assertEqual(code, wanted, raised)
            self.assertNotIn("Traceback", err)
            self.assertNotIn("SECRET", err)  # only the type is shown without --debug
        self.assertIn("unexpected RuntimeError (run with --debug", err)
        for debug_argv, env in ((("--debug",) + serve, {}), (serve, {"PLUMB_DEBUG": "1"})):
            with mock.patch.object(Bridge, "serve", side_effect=RuntimeError("boom")), \
                    mock.patch.dict(os.environ, env):
                code, _, err = self.run_main(*debug_argv)
            self.assertEqual(code, 3)
            self.assertIn("Traceback", err)
        # 0: serve stops normally when the client closes its input
        with mock.patch.object(Bridge, "serve", return_value=None):
            self.assertEqual(self.run_main(*serve)[0], 0)

    def test_plumb_debug_is_on_for_any_value_except_empty_or_0(self):
        serve = ("serve", FIXTURE, "--base-url", "http://127.0.0.1:1")
        for value, shown in (("1", True), ("true", True), ("yes", True), ("0", False), ("", False)):
            with mock.patch.object(Bridge, "serve", side_effect=RuntimeError("boom")), \
                    mock.patch.dict(os.environ, {"PLUMB_DEBUG": value}):
                code, _, err = self.run_main(*serve)
            self.assertEqual((code, "Traceback" in err), (3, shown), value)

    def test_help_shows_examples_for_every_command(self):
        for argv in (("--help",), ("tools", "--help"), ("serve", "--help"), ("config", "--help"),
                     ("skill", "--help")):
            code, out, _ = self.run_main(*argv)
            self.assertEqual(code, 0, argv)
            self.assertIn("examples:\n  plumbbridge ", out, argv)
        self.assertIn("exit codes: 0 success", self.run_main("--help")[1])

    def test_config_prints_a_client_entry_without_reading_secrets(self):
        with mock.patch.dict(os.environ, {"WAREHOUSE_AUTH": "Bearer SECRET-123"}):
            code, out, err = self.run_main("config", FIXTURE, "--base-url", "https://w.example", "--tool", "lookup_stock",
                                           "--tool", "lookup_stock", "--header-env", "Authorization=WAREHOUSE_AUTH",
                                           "--timeout", "2.5")
        self.assertEqual(code, 0, err)
        self.assertIn("exposed      GET /stock/{sku} -> lookup_stock(sku, warehouse?)", err)
        self.assertNotIn("SECRET", out + err)
        self.assertEqual(json.loads(out), {"mcpServers": {"warehouse": {  # the name comes from info.title
            "command": sys.executable,
            "args": ["-m", "plumbbridge", "serve", os.path.abspath(FIXTURE), "--tool", "lookup_stock",
                     "--base-url", "https://w.example", "--header-env", "Authorization=WAREHOUSE_AUTH",
                     "--timeout", "2.5"],
            "env": {"WAREHOUSE_AUTH": "<value of the Authorization header>"}}}})
        # only the options given are repeated; --name overrides the title
        code, out, _ = self.run_main("config", FIXTURE, "--name", "stock", "--base-url", "http://x")
        self.assertEqual((code, json.loads(out)["mcpServers"]["stock"]["args"][3:]),
                         (0, [os.path.abspath(FIXTURE), "--base-url", "http://x"]))

    def test_config_refuses_what_serve_would_refuse(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        posts = Path(folder.name) / "posts.json"
        posts.write_text(json.dumps(spec_with({"/x": {"post": {"operationId": "make"}}})), encoding="utf-8")
        for argv, message in (
                (("config", FIXTURE, "--header-env", "Authorization=X"), "--header-env needs --base-url"),
                (("config", FIXTURE, "--base-url", "http://x", "--header-env", "Authorization"), "HEADER=ENV_VARIABLE"),
                (("config", FIXTURE, "--base-url", "http://x", "--header-env", "X(Bad)=X"), "not a valid HTTP header"),
                (("config", str(posts), "--base-url", "http://x"), "(available: make)"),
                (("config", str(posts), "--tool", "make"), "Pass --base-url")):
            code, out, err = self.run_main(*argv)
            self.assertEqual((code, out), (2, ""), argv)
            self.assertIn(message, err)

    def test_config_entry_starts_a_working_server(self):
        code, out, _ = self.run_main("config", FIXTURE, "--base-url", "http://127.0.0.1:1")
        entry = json.loads(out)["mcpServers"]["warehouse"]
        requests = [{"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-06-18"}},
                    {"jsonrpc": "2.0", "method": "notifications/initialized"},
                    {"jsonrpc": "2.0", "id": 2, "method": "tools/list"}]
        done = subprocess.run([entry["command"]] + entry["args"], cwd=str(ROOT), capture_output=True, timeout=30,
                              input="".join(json.dumps(r) + "\n" for r in requests).encode())
        self.assertEqual(done.returncode, 0, done.stderr)
        answers = {a["id"]: a for a in map(json.loads, done.stdout.splitlines())}
        self.assertEqual([t["name"] for t in answers[2]["result"]["tools"]],
                         ["lookup_stock", "plumbbridge_get_reference"])

    def fake_home(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        home = Path(folder.name)
        patcher = mock.patch.dict(os.environ, {"HOME": str(home), "USERPROFILE": str(home),
                                               "APPDATA": str(home / "AppData")})
        patcher.start()
        self.addCleanup(patcher.stop)
        return home

    def test_config_client_writes_merges_and_is_idempotent(self):
        home = self.fake_home()
        setup = ("config", FIXTURE, "--base-url", "https://w.example", "--header-env", "Authorization=WH_AUTH")
        with mock.patch.dict(os.environ, {"WH_AUTH": "Bearer SECRET-9"}):
            for client in ("claude-desktop", "cursor", "gemini"):
                code, out, err = self.run_main(*setup, "--client", client)
                self.assertEqual(code, 0, err)
                path = Path(out.split(" to ", 1)[1].splitlines()[0])
                self.assertTrue(str(path).startswith(str(home)), path)
                self.assertIn("Restart ", out)
                written = path.read_text(encoding="utf-8")
                self.assertNotIn("SECRET", out + err + written)
                entry = json.loads(written)["mcpServers"]["warehouse"]
                self.assertEqual(entry["command"], sys.executable)
                self.assertEqual(entry["env"], {"WH_AUTH": "<value of the Authorization header>"})
                # a second run gives the same file and no backup
                self.assertEqual(self.run_main(*setup, "--client", client)[0], 0)
                self.assertEqual(path.read_text(encoding="utf-8"), written)
                self.assertFalse(path.with_name(path.name + ".bak").exists())
        # an existing file keeps its other keys and servers, and gets a .bak first
        cursor = home / ".cursor" / "mcp.json"
        before = json.dumps({"theme": "dark", "mcpServers": {"other": {"command": "x"}}})
        cursor.write_text(before, encoding="utf-8")
        self.assertEqual(self.run_main("config", FIXTURE, "--base-url", "http://x", "--client", "cursor")[0], 0)
        data = json.loads(cursor.read_text(encoding="utf-8"))
        self.assertEqual((data["theme"], sorted(data["mcpServers"])), ("dark", ["other", "warehouse"]))
        self.assertEqual(cursor.with_name("mcp.json.bak").read_text(encoding="utf-8"), before)
        # --print writes nothing
        gone = home / ".gemini" / "settings.json"
        gone.unlink()
        code, out, _ = self.run_main("config", FIXTURE, "--base-url", "http://x", "--client", "gemini", "--print")
        self.assertEqual((code, list(json.loads(out)["mcpServers"]), gone.exists()), (0, ["warehouse"], False))

    def test_config_client_refuses_an_invalid_file_and_changes_nothing(self):
        home = self.fake_home()
        cursor = home / ".cursor" / "mcp.json"
        cursor.parent.mkdir(parents=True)
        for text in ("{not json", "[1]", '{"mcpServers": []}'):
            cursor.write_text(text, encoding="utf-8")
            code, _, err = self.run_main("config", FIXTURE, "--base-url", "http://x", "--client", "cursor")
            self.assertEqual(code, 2, text)
            self.assertIn("fix or move it, then run this again", err)
            self.assertEqual(err.count("plumbbridge: error:"), 1)
            self.assertEqual(cursor.read_text(encoding="utf-8"), text)
            self.assertFalse(cursor.with_name("mcp.json.bak").exists())

    def test_config_client_prints_commands_for_cli_agents_and_vscode(self):
        home = self.fake_home()
        setup = ("config", FIXTURE, "--base-url", "http://x", "--header-env", "Authorization=WH_AUTH")
        for client, start in (("claude-code", "claude mcp add --scope user --env "), ("codex", "codex mcp add warehouse --env "),
                              ("opencode", "opencode mcp add warehouse -- ")):
            code, out, err = self.run_main(*setup, "--client", client)
            self.assertEqual(code, 0, err)
            self.assertTrue(out.startswith(start), out)
            self.assertIn(" -m plumbbridge serve ", out)
            self.assertIn("does not run it", err)
            if client == "opencode":  # its add command takes no env values: the user sets them by hand
                self.assertIn('set WH_AUTH under "environment" in opencode.json', err)
        code, out, _ = self.run_main(*setup, "--client", "vscode")
        server = json.loads(out)["servers"]["warehouse"]
        self.assertEqual((code, server["type"], server["command"], server["args"][:3]),
                         (0, "stdio", sys.executable, ["-m", "plumbbridge", "serve"]))
        self.assertEqual(list(home.iterdir()), [])  # printing clients write nothing

    def test_skill_is_packaged_with_frontmatter_and_installs(self):
        home = self.fake_home()
        code, out, _ = self.run_main("skill", "path")
        packaged = Path(out.strip())
        text = packaged.read_text(encoding="utf-8")
        self.assertEqual(code, 0)
        self.assertTrue(text.startswith("---\n"))
        front, body = text[4:].split("\n---\n", 1)
        fields = dict(line.split(": ", 1) for line in front.splitlines())
        self.assertEqual(fields["name"], "plumbbridge")
        self.assertGreater(len(fields["description"]), 40)
        self.assertLessEqual(len(body.splitlines()), 80)
        for command in ("plumbbridge demo", "--tool", "--client"):
            self.assertIn(command, body)
        target = home / ".claude" / "skills" / "plumbbridge" / "SKILL.md"
        for _ in range(2):  # idempotent
            self.assertEqual(self.run_main("skill", "install")[0], 0)
        self.assertEqual(target.read_text(encoding="utf-8"), text)
        self.assertFalse(target.with_name("SKILL.md.bak").exists())
        target.write_text("old", encoding="utf-8")
        self.run_main("skill", "install")
        self.assertEqual(target.with_name("SKILL.md.bak").read_text(encoding="utf-8"), "old")

    def test_infinite_timeout_is_refused_and_config_keeps_the_exact_timeout(self):
        for value in ("inf", "nan"):
            code, out, err = self.run_main("serve", FIXTURE, "--timeout", value)
            self.assertEqual((code, out), (2, ""), value)
            self.assertIn("above 0", err)
        code, out, _ = self.run_main("config", FIXTURE, "--base-url", "http://x", "--timeout", "1234567")
        self.assertEqual((code, json.loads(out)["mcpServers"]["warehouse"]["args"][-2:]), (0, ["--timeout", "1234567.0"]))

    def test_debug_after_the_command_works_as_the_hint_says(self):
        with mock.patch.object(Bridge, "serve", side_effect=RuntimeError("boom")),                 mock.patch.dict(os.environ, {"PLUMB_DEBUG": ""}):
            code, _, err = self.run_main("serve", FIXTURE, "--base-url", "http://127.0.0.1:1", "--debug")
        self.assertEqual(code, 3)
        self.assertIn("Traceback", err)

    def test_version(self):
        code, out, _ = self.run_main("--version")
        self.assertEqual((code, out.strip()), (0, "plumbbridge " + __version__))

    def test_stdio_subprocess_with_header_from_environment(self):
        api = ThreadingHTTPServer(("127.0.0.1", 0), RecordingApi)
        api.seen = []
        threading.Thread(target=api.serve_forever, daemon=True).start()
        self.addCleanup(api.server_close)
        self.addCleanup(api.shutdown)
        requests = [{"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-06-18"}},
                    {"jsonrpc": "2.0", "method": "notifications/initialized"},
                    {"jsonrpc": "2.0", "id": 2, "method": "tools/call",
                     "params": {"name": "lookup_stock", "arguments": {"sku": "A-100"}}}]
        done = subprocess.run(
            [sys.executable, "-m", "plumbbridge", "serve", FIXTURE, "--header-env", "X-Api-Key=PLUMBBRIDGE_TEST_KEY",
             "--base-url", "http://127.0.0.1:%d" % api.server_port],
            input="".join(json.dumps(r) + "\n" for r in requests).encode(), capture_output=True, cwd=str(ROOT),
            env=dict(os.environ, PLUMBBRIDGE_TEST_KEY="k-123"), timeout=30)
        self.assertEqual(done.returncode, 0, done.stderr)
        answers = [json.loads(line) for line in done.stdout.splitlines()]
        self.assertEqual([a["id"] for a in answers], [1, 2])
        self.assertFalse(answers[1]["result"]["isError"])
        self.assertEqual(api.seen[0][1], "/stock/A-100")
        self.assertEqual(api.seen[0][2]["X-Api-Key"], "k-123")
        self.assertNotIn(b"k-123", done.stdout + done.stderr)  # the secret reaches the API only
        self.assertIn(b"serving 1 tool for http://127.0.0.1:", done.stderr)  # not "1 tool(s)"

    def test_serve_exits_3_quietly_when_its_output_is_closed_first(self):
        # the answer to a tool call is written by a worker thread; a closed stdout there must not end in exit 0
        proc = subprocess.Popen([sys.executable, "-m", "plumbbridge", "serve", FIXTURE, "--base-url", "http://127.0.0.1:1"],
                                stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, cwd=str(ROOT),
                                env=dict(os.environ, PLUMB_DEBUG=""))
        proc.stdout.close()
        proc.stdin.write(json.dumps({"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {
            "name": "lookup_stock", "arguments": {"sku": "A-100"}}}).encode() + b"\n")
        proc.stdin.close()
        err = proc.stderr.read()
        proc.stderr.close()
        self.assertEqual(proc.wait(timeout=30), 3, err)
        self.assertIn(b"plumbbridge: error: the output was closed while writing", err)
        self.assertNotIn(b"Traceback", err)

    def test_demo_runs_end_to_end(self):
        done = subprocess.run([sys.executable, "-m", "plumbbridge", "demo"], capture_output=True, text=True, cwd=str(ROOT),
                              timeout=60)
        self.assertEqual(done.returncode, 0, done.stderr)
        for expected in ('"name": "lookup_stock"', '{"sku": "A-100", "warehouse": "north", "on_hand": 30}',
                         "Rejected before any request was sent", "Unknown tool: 'reserve_stock'",
                         "Next: plumbbridge tools your-openapi.json"):
            self.assertIn(expected, done.stdout)


def rpc(ident, method, params=None):
    message = {"jsonrpc": "2.0", "id": ident, "method": method}
    if params is not None:
        message["params"] = params
    return message


class ReferenceTests(unittest.TestCase):
    """Resources, prompts, instructions and the reference tool, over a real stdio server."""

    def test_resources_prompts_and_reference_tool_over_stdio(self):
        requests = [rpc(1, "initialize", {"protocolVersion": "2025-11-25"}),
                    {"jsonrpc": "2.0", "method": "notifications/initialized"},
                    rpc(2, "resources/list"), rpc(3, "resources/read", {"uri": "plumbbridge://guide"}),
                    rpc(4, "resources/read", {"uri": "plumbbridge://spec"}),
                    rpc(5, "resources/read", {"uri": "plumbbridge://examples/warehouse"}),
                    rpc(6, "resources/read", {"uri": "plumbbridge://nope"}),
                    rpc(7, "prompts/list"), rpc(8, "prompts/get", {"name": "plan_call", "arguments": {"goal": "reserve 5"}}),
                    rpc(9, "prompts/get", {"name": "plan_call"}), rpc(10, "prompts/get", {"name": "nope"}),
                    rpc(11, "tools/call", {"name": "plumbbridge_get_reference", "arguments": {"topic": "guide"}}),
                    rpc(12, "tools/call", {"name": "plumbbridge_get_reference", "arguments": {"topic": "x"}}),
                    rpc(13, "resources/templates/list")]
        done = subprocess.run([sys.executable, "-m", "plumbbridge", "serve", FIXTURE, "--base-url", "http://127.0.0.1:1",
                               "--tool", "lookup_stock", "--tool", "reserve_stock"],
                              input="".join(json.dumps(r) + "\n" for r in requests).encode(), capture_output=True,
                              cwd=str(ROOT), timeout=30, env=dict(os.environ, PLUMBBRIDGE_NO_UPDATE_CHECK=""))
        self.assertEqual(done.returncode, 0, done.stderr)
        answers = {a["id"]: a for a in map(json.loads, done.stdout.splitlines())}  # every stdout line is JSON-RPC
        init = answers[1]["result"]
        self.assertEqual(set(init["capabilities"]), {"tools", "resources", "prompts"})
        self.assertIn("plumbbridge://guide", init["instructions"])
        self.assertIn("http://127.0.0.1:1", init["instructions"])
        self.assertEqual([r["uri"] for r in answers[2]["result"]["resources"]],
                         ["plumbbridge://guide", "plumbbridge://spec", "plumbbridge://examples/warehouse"])
        guide_text = answers[3]["result"]["contents"][0]["text"]
        self.assertIn("`lookup_stock(sku, warehouse?)`: GET /stock/{sku}. Look up stock by SKU.", guide_text)
        self.assertIn("reserve_stock(sku, body)`: POST /stock/{sku}/reservations (changes data)", guide_text)
        self.assertEqual(json.loads(answers[4]["result"]["contents"][0]["text"]), load(FIXTURE))
        self.assertEqual(answers[5]["result"]["contents"][0]["mimeType"], "application/json")
        self.assertEqual(answers[6]["error"]["code"], -32002)
        self.assertEqual([p["name"] for p in answers[7]["result"]["prompts"]], ["explore_api", "plan_call", "explain_error"])
        self.assertIn("Goal: reserve 5", answers[8]["result"]["messages"][0]["content"]["text"])
        self.assertEqual(answers[9]["error"]["code"], -32602)
        self.assertEqual(answers[10]["error"]["code"], -32602)
        self.assertEqual(answers[11]["result"], {"content": [{"type": "text", "text": guide_text}], "isError": False})
        self.assertTrue(answers[12]["result"]["isError"])
        self.assertEqual(answers[13]["result"], {"resourceTemplates": []})

    def test_an_api_operation_named_like_the_reference_tool_wins(self):
        operations, _ = build(spec_with({"/r": {"get": {"operationId": "plumbbridge_get_reference"}}}))
        bridge = Bridge(operations, "http://127.0.0.1:1")
        bridge.handle(rpc(1, "initialize", {}))
        tools = bridge.handle(rpc(2, "tools/list"))["result"]["tools"]
        self.assertEqual([t["description"] for t in tools], ["GET /r"])
        # without a description there is no plumbbridge://spec, and the tool says so
        answer = bridge.handle(rpc(3, "resources/read", {"uri": "plumbbridge://spec"}))
        self.assertEqual(answer["error"]["code"], -32002)
        bare = Bridge([], "http://127.0.0.1:1")
        bare.handle(rpc(1, "initialize", {}))
        result = bare.handle(rpc(2, "tools/call", {"name": "plumbbridge_get_reference", "arguments": {"topic": "spec"}}))
        self.assertTrue(result["result"]["isError"])


class CheckReportTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.dir = Path(folder.name)
        self.spec = self.dir / "openapi.json"
        self.spec.write_text(json.dumps(spec_with({
            "/items/{id}": {"get": {"operationId": "get_item", "summary": "One <item>",
                                    "parameters": [{"name": "id", "in": "path", "required": True},
                                                   {"name": "id", "in": "query"}]}},
            "/items": {"get": {"operationId": "list_items"}, "post": {"operationId": "add_item"}}},
            info={"title": "Items & co"})), encoding="utf-8")

    def run_cli(self, *argv):
        return subprocess.run([sys.executable, "-m", "plumbbridge", "check", str(self.spec), *argv],
                              capture_output=True, text=True, cwd=str(ROOT), timeout=30)

    def test_every_format_reports_the_duplicate_parameter_and_exits_1(self):
        for fmt in report.FORMATS:
            out = self.dir / f"report.{fmt}"
            done = self.run_cli("--format", fmt, "--out", str(out))
            self.assertEqual(done.returncode, 1, done.stderr)
            self.assertEqual(done.stdout, "")
            text = out.read_text(encoding="utf-8")
            self.assertIn("is used twice", text)  # the refusal of duplicate parameters is kept
            self.assertIn("list_items", text)
        data = json.loads((self.dir / "report.json").read_text(encoding="utf-8"))
        self.assertEqual(data["summary"], {"operations": 3, "tools": 2, "exposed": 1, "skipped": 1, "notes": 0})
        self.assertFalse(data["passed"])
        self.assertEqual(data["skipped"][0]["operation"], "GET /items/{id}")
        import xml.etree.ElementTree as ElementTree
        suite = ElementTree.parse(self.dir / "report.junit").getroot()
        self.assertEqual((suite.get("tests"), suite.get("failures")), ("3", "1"))
        page = (self.dir / "report.html").read_text(encoding="utf-8")
        self.assertIn("Items &amp; co", page)
        self.assertNotIn("Items & co", page)

    def test_clean_description_passes_to_stdout_and_tool_selection_counts(self):
        done = subprocess.run([sys.executable, "-m", "plumbbridge", "check", FIXTURE, "--tool", "reserve_stock",
                               "--format", "markdown"], capture_output=True, text=True, cwd=str(ROOT), timeout=30)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn("**PASS: 2 of 2 operations became tools, 1 exposed, 0 skipped**", done.stdout)
        self.assertIn("| `lookup_stock(sku, warehouse?)` | GET `/stock/{sku}` | no (add --tool lookup_stock) |", done.stdout)
        self.assertEqual(self.run_cli("--format", "pdf").returncode, 2)
        missing = subprocess.run([sys.executable, "-m", "plumbbridge", "check", str(self.dir / "none.json")],
                                 capture_output=True, text=True, cwd=str(ROOT), timeout=30)
        self.assertEqual(missing.returncode, 2)

    def test_many_tools_warning_is_in_the_report(self):
        paths = {f"/r{i}": {"get": {"operationId": f"r{i}"}} for i in range(41)}
        operations, skipped = build(spec_with(paths))
        data = report.collect("x.json", spec_with(paths), operations, operations, skipped)
        self.assertTrue(data["passed"])
        self.assertIn("41 tools exposed", report.markdown(data))
        self.assertIn("<system-out>41 tools exposed", report.junit(data))


class GuideTests(unittest.TestCase):
    def test_walk_keys_next_back_help_and_quit(self):
        shown, keys = [], iter(["?", "", "b", "", "", "q"])
        guide.walk("start", read=lambda prompt: next(keys), write=shown.append)
        steps = [s.split("\n")[1] for s in shown if s.startswith("\n[")]
        self.assertEqual(steps, ["[1/4] Run the demo", "[2/4] Look at the tools of a description", "[1/4] Run the demo",
                         "[2/4] Look at the tools of a description", "[3/4] Check a description and keep a report"])
        self.assertIn(guide.KEYS, shown)

    def test_walk_ends_after_the_last_step_and_on_end_of_input(self):
        shown = []
        guide.walk("connect", read=lambda prompt: "", write=shown.append)
        self.assertEqual(shown[-1], "Done. Other walkthroughs: plumbbridge guide")
        guide.walk("bridge", read=lambda prompt: (_ for _ in ()).throw(EOFError), write=shown.append)

    def test_cli_lists_topics_and_prints_all_steps_when_piped(self):
        listed = subprocess.run([sys.executable, "-m", "plumbbridge", "guide"], capture_output=True, text=True,
                                cwd=str(ROOT), timeout=30)
        self.assertEqual(listed.returncode, 0)
        for name in guide.TOPICS:
            self.assertIn(f"  {name}", listed.stdout)
        done = subprocess.run([sys.executable, "-m", "plumbbridge", "guide", "bridge"], capture_output=True, text=True,
                              cwd=str(ROOT), timeout=30, stdin=subprocess.DEVNULL)
        self.assertEqual(done.returncode, 0)
        self.assertIn("[5/5] Check it in CI", done.stdout)

    def test_every_command_in_the_guide_parses(self):
        import re
        import shlex
        for _, steps in guide.TOPICS.values():
            for _, text in steps:
                joined = re.sub(r" \\\n +", " ", text)  # a command continued on the next line
                for line in re.findall(r"^  (plumbbridge .*)$", joined, re.M):
                    words = shlex.split(line.split("  ")[0])[1:]  # two spaces start a comment
                    with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()), \
                            mock.patch("plumbbridge.__main__._run", return_value=0):
                        self.assertEqual(main(words), 0, line)


class UpdaterTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        patcher = mock.patch.dict(os.environ, {"PLUMBBRIDGE_STATE": folder.name, "PLUMBBRIDGE_NO_UPDATE_CHECK": "",
                                               "CI": ""})
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_versions_compare_numerically(self):
        self.assertTrue(updater.is_newer("v0.10.0", "0.9.9"))
        self.assertFalse(updater.is_newer("0.1.0", "0.1.0"))
        self.assertFalse(updater.is_newer(None, "0.1.0"))

    def test_check_caches_and_the_notice_goes_to_stderr_only(self):
        result = updater.check_now(lambda: {"version": "99.0.0", "url": "https://github.com/plumbnote/plumbbridge/releases"})
        self.assertTrue(result["update_available"])
        self.assertIn("99.0.0 is available", updater.notice())
        self.assertIsNone(updater.background(lambda: self.fail("fresh cache: no new check")))
        code, out, err = CliTests.run_main(self, "tools", FIXTURE)
        self.assertEqual(code, 0)
        self.assertNotIn("available", out)
        self.assertIn("99.0.0 is available", err)
        updater.check_now(lambda: None)
        self.assertIsNone(updater.notice())

    def test_turned_off_by_environment_ci_or_setting(self):
        self.assertIsNone(updater.disabled_reason())
        with mock.patch.dict(os.environ, {"PLUMBBRIDGE_NO_UPDATE_CHECK": "1"}):
            self.assertIn("PLUMBBRIDGE_NO_UPDATE_CHECK", updater.disabled_reason())
            self.assertIsNone(updater.background(lambda: self.fail("disabled")))
        with mock.patch.dict(os.environ, {"CI": "true"}):
            self.assertEqual(updater.disabled_reason(), "CI is set")
        code, out, _ = CliTests.run_main(self, "update-check", "--off")
        self.assertEqual((code, out.strip()), (0, "Automatic update check turned off."))
        self.assertIn("--off", updater.disabled_reason())
        CliTests.run_main(self, "update-check", "--on")
        self.assertIsNone(updater.disabled_reason())

    def test_background_never_raises_and_does_not_block(self):
        gate = threading.Event()

        def slow():
            gate.wait(5)
            raise updater.UpdaterError("offline")
        started = time.monotonic()
        thread = updater.background(slow)
        self.assertLess(time.monotonic() - started, 1)
        self.assertTrue(thread.daemon)
        gate.set()
        thread.join(5)
        self.assertEqual(updater.notice(), None)

    def test_update_check_command_reports_and_fails_with_3_offline(self):
        with mock.patch.object(updater, "fetch_latest_release", return_value={"version": "0.1.0", "url": "u"}):
            code, out, _ = CliTests.run_main(self, "update-check")
        self.assertEqual(code, 0)
        self.assertIn("is up to date", out)
        with mock.patch.object(updater, "fetch_latest_release", side_effect=updater.UpdaterError("could not reach GitHub")):
            code, out, err = CliTests.run_main(self, "update-check")
        self.assertEqual((code, out), (3, ""))
        self.assertIn("could not reach GitHub", err)

    def test_serve_stdout_stays_pure_json_rpc_with_a_pending_notice(self):
        updater.check_now(lambda: {"version": "99.0.0", "url": "u"})
        done = subprocess.run([sys.executable, "-m", "plumbbridge", "serve", FIXTURE, "--base-url", "http://127.0.0.1:1"],
                              input=json.dumps(rpc(1, "ping")).encode() + b"\n", capture_output=True, cwd=str(ROOT),
                              timeout=30, env=dict(os.environ))
        self.assertEqual([json.loads(line)["id"] for line in done.stdout.splitlines()], [1])
        self.assertIn(b"99.0.0 is available", done.stderr)

    def test_a_redirect_off_github_is_refused(self):
        handler = updater._SameHost()
        with self.assertRaises(updater.UpdaterError):
            handler.redirect_request(None, None, 302, "", {}, "https://evil.example/x")


class ExampleTests(unittest.TestCase):
    """Every command in examples/*/README.md really runs."""

    def run_cmd(self, *argv):
        return subprocess.run([sys.executable, *argv], capture_output=True, text=True, cwd=str(ROOT), timeout=60)

    def test_warehouse_example_is_the_bundled_sample_and_runs(self):
        self.assertEqual(load(str(ROOT / "examples" / "warehouse" / "warehouse.json")), load(FIXTURE))
        done = self.run_cmd("-m", "plumbbridge", "tools", "examples/warehouse/warehouse.json",
                            "--tool", "lookup_stock", "--tool", "reserve_stock")
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual([t["name"] for t in json.loads(done.stdout)], ["lookup_stock", "reserve_stock"])

    def test_notes_api_example_runs_end_to_end(self):
        done = self.run_cmd("examples/notes-api/run.py")
        self.assertEqual(done.returncode, 0, done.stderr)
        for expected in ("`create_note(body)`: POST /notes (changes data)", "Goal: note that A-100 is low",
                         "list_notes, get_note, create_note, plumbbridge_get_reference", "HTTP 201 Created",
                         '"text": "A-100 is low"', "[isError] HTTP 404 Not Found"):
            self.assertIn(expected, done.stdout)

    def test_check_report_example_reports_its_problems(self):
        with tempfile.TemporaryDirectory() as folder:
            out = str(Path(folder) / "report.html")
            done = self.run_cmd("-m", "plumbbridge", "check", "examples/check-report/openapi.json", "--format", "html",
                                "--out", out)
            self.assertEqual(done.returncode, 1, done.stderr)
            page = Path(out).read_text(encoding="utf-8")
        self.assertIn("is used twice", page)
        self.assertIn("required header parameter", page)
        self.assertIn("optional header parameter", page)


class DistributionTests(unittest.TestCase):
    """server.json, the plugin and the marketplace entry agree with the package."""

    def read(self, *parts):
        return json.loads((ROOT.joinpath(*parts)).read_text(encoding="utf-8"))

    def test_registry_entry_and_readme_marker(self):
        server = self.read("server.json")
        self.assertEqual(server["name"], "io.github.plumbnote/plumbbridge")
        self.assertEqual(server["version"], __version__)
        package = server["packages"][0]
        self.assertEqual((package["registryType"], package["identifier"], package["version"]),
                         ("pypi", "plumbbridge", __version__))
        self.assertEqual(package["packageArguments"][0]["value"], "serve")
        self.assertIn("mcp-name: io.github.plumbnote/plumbbridge", (ROOT / "README.md").read_text(encoding="utf-8"))

    def test_plugin_wraps_the_packaged_skill_and_serves(self):
        plugin = ROOT / "plugins" / "plumbbridge"
        for manifest in (self.read("plugins", "plumbbridge", "plugin.json"),
                         self.read("plugins", "plumbbridge", ".claude-plugin", "plugin.json")):
            self.assertEqual((manifest["name"], manifest["version"]), ("plumbbridge", __version__))
        self.assertEqual((plugin / "skills" / "plumbbridge" / "SKILL.md").read_text(encoding="utf-8"),
                         (ROOT / "plumbbridge" / "skill" / "SKILL.md").read_text(encoding="utf-8"))
        server = self.read("plugins", "plumbbridge", "mcp.json")["mcpServers"]["plumbbridge"]
        self.assertEqual(server["args"][:2], ["plumbbridge", "serve"])
        entry = self.read(".claude-plugin", "marketplace.json")["plugins"][0]
        self.assertTrue((ROOT / entry["source"]).is_dir())

    def test_plugin_server_arguments_work_with_an_empty_base_url(self):
        # ${PLUMBBRIDGE_BASE_URL:-} expands to "": the description's own server is used
        args = [FIXTURE if a == "${PLUMBBRIDGE_SPEC}" else "" if a.startswith("${PLUMBBRIDGE_BASE_URL")
                else a for a in self.read("plugins", "plumbbridge", "mcp.json")["mcpServers"]["plumbbridge"]["args"]]
        spec_file = Path(tempfile.mkdtemp()) / "api.json"
        self.addCleanup(lambda: spec_file.unlink())
        spec_file.write_text(json.dumps(dict(load(FIXTURE), servers=[{"url": "http://127.0.0.1:1"}])), encoding="utf-8")
        args[args.index(FIXTURE)] = str(spec_file)
        done = subprocess.run([sys.executable, "-m", *args], input=json.dumps(rpc(1, "ping")).encode() + b"\n",
                              capture_output=True, cwd=str(ROOT), timeout=30)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn(b"for http://127.0.0.1:1 on stdio", done.stderr)


class ActionCommentTests(unittest.TestCase):
    def setUp(self):
        sys.path.insert(0, str(ROOT / "scripts"))
        self.addCleanup(sys.path.remove, str(ROOT / "scripts"))
        import action_comment
        self.module = action_comment

    def fake(self, pages):
        calls = []

        def request(method, url, body):
            calls.append((method, url, body))
            if method == "GET":
                return 200, pages.pop(0) if pages else []
            return (200 if method == "PATCH" else 201), {}
        return request, calls

    def test_posts_once_then_updates_the_same_comment(self):
        request, calls = self.fake([[{"id": 7, "body": "unrelated"}]])
        result = self.module.upsert_comment(request, "plumbnote/plumbbridge", 5, "report", "my key")
        self.assertEqual(result, {"ok": True, "status": 201, "updated": False})
        self.assertEqual(calls[-1][0], "POST")
        self.assertTrue(calls[-1][2]["body"].startswith("<!-- plumbbridge-report:my_key -->\nreport"))
        request, calls = self.fake([[{"id": 9, "body": self.module.marker("my key") + "\nold"}]])
        result = self.module.upsert_comment(request, "plumbnote/plumbbridge", 5, "new", "my key")
        self.assertEqual((result["updated"], calls[-1][0]), (True, "PATCH"))
        self.assertTrue(calls[-1][1].endswith("/issues/comments/9"))

    def test_a_read_only_token_is_reported_not_raised(self):
        result = self.module.upsert_comment(lambda m, u, b: (403, None), "o/r", 1, "x")
        self.assertEqual(result, {"ok": False, "status": 403})

    def test_main_skips_events_that_are_not_pull_requests(self):
        with tempfile.TemporaryDirectory() as folder:
            event = Path(folder) / "event.json"
            event.write_text("{}", encoding="utf-8")
            with mock.patch.dict(os.environ, {"GITHUB_EVENT_PATH": str(event)}), \
                    contextlib.redirect_stdout(io.StringIO()) as out:
                self.assertEqual(self.module.main(["report.md"]), 0)
        self.assertIn("not a pull request event", out.getvalue())


class _Tty(io.StringIO):
    def __init__(self, encoding="utf-8"):
        super().__init__()
        self._encoding = encoding

    @property
    def encoding(self):
        return self._encoding

    def isatty(self):
        return True


CLEAN_ENV = {k: v for k, v in os.environ.items()
             if k not in ("NO_COLOR", "FORCE_COLOR", "CLICOLOR_FORCE", "TERM", "COLORTERM", "PLUMBNOTE_THEME", "COLORFGBG")}


class StyleTests(unittest.TestCase):
    def look(self, stream=None, **env):
        from plumbbridge.style import Style
        with mock.patch.dict(os.environ, dict(CLEAN_ENV, **env), clear=True), \
                mock.patch("plumbbridge.style._windows_vt", return_value=True):  # a fake TTY has no console handle
            return Style(stream if stream is not None else _Tty())

    def test_colour_only_on_a_terminal_and_switches_win(self):
        self.assertTrue(self.look().color)
        self.assertFalse(self.look(io.StringIO()).color)
        self.assertFalse(self.look(NO_COLOR="1").color)
        self.assertFalse(self.look(NO_COLOR="1", FORCE_COLOR="1").color)
        self.assertFalse(self.look(TERM="dumb").color)
        self.assertTrue(self.look(io.StringIO(), FORCE_COLOR="1").color)
        self.assertTrue(self.look(io.StringIO(), CLICOLOR_FORCE="1").color)
        self.assertFalse(self.look(io.StringIO(), FORCE_COLOR="0").color)

    def test_plain_text_has_no_escapes(self):
        look = self.look(io.StringIO())
        self.assertEqual(look.paint("x", "accent"), "x")
        self.assertEqual(look.error("bad", "try --help"), "plumbbridge: error: bad try --help")
        self.assertNotIn("\033", "".join(look.table([[("a", "success"), "bb"], ["ccc", "d"]])))

    def test_truecolor_uses_the_family_tokens(self):
        from plumbbridge.style import TOKENS
        dark = self.look(COLORTERM="truecolor").paint("x", "accent")
        self.assertIn("38;2;94;234;212", dark)  # #5eead4
        self.assertEqual(TOKENS["accent"], ("#5eead4", "#0f766e"))
        light = self.look(COLORTERM="truecolor", PLUMBNOTE_THEME="light").paint("x", "accent")
        self.assertIn("38;2;15;118;110", light)  # #0f766e
        self.assertIn("\033[36m", self.look().paint("x", "accent"))  # 16 colours otherwise

    def test_symbols_fall_back_to_ascii(self):
        self.assertEqual(self.look().symbol("ok"), "\u2713")
        self.assertEqual(self.look(_Tty("ascii")).symbol("ok"), "+")
        self.assertEqual(self.look(_Tty("ascii")).symbol("arrow"), "->")

    def test_table_aligns_on_the_visible_text(self):
        import re
        rows = self.look().table([[("ok", "success"), "GET", "/a", "long last cell"], ["fail", "POST", "/bb", "x"]])
        plain = [re.sub("\033\\[[0-9;]*m", "", r) for r in rows]
        self.assertEqual(plain, ["ok    GET   /a   long last cell", "fail  POST  /bb  x"])


class TerminalOutputTests(unittest.TestCase):
    def run_cli(self, *args, color=False, stdin=b""):
        env = dict(CLEAN_ENV, PYTHONIOENCODING="utf-8", COLUMNS="100")
        if color:
            env.update(FORCE_COLOR="1", COLORTERM="truecolor")
        return subprocess.run([sys.executable, "-m", "plumbbridge", *args], input=stdin, capture_output=True,
                              cwd=str(ROOT), timeout=60, env=env)

    def test_plain_tools_report_and_errors_keep_their_words(self):
        done = self.run_cli("tools", FIXTURE)
        self.assertIn(b"exposed      GET /stock/{sku} -> lookup_stock(sku, warehouse?)", done.stderr)
        self.assertNotIn(b"\033", done.stderr + done.stdout)
        done = self.run_cli("serve", FIXTURE, "--header-env", "X=Y")
        self.assertEqual(done.returncode, 2)
        self.assertIn(b"plumbbridge: error: --header-env needs --base-url", done.stderr)

    def test_colour_tools_report_and_error_layout(self):
        done = self.run_cli("tools", FIXTURE, color=True)
        self.assertIn("\u2713".encode(), done.stderr)
        self.assertIn(b"1 exposed", done.stderr)
        json.loads(done.stdout)  # stdout stays the tool JSON
        done = self.run_cli("tools", FIXTURE, "--nope", color=True)
        self.assertEqual(done.returncode, 2)
        self.assertIn("\u2717".encode(), done.stderr)
        self.assertIn(b"Run plumbbridge --help", done.stderr)

    def test_help_is_plain_when_piped_and_styled_when_forced(self):
        plain = self.run_cli("--help").stdout
        self.assertNotIn(b"\033", plain)
        self.assertIn(b"commands:", plain)
        self.assertNotIn(b"\n  COMMAND\n", plain)
        self.assertIn(b"\033[1m", self.run_cli("--help", color=True).stdout)

    def test_serve_stdout_is_json_rpc_only_with_colour_forced(self):
        done = self.run_cli("serve", FIXTURE, "--base-url", "http://127.0.0.1:1", color=True,
                            stdin=(json.dumps(rpc(1, "initialize", {"protocolVersion": "2025-06-18"})) + "\n"
                                   + json.dumps(rpc(2, "tools/list")) + "\n").encode())
        self.assertEqual([json.loads(line)["id"] for line in done.stdout.splitlines()], [1, 2])
        self.assertNotIn(b"\033", done.stdout)
        self.assertIn(b"\033", done.stderr)  # the startup line is styled, on stderr

    def test_check_text_on_a_terminal_and_markdown_when_piped(self):
        spec = str(ROOT / "examples" / "check-report" / "openapi.json")
        self.assertTrue(self.run_cli("check", spec).stdout.startswith(b"## PlumbBridge check"))
        text = self.run_cli("check", spec, "--format", "text", color=True).stdout.decode("utf-8")
        self.assertIn("FAIL", text)
        self.assertIn("Skipped", text)
        self.assertIn("is used twice", text)
        plain = self.run_cli("check", spec, "--format", "text").stdout
        self.assertNotIn(b"\033", plain)

    def test_guide_is_styled_only_on_print(self):
        lines = []
        guide.walk("start", read=lambda prompt: "q", write=lines.append)
        self.assertTrue(lines)
        self.assertNotIn("\033", "".join(lines))


if __name__ == "__main__":
    unittest.main()
