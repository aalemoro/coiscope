"""`coiscope gui` when no native window can be opened."""

import contextlib
import io
import json
import os
import sys
import tempfile
import types
import unittest
import urllib.request
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from coiscope import gui, server  # noqa: E402
from coiscope.config import Config  # noqa: E402


class NoToolkit(Exception):
    """What pywebview raises when it finds neither GTK nor Qt."""


def fake_webview(start):
    module = types.ModuleType("webview")
    module.settings = {}
    module.windows = []
    module.create_window = lambda *a, **k: module.windows.append((a, k))
    module.start = start
    errors = types.ModuleType("webview.errors")
    errors.WebViewException = NoToolkit
    module.errors = errors
    return {"webview": module, "webview.errors": errors}


class LaunchTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        # Runs before the directory goes: Windows will not delete an open file.
        self.addCleanup(lambda: server.STATE.db and server.STATE.db.close())
        self.opened = []
        self.state = None

        def open_browser(url):
            # The interface must be answering at the address handed over.
            self.opened.append(url)
            with urllib.request.urlopen(url + "/api/state", timeout=5) as resp:
                self.state = json.loads(resp.read())
            return True

        for target, stand_in in (
                (gui.webbrowser, ("open", open_browser)),
                # Do not wait for Ctrl+C in a test.
                (gui.threading.Thread, ("join", lambda self, timeout=None: None))):
            patcher = mock.patch.object(target, *stand_in)
            patcher.start()
            self.addCleanup(patcher.stop)

    def launch(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            gui.launch(config=Config(cache_dir=os.path.join(self.dir.name, "c")),
                       db_path=os.path.join(self.dir.name, "coiscope.db"))
        return out.getvalue()

    def test_pywebview_without_a_toolkit_falls_back_to_the_browser(self):
        def start():
            raise NoToolkit("You must have either QT or GTK with Python "
                            "extensions installed in order to use pywebview.")

        with mock.patch.dict(sys.modules, fake_webview(start)):
            said = self.launch()
        self.assertEqual(len(self.opened), 1)
        self.assertTrue(self.opened[0].startswith("http://127.0.0.1:"))
        self.assertEqual(self.state["db"]["deals"], 0)
        self.assertIn("could not be opened", said)
        self.assertIn("QT or GTK", said)
        self.assertIn(self.opened[0], said)

    def test_pywebview_missing_falls_back_to_the_browser(self):
        with mock.patch.dict(sys.modules, {"webview": None}):
            said = self.launch()
        self.assertEqual(len(self.opened), 1)
        self.assertIn("pip install pywebview", said)

    def test_a_window_that_opens_needs_no_browser(self):
        modules = fake_webview(lambda: None)
        with mock.patch.dict(sys.modules, modules):
            said = self.launch()
        self.assertEqual(self.opened, [])
        self.assertEqual(said, "")
        (args, options), = modules["webview"].windows
        self.assertTrue(args[1].startswith("http://127.0.0.1:"))
        self.assertTrue(modules["webview"].settings["ALLOW_DOWNLOADS"])

    def test_another_failure_of_the_window_is_not_hidden(self):
        def start():
            raise ValueError("something else")

        with mock.patch.dict(sys.modules, fake_webview(start)):
            with self.assertRaises(ValueError):
                self.launch()
        self.assertEqual(self.opened, [])


if __name__ == "__main__":
    unittest.main(verbosity=2)
