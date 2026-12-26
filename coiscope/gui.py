"""COIScope desktop application.

A native window (WKWebView on macOS, EdgeWebView2 on Windows, GTK/Qt on
Linux — via the small ``pywebview`` package) hosting the COIScope
interface, with the analysis backend running in-process on a random
localhost port. No browser, no fixed port, nothing leaves the machine.

Launch with ``coiscope gui`` or the double-click launchers in the repo.

The window wrapper needs ``pywebview`` (installed automatically by the
launchers via the ``app`` extra: ``pip install -e ".[xls,app]"``). If it is
missing, or installed without a window toolkit it can use (on Linux it needs
GTK or Qt with their Python bindings, which ``pip`` does not bring),
``launch`` falls back to opening the same interface in the default browser
so the tool always remains usable.
"""

from __future__ import annotations

import threading
import webbrowser
from typing import Optional

from . import __version__
from .config import Config
from .db import DEFAULT_DB
from .server import make_server


def _serve_in_browser(url: str, thread: threading.Thread, reason: str) -> None:
    print(f"COIScope: {reason} Opening in the browser instead —\n"
          f"  {url}\nPress Ctrl+C to quit.")
    webbrowser.open(url)
    try:
        thread.join()
    except KeyboardInterrupt:
        pass


def launch(config: Optional[Config] = None, db_path: str = DEFAULT_DB) -> None:
    httpd = make_server(port=0, config=config, db_path=db_path)
    port = httpd.server_address[1]
    url = f"http://127.0.0.1:{port}"
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()

    try:
        try:
            import webview  # pywebview
        except ImportError:
            _serve_in_browser(url, thread,
                              "the native window needs the 'pywebview' "
                              "package (pip install pywebview).")
            return
        try:
            from webview.errors import WebViewException
        except ImportError:  # very old pywebview
            WebViewException = RuntimeError

        # Let the native window handle attachment downloads (Excel/JSON
        # exports) with a save dialog.
        try:
            webview.settings["ALLOW_DOWNLOADS"] = True
        except (AttributeError, KeyError, TypeError):
            pass
        try:
            webview.create_window(
                f"COIScope {__version__} — Fairness-opinion COI analysis",
                url, width=1320, height=860, min_size=(1000, 640))
            webview.start()
        except WebViewException as err:
            # pywebview is there but has no toolkit to draw a window with.
            _serve_in_browser(url, thread,
                              f"the native window could not be opened ({err}).")
    finally:
        httpd.shutdown()
        httpd.server_close()
