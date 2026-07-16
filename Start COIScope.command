#!/bin/bash
# macOS launcher — double-click to start the COIScope desktop app.
# First run: installs the package into a local virtual environment.
cd "$(dirname "$0")"
if [ ! -d ".venv" ]; then
  echo "Setting up COIScope (first run only)…"
  python3 -m venv .venv || { echo "Python 3 is required — install it from python.org"; read -r; exit 1; }
  ./.venv/bin/pip install --quiet --upgrade pip
  ./.venv/bin/pip install --quiet -e ".[xls,app]"
fi
./.venv/bin/python -c "import webview" 2>/dev/null || ./.venv/bin/pip install --quiet pywebview
exec ./.venv/bin/coiscope gui
