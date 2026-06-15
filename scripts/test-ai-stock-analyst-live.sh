#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
SYMBOL="${1:-FPT}"
MODEL="${2:-${LLM_MODEL:-${DEFAULT_LLM_MODEL:-}}}"
ADAPTER_PORT="${3:-8930}"
BASE_URL="http://127.0.0.1:${ADAPTER_PORT}"

cd "$ROOT_DIR"

if [[ -z "${LLM_API_KEY:-}" ]]; then
  echo "Missing LLM_API_KEY."
  echo "Set it first, for example:"
  echo "  export LLM_API_KEY='your_model_api_key'"
  echo "  export LLM_MODEL='your_model_id_optional'"
  echo "Then rerun:"
  echo "  ./scripts/test-ai-stock-analyst-live.sh ${SYMBOL} '${MODEL:-}' ${ADAPTER_PORT}"
  exit 2
fi

echo "== Start vnstock live adapter =="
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
deadline = time.time() + 60
while True:
    try:
        with urllib.request.urlopen(url, timeout=2) as response:
            payload = json.loads(response.read().decode("utf-8"))
            print(json.dumps(payload, ensure_ascii=False), flush=True)
            if not payload.get("dependency_available"):
                raise SystemExit("vnstock chưa được cài. Chạy: python3 -m pip install -U vnstock")
            break
    except SystemExit:
        raise
    except Exception:
        if time.time() > deadline:
            raise
        time.sleep(0.5)
PY

echo
echo "== Call AI Stock Analyst =="
VN_STOCK_PROVIDER=http \
VN_STOCK_API_BASE_URL="$BASE_URL" \
VN_STOCK_HTTP_TIMEOUT="${VN_STOCK_HTTP_TIMEOUT:-45}" \
LLM_MODEL="$MODEL" \
TEST_SYMBOL="$SYMBOL" \
python3 - <<'PY'
import importlib.util
import json
import os

symbol = os.environ.get("TEST_SYMBOL", "FPT")
spec = importlib.util.spec_from_file_location("ui", "mcp/vietnam_stock_mcp/ui_server.py")
ui = importlib.util.module_from_spec(spec)
assert spec.loader is not None
spec.loader.exec_module(ui)

result = ui.analyze_symbol(symbol, 500_000_000, 1)
commentary = ui.call_llm_commentary(result)
compact = ui.compact_for_llm(result)

print("Provider:", result.get("provider", {}).get("provider"), result.get("provider", {}).get("data_mode"))
print("Symbol:", result.get("symbol"))
print("Action:", result.get("trade_plan", {}).get("action_label"))
print("LLM enabled:", commentary.get("enabled"))
print("LLM source:", commentary.get("source"))
print("LLM model:", commentary.get("model"))
print()
print("Summary:")
print(commentary.get("summary") or "N/A")
print()
print("Signals:")
for item in commentary.get("signals") or []:
    print("-", item)
print()
print("Discipline:")
print(commentary.get("discipline") or "N/A")
print()
print("Payload sent to model:")
print(json.dumps(compact, ensure_ascii=False, indent=2)[:4000])
PY
