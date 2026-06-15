#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
SYMBOL="${1:-AUTO}"
CAPITAL="${2:-500 triệu}"
RISK="${3:-1%}"

find_codex() {
  if command -v codex >/dev/null 2>&1; then
    command -v codex
    return 0
  fi

  local candidate
  candidate="$(find "$HOME/.vscode/extensions" -path '*/bin/*/codex' -type f 2>/dev/null | sort | tail -n 1 || true)"
  if [[ -n "$candidate" ]]; then
    printf '%s\n' "$candidate"
    return 0
  fi

  return 1
}

CODEX_BIN="$(find_codex || true)"

if [[ -z "$CODEX_BIN" ]]; then
  echo "Không tìm thấy Codex CLI."
  echo "Mở VS Code/Codex extension hoặc thêm codex vào PATH rồi chạy lại."
  exit 1
fi

cd "$ROOT_DIR"

echo "== Kiểm tra MCP Vietnam Stock =="
python3 mcp/vietnam_stock_mcp/server.py --self-test >/tmp/vietnam-stock-mcp-self-test.json
python3 - <<'PY'
import json
from pathlib import Path

data = json.loads(Path("/tmp/vietnam-stock-mcp-self-test.json").read_text())
quote = data["checks"][0]
position = data["checks"][4]
screen = data["checks"][0]
print(f"OK: {data['tool_count']} tools")
print(f"Mã đề xuất mẫu: {screen.get('recommended_symbol')}")
quote = data["checks"][1]
print(f"Giá mẫu: {quote['symbol']} {quote['price']:,.0f} VND ({quote['date']})")
print(f"Vị thế mẫu: {position['quantity']} cp, vốn {position['capital']:,.0f} VND")
PY

echo
echo "== MCP server =="
"$CODEX_BIN" mcp list || true

echo
echo "== Bắt đầu demo Codex =="
SYMBOL_UPPER="$(printf '%s' "$SYMBOL" | tr '[:lower:]' '[:upper:]')"
if [[ "$SYMBOL_UPPER" == "AUTO" ]]; then
  DEMO_TARGET="Không nhập mã trước. Hãy gọi MCP tool screen_candidate_symbols(limit=5), giải thích vì sao chọn mã đề xuất tốt nhất, rồi phân tích mã đó bằng MCP vietnam-stock."
else
  DEMO_TARGET="Demo phân tích ${SYMBOL} bằng MCP vietnam-stock."
fi

"$CODEX_BIN" -C "$ROOT_DIR" \
"Đọc và dùng skill ở ./vietnam-stock-portfolio-decision/SKILL.md.

${DEMO_TARGET}
Tài khoản ${CAPITAL}, đang cầm 100% tiền mặt, rủi ro tối đa mỗi lệnh ${RISK}.
Hãy lấy market, news, fundamental, portfolio, risk từ MCP và trả kết quả theo format trong skill:
MARKET SUMMARY, NEWS SUMMARY, STOCK ANALYSIS, TRADE PLAN, CAPITAL PLAN, RISKS, NEXT ACTION.
Không đặt lệnh thật."
