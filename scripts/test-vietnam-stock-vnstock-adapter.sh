#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
PORT="${1:-8898}"
BASE_URL="http://127.0.0.1:${PORT}"

cd "$ROOT_DIR"

echo "== Khởi động vnstock HTTP adapter =="
VNSTOCK_SYMBOLS="${VNSTOCK_SYMBOLS:-FPT,ACB,VCB}" \
VNSTOCK_ADAPTER_PORT="$PORT" \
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
echo "== Test các endpoint dữ liệu bổ sung =="
python3 - <<PY
import json
import urllib.request

base_url = "${BASE_URL}"

def get(path):
    with urllib.request.urlopen(f"{base_url}{path}", timeout=30) as response:
        return json.loads(response.read().decode("utf-8"))

checks = [
    ("Thanh khoản", "/market/overview"),
    ("Khối ngoại", "/stocks/FPT/foreign-flow"),
    ("Vĩ mô", "/news/macro"),
]

for label, path in checks:
    payload = get(path)
    if label == "Thanh khoản":
        liquidity = payload.get("liquidity") or {}
        print(
            f"{label}: data_mode={payload.get('data_mode')} "
            f"value={liquidity.get('value_vnd_billion')} "
            f"assessment={liquidity.get('assessment')} "
            f"source={liquidity.get('source')}"
        )
    elif label == "Khối ngoại":
        print(
            f"{label}: data_mode={payload.get('data_mode')} "
            f"net={payload.get('net_buy_vnd_billion')} "
            f"assessment={payload.get('assessment')} "
            f"source={payload.get('source')}"
        )
    else:
        indicators = payload.get("indicators") or []
        items = payload.get("items") or []
        print(
            f"{label}: data_mode={payload.get('data_mode')} "
            f"items={len(items)} indicators={len(indicators)} "
            f"source={payload.get('source')}"
        )
PY

echo
echo "== Test MCP gọi vnstock adapter qua HTTP provider =="
VN_STOCK_PROVIDER=http \
VN_STOCK_API_BASE_URL="$BASE_URL" \
VN_STOCK_HTTP_TIMEOUT=45 \
./scripts/test-vietnam-stock-mcp.py
