"""COIScope desktop application.

A native window (WKWebView on macOS, EdgeWebView2 on Windows, GTK/Qt on
Linux — via the small ``pywebview`` package) hosting the COIScope
interface, with the analysis backend running in-process on a random
localhost port. No browser, no fixed port, nothing leaves the machine.

Launch with ``coiscope gui`` or the double-click launchers in the repo.

The window wrapper needs ``pywebview`` (installed automatically by the
launchers via the ``app`` extra: ``pip install -e ".[xls,app]"``). If it is
missing, ``launch`` falls back to opening the same interface in the default
browser so the tool always remains usable.
"""

from __future__ import annotations

import threading
import webbrowser
from typing import Optional

from . import __version__
from .config import Config
from .db import DEFAULT_DB
from .server import make_server


def launch(config: Optional[Config] = None, db_path: str = DEFAULT_DB) -> None:
    httpd = make_server(port=0, config=config, db_path=db_path)
    port = httpd.server_address[1]
    url = f"http://127.0.0.1:{port}"
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()

    try:
        import webview  # pywebview
    except ImportError:
        print("COIScope: the native window needs the 'pywebview' package "
              "(pip install pywebview). Opening in the browser instead —\n"
              f"  {url}\nPress Ctrl+C to quit.")
        webbrowser.open(url)
        try:
            thread.join()
        except KeyboardInterrupt:
            pass
        finally:
            httpd.shutdown()
        return

    try:
        # Let the native window handle attachment downloads (Excel/JSON
        # exports) with a save dialog.
        try:
            webview.settings["ALLOW_DOWNLOADS"] = True
        except (AttributeError, KeyError, TypeError):
            pass
        webview.create_window(
            f"COIScope {__version__} — Fairness-opinion COI analysis",
            url, width=1320, height=860, min_size=(1000, 640))
        webview.start()
    finally:
        httpd.shutdown()
