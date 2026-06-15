#!/usr/bin/env python3
"""Mock external stock API used to test MCP HTTP provider integration."""

from __future__ import annotations

import importlib.util
import json
import os
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse


ROOT = Path(__file__).resolve().parents[1]
SERVER = ROOT / "mcp" / "vietnam_stock_mcp" / "server.py"

os.environ["VN_STOCK_PROVIDER"] = "sample"
spec = importlib.util.spec_from_file_location("vietnam_stock_sample_provider", SERVER)
mcp = importlib.util.module_from_spec(spec)
assert spec.loader is not None
spec.loader.exec_module(mcp)


def live(payload: dict) -> dict:
    payload = dict(payload)
    if payload.get("data_mode") != "missing":
        payload["source_data_mode"] = payload.get("data_mode")
        payload["data_mode"] = "live_provider"
    payload["provider"] = "mock_external_api"
    payload["simulated"] = True
    return payload


class Handler(BaseHTTPRequestHandler):
    def log_message(self, format: str, *args: object) -> None:
        return

    def send_json(self, payload: dict, status: int = 200) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self) -> None:
        parsed = urlparse(self.path)
        parts = [part for part in parsed.path.split("/") if part]
        params = parse_qs(parsed.query)

        try:
            if parsed.path == "/health":
                self.send_json({"ok": True, "provider": "mock_external_api", "simulated": True})
                return
            if parsed.path == "/symbols":
                self.send_json(live(mcp.available_symbols({})))
                return
            if parsed.path == "/screen":
                self.send_json(live(mcp.screen_candidate_symbols({"limit": params.get("limit", [5])[0]})))
                return
            if parsed.path == "/market/overview":
                self.send_json(live(mcp.get_market_overview({})))
                return
            if parsed.path == "/market/vnindex":
                self.send_json(live(mcp.get_vnindex({})))
                return
            if parsed.path == "/market/sector-flow":
                self.send_json(live(mcp.get_sector_flow({})))
                return
            if parsed.path == "/market/top-gainers":
                self.send_json(live(mcp.get_top_gainers({})))
                return
            if parsed.path == "/market/top-losers":
                self.send_json(live(mcp.get_top_losers({})))
                return
            if parsed.path == "/news/search":
                self.send_json(live(mcp.search_news({"query": params.get("query", [""])[0]})))
                return
            if parsed.path == "/news/macro":
                self.send_json(live(mcp.get_macro_news({})))
                return
            if parsed.path == "/news/global":
                self.send_json(live(mcp.get_global_news({})))
                return
            if parsed.path == "/portfolio":
                self.send_json(live(mcp.portfolio()))
                return

            if len(parts) >= 3 and parts[0] == "stocks":
                symbol = parts[1]
                endpoint = parts[2]
                if endpoint == "quote":
                    self.send_json(live(mcp.get_stock_quote({"symbol": symbol})))
                    return
                if endpoint == "ohlcv":
                    self.send_json(live(mcp.get_stock_ohlcv({"symbol": symbol, "limit": params.get("limit", [120])[0]})))
                    return
                if endpoint == "foreign-flow":
                    self.send_json(live(mcp.get_foreign_flow({"symbol": symbol})))
                    return

            if len(parts) >= 3 and parts[0] == "news":
                endpoint = parts[1]
                symbol = parts[2]
                if endpoint == "company":
                    self.send_json(live(mcp.get_company_news({"symbol": symbol})))
                    return
                if endpoint == "sentiment":
                    self.send_json(live(mcp.get_sentiment({"symbol": symbol})))
                    return

            if len(parts) >= 2 and parts[0] == "fundamentals":
                symbol = parts[1]
                if len(parts) == 2:
                    self.send_json(live(mcp.get_financial_statement({"symbol": symbol})))
                    return
                if parts[2] == "cashflow":
                    self.send_json(live(mcp.get_cashflow({"symbol": symbol})))
                    return

            self.send_json({"error": f"Unknown endpoint: {parsed.path}"}, 404)
        except Exception as exc:
            self.send_json({"error": str(exc)}, 500)


def main() -> None:
    port = int(os.environ.get("MOCK_STOCK_API_PORT", "8899"))
    server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    print(f"Mock external stock API running at http://127.0.0.1:{port}", flush=True)
    server.serve_forever()


if __name__ == "__main__":
    main()
