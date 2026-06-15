#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"

cd "$ROOT_DIR"

echo "== Test MCP với mock live_provider =="
VN_STOCK_PROVIDER=mock_live ./scripts/test-vietnam-stock-mcp.py
