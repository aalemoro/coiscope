#!/bin/bash
# Build a standalone, double-clickable COIScope.app for macOS.
#
# Run this ON a Mac from the repository root:
#     bash packaging/build_macos_app.sh
#
# Output: dist/COIScope.app  (drag it to /Applications; no Python needed
# on the target machine). For App Store / notarised distribution, sign it
# afterwards with your Apple Developer identity:
#     codesign --deep --force --options runtime \
#         -s "Developer ID Application: YOUR NAME (TEAMID)" dist/COIScope.app
set -euo pipefail
cd "$(dirname "$0")/.."

python3 -m venv .build-venv
source .build-venv/bin/activate
pip install --quiet --upgrade pip
pip install --quiet -e ".[xls,app]" pyinstaller

# --paths: the editable install above is found through an import hook that
# PyInstaller's analysis does not follow, so without it the bundle holds
# the data folders of coiscope and none of its modules, and the app ends
# at once with "No module named 'coiscope.config'".
pyinstaller --noconfirm --clean --windowed \
    --paths "$PWD" \
    --name "COIScope" \
    --osx-bundle-identifier "com.alessandrogaudio.coiscope" \
    --add-data "coiscope/benchmarks:coiscope/benchmarks" \
    --add-data "coiscope/web:coiscope/web" \
    packaging/app_entry.py

echo
echo "Built: dist/COIScope.app"
