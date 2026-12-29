#!/bin/bash
# Turns a storyboard HTML file into a PDF with Chrome (headless).
# Usage: export-pdf.sh <input.html> <output.pdf>
set -e
IN="$1"; OUT="$2"
[ -f "$IN" ] || { echo "No HTML file: $IN"; exit 1; }
CHROME="/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
[ -x "$CHROME" ] || { echo "Google Chrome not found in /Applications"; exit 1; }
ABS_IN="$(cd "$(dirname "$IN")" && pwd)/$(basename "$IN")"
"$CHROME" --headless --disable-gpu --no-pdf-header-footer \
  --print-to-pdf="$OUT" "file://$ABS_IN" >/dev/null 2>&1
[ -s "$OUT" ] && echo "PDF saved: $OUT ($(du -h "$OUT" | cut -f1))" || { echo "PDF export failed"; exit 1; }
