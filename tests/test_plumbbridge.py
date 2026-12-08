"""Run with: python -m unittest discover -s tests -v   (standard library only)."""
import contextlib
import io
import json
import os
import subprocess
import sys
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from plumbbridge import __version__  # noqa: E402
from plumbbridge.__main__ import _headers, main  # noqa: E402
from plumbbridge.openapi import Operation, SpecError, build, load, resolve, select  # noqa: E402
from plumbbridge.server import Bridge, check  # noqa: E402

FIXTURE = str(ROOT / "demo" / "fixture.json")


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
                         "points to nothing", "required header parameter 'X-Tenant'", "only application/json",
                         "recursive reference", "GET /broken", "/ref: path item is not an inline object"):
            self.assertIn(expected, reasons)
        self.assertEqual(len(skipped), 9)

    def test_reference_pointer_escapes(self):
        spec = {"a/b": {"c~d": 1}}
        self.assertEqual(resolve(spec, {"x": [{"$ref": "#/a~1b/c~0d"}]}), {"x": [1]})

    def test_load_rejects_what_is_not_openapi_3_json(self):
        for text, message in (("openapi: 3.0.3", "YAML"), ('{"swagger": "2.0", "paths": {}}', "not an OpenAPI 3"),
                              ('{"openapi": "3.1.0"}', 'no "paths"')):
            path = ROOT / "tests" / "_tmp_spec.json"
            path.write_text(text, encoding="utf-8")
            self.addCleanup(lambda p=path: p.exists() and p.unlink())
            with self.assertRaisesRegex(SpecError, message):
                load(str(path))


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
        self.assertIsNone(check("anything", {"type": ["string", "null"]}))  # 3.1 type lists are not checked


class RecordingApi(BaseHTTPRequestHandler):
    seen = []

    def _handle(self):
        length = int(self.headers.get("Content-Length") or 0)
        RecordingApi.seen.append((self.command, self.path, dict(self.headers), self.rfile.read(length)))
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

    do_GET = do_POST = do_DELETE = _handle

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
})


class BridgeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.api = ThreadingHTTPServer(("127.0.0.1", 0), RecordingApi)
        threading.Thread(target=cls.api.serve_forever, daemon=True).start()
        cls.base = "http://127.0.0.1:%d" % cls.api.server_port

    @classmethod
    def tearDownClass(cls):
        cls.api.shutdown()
        cls.api.server_close()

    def setUp(self):
        RecordingApi.seen.clear()
        operations, skipped = build(API_SPEC)
        self.assertEqual(skipped, [])
        self.bridge = Bridge(operations, self.base + "/", {"Authorization": "Bearer test-token"}, timeout=5)

    def call(self, name, arguments):
        answer = self.bridge.handle({"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                                     "params": {"name": name, "arguments": arguments}})
        return answer["result"]["isError"], answer["result"]["content"][0]["text"]

    def test_get_sends_encoded_path_repeated_query_and_injected_header(self):
        is_error, text = self.call("get_item", {"id": "a/b ?#", "tag": ["x", "y&z"], "deep": True})
        self.assertFalse(is_error)
        self.assertEqual(text, 'HTTP 200 OK\n{"ok": true}')
        method, path, headers, _ = RecordingApi.seen[0]
        self.assertEqual((method, path), ("GET", "/items/a%2Fb%20%3F%23?tag=x&tag=y%26z&deep=true"))
        self.assertEqual(headers["Authorization"], "Bearer test-token")

    def test_post_sends_json_body(self):
        is_error, _ = self.call("update_item", {"id": 7, "body": {"units": 5}})
        self.assertFalse(is_error)
        method, path, headers, body = RecordingApi.seen[0]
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
        self.assertEqual(RecordingApi.seen, [])

    def test_api_errors_redirects_and_unreachable_hosts_are_tool_errors(self):
        self.assertEqual(self.call("missing", {}), (True, 'HTTP 404 Not Found\n{"ok": true}'))
        is_error, text = self.call("redirect", {})
        self.assertTrue(is_error)
        self.assertTrue(text.startswith("HTTP 302"))
        self.assertEqual(len(RecordingApi.seen), 2)  # the redirect target was never requested
        dead = Bridge(build(API_SPEC)[0], "http://127.0.0.1:1", timeout=2)
        result = dead.call(dead.operations["missing"], {})
        self.assertTrue(result["isError"])
        self.assertIn("GET http://127.0.0.1:1/missing failed", result["content"][0]["text"])

    def test_large_responses_are_truncated(self):
        is_error, text = self.call("big", {})
        self.assertFalse(is_error)
        self.assertTrue(text.endswith("[response truncated at 1000000 bytes]"))
        self.assertLess(len(text), 1_000_100)

    def test_protocol(self):
        handle = self.bridge.handle
        init = handle({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2024-11-05"}})
        self.assertEqual(init["result"]["protocolVersion"], "2024-11-05")
        self.assertEqual(init["result"]["serverInfo"], {"name": "plumbbridge", "version": __version__})
        newer = handle({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2099-01-01"}})
        self.assertEqual(newer["result"]["protocolVersion"], "2025-06-18")
        self.assertIsNone(handle({"jsonrpc": "2.0", "method": "notifications/initialized"}))
        self.assertEqual(handle({"jsonrpc": "2.0", "id": 2, "method": "ping"})["result"], {})
        tools = handle({"jsonrpc": "2.0", "id": 3, "method": "tools/list"})["result"]["tools"]
        self.assertEqual(len(tools), 5)
        self.assertEqual(set(tools[0]), {"name", "description", "inputSchema"})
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
        answers = [json.loads(line) for line in stdout.getvalue().splitlines()]
        self.assertEqual([a.get("id") for a in answers], [None, None, 9])
        self.assertEqual([a["error"]["code"] for a in answers[:2]], [-32700, -32603])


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


class CliTests(unittest.TestCase):
    def run_main(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            try:
                code = main(list(argv))
            except SystemExit as exc:
                code = exc.code
        return code, out.getvalue(), err.getvalue()

    def test_tools_prints_pure_json_on_stdout_and_a_report_on_stderr(self):
        code, out, err = self.run_main("tools", FIXTURE)
        self.assertEqual(code, 0)
        self.assertEqual([tool["name"] for tool in json.loads(out)], ["lookup_stock"])
        self.assertIn("not exposed  POST /stock/{sku}/reservations -> reserve_stock  (add --tool reserve_stock)", err)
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

    def test_version(self):
        code, out, _ = self.run_main("--version")
        self.assertEqual((code, out.strip()), (0, "plumbbridge " + __version__))

    def test_stdio_subprocess_with_header_from_environment(self):
        api = ThreadingHTTPServer(("127.0.0.1", 0), RecordingApi)
        threading.Thread(target=api.serve_forever, daemon=True).start()
        self.addCleanup(api.server_close)
        self.addCleanup(api.shutdown)
        RecordingApi.seen.clear()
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
        self.assertEqual(RecordingApi.seen[0][1], "/stock/A-100")
        self.assertEqual(RecordingApi.seen[0][2]["X-Api-Key"], "k-123")
        self.assertNotIn(b"k-123", done.stdout + done.stderr)  # the secret reaches the API only

    def test_demo_runs_end_to_end(self):
        done = subprocess.run([sys.executable, "demo/run.py"], capture_output=True, text=True, cwd=str(ROOT), timeout=60)
        self.assertEqual(done.returncode, 0, done.stderr)
        for expected in ('"name": "lookup_stock"', '{"sku": "A-100", "warehouse": "north", "on_hand": 30}',
                         "Rejected before any request was sent", "Unknown tool: 'reserve_stock'"):
            self.assertIn(expected, done.stdout)


if __name__ == "__main__":
    unittest.main()
