#!/bin/zsh
# Themes neu rechnen und ins Trading Tool laden (nach US-Close sinnvoll).
set -e
cd "$(dirname "$0")"
OUT="$(mktemp -t themes).json"
python3 basket_calc.py --json "$OUT"
node upload.js "$OUT"
rm -f "$OUT"
