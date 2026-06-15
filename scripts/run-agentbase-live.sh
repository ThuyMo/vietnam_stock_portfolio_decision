#!/usr/bin/env bash
set -euo pipefail

ADAPTER_HOST="${VNSTOCK_ADAPTER_HOST:-127.0.0.1}"
ADAPTER_PORT="${VNSTOCK_ADAPTER_PORT:-8898}"
export VN_STOCK_PROVIDER="${VN_STOCK_PROVIDER:-http}"
export VN_STOCK_API_BASE_URL="${VN_STOCK_API_BASE_URL:-http://${ADAPTER_HOST}:${ADAPTER_PORT}}"
export VN_STOCK_HTTP_TIMEOUT="${VN_STOCK_HTTP_TIMEOUT:-45}"
export VNSTOCK_SYMBOLS="${VNSTOCK_SYMBOLS:-FPT,ACB,VCB}"
export VNSTOCK_CACHE_SECONDS="${VNSTOCK_CACHE_SECONDS:-300}"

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

url = "${VN_STOCK_API_BASE_URL}/health"
deadline = time.time() + 60
while True:
    try:
        with urllib.request.urlopen(url, timeout=2) as response:
            payload = json.loads(response.read().decode("utf-8"))
            if not payload.get("dependency_available", True):
                raise RuntimeError(payload.get("install") or payload.get("import_error") or payload)
            print("Vnstock adapter ready.", flush=True)
            break
    except Exception as exc:
        if time.time() > deadline:
            raise RuntimeError(f"Vnstock adapter did not become ready: {exc}") from exc
        time.sleep(1)
PY

exec python3 mcp/vietnam_stock_mcp/ui_server.py
