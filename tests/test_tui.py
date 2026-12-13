"""The terminal app (plumbbridge[tui]), driven with Textual's Pilot. Skipped when Textual is not installed;
the missing-dependency test always runs. No test leaves 127.0.0.1."""
import asyncio
import contextlib
import functools
import io
import os
import sys
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
os.environ["PLUMBBRIDGE_NO_UPDATE_CHECK"] = "1"

from plumbbridge.__main__ import main  # noqa: E402
from plumbbridge.openapi import SpecError  # noqa: E402
from plumbbridge.server import check  # noqa: E402

try:
    import textual
    from textual.widgets import Input, Log, OptionList, Select, Static, TextArea
    from plumbbridge.tui import BridgeApp, GuideScreen, fetch, skeleton
except ImportError:
    textual = None

SAMPLE = ROOT / "plumbbridge" / "warehouse.json"


class MissingTextualTests(unittest.TestCase):
    def test_tui_without_textual_prints_the_install_hint_and_exits_3(self):
        stderr = io.StringIO()
        with mock.patch.dict(sys.modules, {"textual": None}), contextlib.redirect_stderr(stderr), \
                mock.patch.dict(os.environ, {"NO_COLOR": "1"}):
            sys.modules.pop("plumbbridge.tui", None)  # imported again, and Textual is not found
            code = main(["tui"])
        self.assertEqual(code, 3)
        self.assertIn("needs Textual", stderr.getvalue())
        self.assertIn('pip install "plumbbridge[tui]"', stderr.getvalue())


def aio(test):
    """Run an async test with asyncio.run: IsolatedAsyncioTestCase turns on asyncio debug mode, which makes Textual slow."""
    @functools.wraps(test)
    def run(self):
        asyncio.run(test(self))
    return run


def text(app, selector):
    return str(app.query_one(selector, Static).render())


async def wait_for(pilot, check, seconds=20.0):
    for _ in range(int(seconds / 0.05)):
        if check():
            return True
        await pilot.pause(0.05)
    return check()


