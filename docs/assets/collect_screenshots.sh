#!/bin/bash
# Copies the app screenshots from ~/Desktop into docs/assets/ with the
# names the README expects. Run from anywhere:
#     bash "$HOME/Desktop/Projects/coiscope/docs/assets/collect_screenshots.sh"
set -euo pipefail
ASSETS="$(cd "$(dirname "$0")" && pwd)"
DESK="$HOME/Desktop"

# newest screenshots first
mapfile -t SHOTS < <(ls -t "$DESK"/Screenshot*.png "$DESK"/Schermata*.png 2>/dev/null || true)
if [ ${#SHOTS[@]} -eq 0 ]; then
  echo "No Screenshot*.png found on the Desktop."
  echo "Take them with ⇧⌘4 (window mode: ⇧⌘4 then Space), then re-run."
  exit 1
fi

echo "Screenshots on the Desktop (newest first):"
for i in "${!SHOTS[@]}"; do
  printf "  [%d] %s\n" "$i" "$(basename "${SHOTS[$i]}")"
done
echo

for TARGET in dashboard discovery run results; do
  read -r -p "Number for ${TARGET}.png (Enter = skip): " N
  if [ -n "${N:-}" ] && [ -n "${SHOTS[$N]:-}" ]; then
    cp "${SHOTS[$N]}" "$ASSETS/${TARGET}.png"
    echo "  ✓ ${TARGET}.png ← $(basename "${SHOTS[$N]}")"
  else
    echo "  – skipped"
  fi
done

echo
echo "Done. Files now in docs/assets/:"
ls -1 "$ASSETS"/*.png 2>/dev/null || echo "(none)"
