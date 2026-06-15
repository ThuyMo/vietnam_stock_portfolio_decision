#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
UI_PORT="${1:-8768}"
ADAPTER_PORT="${2:-8898}"
BASE_URL="http://127.0.0.1:${ADAPTER_PORT}"

cd "$ROOT_DIR"

echo "== Khởi động vnstock HTTP adapter =="
VNSTOCK_SYMBOLS="${VNSTOCK_SYMBOLS:-FPT,ACB,VCB,TCB,MWG}" \
VNSTOCK_ADAPTER_PORT="$ADAPTER_PORT" \
python3 scripts/vnstock-http-adapter.py &
ADAPTER_PID="$!"

cleanup() {
  kill "$ADAPTER_PID" >/dev/null 2>&1 || true
}
trap cleanup EXIT

python3 - <<PY
import json
import time
import urllib.request

url = "${BASE_URL}/health"
deadline = time.time() + 45
while True:
    try:
        with urllib.request.urlopen(url, timeout=1) as response:
            payload = json.loads(response.read().decode("utf-8"))
            print(json.dumps(payload, ensure_ascii=False))
            if not payload.get("dependency_available"):
                raise SystemExit("vnstock chưa được cài. Chạy: python3 -m pip install -U vnstock")
            break
    except SystemExit:
        raise
    except Exception:
        if time.time() > deadline:
            raise
        time.sleep(0.2)
PY

echo
echo "== Khởi động UI dùng MCP HTTP provider + vnstock adapter =="
echo "UI: http://127.0.0.1:${UI_PORT}"
echo "Vnstock adapter: ${BASE_URL}"
echo "Press Ctrl+C to stop."

VN_STOCK_PROVIDER=http \
VN_STOCK_API_BASE_URL="$BASE_URL" \
VN_STOCK_HTTP_TIMEOUT=45 \
VN_STOCK_UI_PORT="$UI_PORT" \
python3 mcp/vietnam_stock_mcp/ui_server.py