@unittest.skipUnless(textual, "Textual is not installed (pip install -e .[tui])")
class TuiTests(unittest.TestCase):
    def setUp(self):
        state = tempfile.TemporaryDirectory()
        self.addCleanup(state.cleanup)
        self.state = Path(state.name)
        (self.state / "tui-first-run").write_text("shown\n")  # the welcome guide has its own test
        patcher = mock.patch.dict(os.environ, {"PLUMBBRIDGE_STATE": state.name})
        patcher.start()
        self.addCleanup(patcher.stop)

    @aio
    async def test_first_run_shows_the_guide_once_and_question_mark_reopens_it(self):
        (self.state / "tui-first-run").unlink()
        async with BridgeApp().run_test(size=(120, 40)) as pilot:
            await pilot.pause()
            self.assertIsInstance(pilot.app.screen, GuideScreen)
            self.assertIn("Welcome to PlumbBridge", text(pilot.app.screen, "#guide-body"))
            self.assertIn("plumbbridge guide bridge", text(pilot.app.screen, "#guide-body"))
            await pilot.press("escape")
            self.assertNotIsInstance(pilot.app.screen, GuideScreen)
            await pilot.press("question_mark")
            self.assertIsInstance(pilot.app.screen, GuideScreen)
            self.assertNotIn("Welcome", text(pilot.app.screen, "#guide-body"))
        async with BridgeApp().run_test() as pilot:
            await pilot.pause()
            self.assertNotIsInstance(pilot.app.screen, GuideScreen)

    @aio
    async def test_loads_the_sample_and_shows_tools_with_their_schema(self):
        async with BridgeApp().run_test(size=(120, 40)) as pilot:
            app = pilot.app
            await pilot.pause()
            self.assertIn("2 operations", text(app, "#summary"))
            self.assertIn("1 exposed", text(app, "#summary"))
            self.assertEqual(app.query_one("#tools", OptionList).option_count, 2)
            detail = text(app, "#detail")
            self.assertIn("lookup_stock(sku, warehouse?)", detail)
            self.assertIn('"required"', detail)
            await pilot.press("down")
            self.assertIn("held back", text(app, "#detail"))
            self.assertIn("writes are opt-in", text(app, "#detail"))

    @aio
    async def test_expose_toggle_mirrors_the_tool_option_in_the_config(self):
        async with BridgeApp().run_test(size=(120, 40)) as pilot:
            app = pilot.app
            await pilot.pause()
            app.query_one("#tools").focus()
            await pilot.press("down", "e")
            self.assertEqual(app.names, ["lookup_stock", "reserve_stock"])
            self.assertIn("2 exposed", text(app, "#summary"))
            self.assertIn("reserve_stock", text(app, "#connect"))
            await pilot.press("e")
            self.assertEqual(app.names, ["lookup_stock"])

    @aio
    async def test_dry_run_validates_without_sending_and_send_calls_the_simulated_api(self):
        async with BridgeApp().run_test(size=(120, 40)) as pilot:
            app = pilot.app
            await pilot.pause()
            app.query_one("#tabs").active = "tab-call"
            await pilot.pause()
            await pilot.pause()
            self.assertEqual(app.query_one("#call-tool", Select).value, "lookup_stock")
            self.assertEqual(app.query_one("#args", TextArea).text.replace(" ", "").replace("\n", ""), '{"sku":"A-100"}')
            app.query_one("#args", TextArea).text = '{"sku": 5}'
            app.query_one("#dry").press()
            self.assertTrue(await wait_for(pilot, lambda: "would be rejected before any request was sent"
                                           in text(app, "#request")), text(app, "#request"))
            app.query_one("#args", TextArea).text = '{"sku": "A-100", "warehouse": "north"}'
            await pilot.press("ctrl+r")
            self.assertTrue(await wait_for(pilot, lambda: "Dry run: nothing was sent" in text(app, "#request")))
            self.assertIn("GET http://127.0.0.1:", text(app, "#request"))
            app.query_one("#send").press()
            self.assertTrue(await wait_for(pilot, lambda: "HTTP 200" in text(app, "#response")))
            self.assertIn('"on_hand": 30', text(app, "#response"))

    @aio
    async def test_first_send_on_the_sample_works_without_editing(self):
        async with BridgeApp().run_test(size=(120, 40)) as pilot:
            app = pilot.app
            await pilot.pause()
            app.query_one("#tabs").active = "tab-call"
            await pilot.pause()
            self.assertIn('"sku": "A-100"', app.query_one("#args", TextArea).text)
            self.assertIn("simulated warehouse at http://127.0.0.1:", text(app, "#api"))
            self.assertIn("started by the app", text(app, "#api"))
            await pilot.press("ctrl+s")
            self.assertTrue(await wait_for(pilot, lambda: "HTTP 200" in text(app, "#response")), text(app, "#response"))

    @aio
    async def test_api_line_names_a_real_base_url_or_says_it_is_missing(self):
        async with BridgeApp(base_url="https://api.example.com").run_test(size=(120, 40)) as pilot:
            await pilot.pause()
            self.assertIn("API: https://api.example.com. Send makes a real request", text(pilot.app, "#api"))
            pilot.app.query_one("#base", Input).value = ""
            pilot.app.query_one("#spec", Input).value = str(self.state / "own.json")
            (self.state / "own.json").write_text(SAMPLE.read_text(encoding="utf-8"), encoding="utf-8")
            pilot.app.query_one("#load").press()
            self.assertTrue(await wait_for(pilot, lambda: "API: not set" in text(pilot.app, "#api")), text(pilot.app, "#api"))
            self.assertNotIn("simulated", text(pilot.app, "#api"))  # only the bundled sample gets the simulated API

    @aio
    async def test_held_back_write_is_refused_until_exposed(self):
        async with BridgeApp().run_test(size=(120, 40)) as pilot:
            app = pilot.app
            await pilot.pause()
            app.query_one("#tabs").active = "tab-call"
            app.query_one("#call-tool", Select).value = "reserve_stock"
            self.assertTrue(await wait_for(pilot, lambda: '"units"' in app.query_one("#args", TextArea).text))
            app.query_one("#send").press()
            self.assertTrue(await wait_for(pilot, lambda: "reserve_stock is held back" in text(app, "#message")))
            self.assertIn("writes are opt-in", text(app, "#message"))
            self.assertEqual(text(app, "#response"), "")

    @aio
    async def test_server_starts_answers_tools_list_and_stops(self):
        async with BridgeApp().run_test(size=(120, 40)) as pilot:
            app = pilot.app
            await pilot.pause()
            app.query_one("#tabs").active = "tab-server"
            app.query_one("#start").press()
            self.assertTrue(await wait_for(pilot, lambda: "running" in text(app, "#server-status")),
                            text(app, "#server-status"))
            log = "\n".join(app.query_one("#server-log", Log).lines)
            self.assertIn("serve", log)
            self.assertIn("← tools: lookup_stock", log)
            app.query_one("#stop").press()
            self.assertTrue(await wait_for(pilot, lambda: "stopped (exit code 0)" in text(app, "#server-status")))

    @aio
    async def test_connect_shows_the_config_snippets(self):
        async with BridgeApp(base_url="https://api.example.com").run_test(size=(120, 40)) as pilot:
            app = pilot.app
            await pilot.pause()
            connect = text(app, "#connect")
            self.assertIn('"mcpServers"', connect)
            self.assertIn("claude mcp add", connect)
            self.assertIn("codex mcp add", connect)
            self.assertIn("--client claude-desktop", connect)
            self.assertNotIn("Before this works", connect)

    @aio
    async def test_bad_file_and_refused_url_show_an_error(self):
        async with BridgeApp(spec=str(self.state / "missing.json")).run_test(size=(120, 40)) as pilot:
            await pilot.pause()
            self.assertIn("cannot read", text(pilot.app, "#message"))
            pilot.app.query_one("#spec", Input).value = "http://example.com/openapi.json"
            pilot.app.query_one("#load").press()
            self.assertTrue(await wait_for(pilot, lambda: "only https://" in text(pilot.app, "#message")))

    @aio
    async def test_loads_a_description_from_a_url(self):
        body = SAMPLE.read_bytes()

        class Spec(BaseHTTPRequestHandler):
            def do_GET(self):
                self.send_response(200)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *args):
                pass

        api = ThreadingHTTPServer(("127.0.0.1", 0), Spec)
        threading.Thread(target=api.serve_forever, daemon=True).start()
        self.addCleanup(api.server_close)
        self.addCleanup(api.shutdown)
        url = f"http://127.0.0.1:{api.server_port}/openapi.json"
        async with BridgeApp(spec=url).run_test(size=(120, 40)) as pilot:
            self.assertTrue(await wait_for(pilot, lambda: "2 operations" in text(pilot.app, "#summary")))
            self.assertTrue(Path(pilot.app.path).is_relative_to(self.state))

    @aio
    async def test_theme_toggle_uses_the_plumbnote_themes(self):
        async with BridgeApp().run_test() as pilot:
            await pilot.pause()
            first = pilot.app.theme
            self.assertIn(first, ("plumbnote-dark", "plumbnote-light"))
            await pilot.press("d")
            self.assertNotEqual(pilot.app.theme, first)
            self.assertIn(pilot.app.current_theme.primary.lower(), ("#5eead4", "#0f766e"))


