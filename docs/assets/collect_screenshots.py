#!/usr/bin/env python3
"""Copy app screenshots from the Desktop into docs/assets/ with the names
the README expects. Run:

    python3 ~/Desktop/Projects/coiscope/docs/assets/collect_screenshots.py
"""

import glob
import os
import shutil

ASSETS = os.path.dirname(os.path.abspath(__file__))
DESK = os.path.expanduser("~/Desktop")
TARGETS = ["dashboard", "discovery", "run", "results"]

patterns = ["Screenshot*.png", "Schermata*.png", "Screen Shot*.png"]
shots = []
for p in patterns:
    shots.extend(glob.glob(os.path.join(DESK, p)))
shots.sort(key=os.path.getmtime, reverse=True)

if not shots:
    print("No screenshot files found on the Desktop.")
    print("Take them with ⇧⌘4 (or ⇧⌘4 then Space for a whole window) on the")
    print("four app pages — Dashboard, Discovery, Run, Results — then re-run.")
    raise SystemExit(1)

print("Screenshots on the Desktop (newest first):\n")
for i, s in enumerate(shots[:15]):
    print(f"  [{i}] {os.path.basename(s)}")
print()

for target in TARGETS:
    choice = input(f"Number for {target}.png (Enter = skip): ").strip()
    if choice.isdigit() and int(choice) < len(shots):
        src = shots[int(choice)]
        shutil.copy2(src, os.path.join(ASSETS, target + ".png"))
        print(f"  ✓ {target}.png ← {os.path.basename(src)}")
    else:
        print("  – skipped")

print("\nFiles now in docs/assets/:")
for f in sorted(glob.glob(os.path.join(ASSETS, "*.png"))):
    print("  " + os.path.basename(f))
