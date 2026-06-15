#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
PORT="${1:-8765}"

cd "$ROOT_DIR"

echo "== Vietnam Stock UI =="
echo "URL: http://127.0.0.1:${PORT}"
echo "Press Ctrl+C to stop."

VN_STOCK_UI_PORT="$PORT" python3 mcp/vietnam_stock_mcp/ui_server.py