@unittest.skipUnless(textual, "Textual is not installed")
class TuiHelperTests(unittest.TestCase):
    def test_fetch_refuses_plain_http_elsewhere_and_credentials(self):
        for url in ("http://example.com/openapi.json", "ftp://example.com/x", "https://u:p@example.com/x"):
            with self.subTest(url=url), self.assertRaises(SpecError):
                fetch(url)

    def test_skeleton_fills_required_arguments(self):
        schema = {"type": "object", "required": ["sku", "body", "kind"], "properties": {
            "sku": {"type": "string", "example": "A-1"}, "kind": {"type": "string", "enum": ["a", "b"]},
            "body": {"type": "object", "required": ["units"], "properties": {"units": {"type": "integer"}}},
            "note": {"type": "string"}}}
        self.assertEqual(skeleton(schema), {"sku": "A-1", "body": {"units": 1}, "kind": "a"})

    def test_skeleton_never_prefills_an_empty_string(self):
        schema = {"type": "object", "required": ["id", "day", "size", "tags", "on"], "properties": {
            "id": {"type": "string"}, "day": {"type": "string", "format": "date"},
            "size": {"type": ["integer", "null"], "minimum": 5}, "tags": {"type": "array", "minItems": 1,
                                                                        "items": {"type": "string"}},
            "on": {"type": "boolean", "default": True}}}
        self.assertEqual(skeleton(schema), {"id": "id", "day": "2026-01-31", "size": 5, "tags": ["tags"], "on": True})
        self.assertEqual(skeleton(schema, {"id": "X-9"})["id"], "X-9")
        self.assertIsNone(check(skeleton(schema), schema))

if __name__ == "__main__":
    unittest.main()
