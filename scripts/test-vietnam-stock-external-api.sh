#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
PORT="${1:-8899}"
BASE_URL="http://127.0.0.1:${PORT}"

cd "$ROOT_DIR"

echo "== Khởi động mock external stock API =="
MOCK_STOCK_API_PORT="$PORT" python3 scripts/mock-external-stock-api.py &
API_PID="$!"

cleanup() {
  kill "$API_PID" >/dev/null 2>&1 || true
}
trap cleanup EXIT

python3 - <<PY
import time
import urllib.request

url = "${BASE_URL}/health"
deadline = time.time() + 10
while True:
    try:
        with urllib.request.urlopen(url, timeout=1) as response:
            print(response.read().decode("utf-8"))
            break
    except Exception:
        if time.time() > deadline:
            raise
        time.sleep(0.2)
PY

echo
echo "== Test MCP gọi external API qua HTTP provider =="
VN_STOCK_PROVIDER=http \
VN_STOCK_API_BASE_URL="$BASE_URL" \
./scripts/test-vietnam-stock-mcp.py
