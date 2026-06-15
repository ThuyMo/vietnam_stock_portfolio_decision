#!/usr/bin/env python3
"""Smoke-test the Vietnam stock MCP server over stdio JSON-RPC."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
SERVER = ROOT / "mcp" / "vietnam_stock_mcp" / "server.py"


class McpClient:
    def __init__(self) -> None:
        self.proc = subprocess.Popen(
            [sys.executable, str(SERVER)],
            cwd=str(ROOT),
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            bufsize=1,
        )
        self.next_id = 1

    def request(self, method: str, params: dict | None = None) -> dict:
        assert self.proc.stdin is not None
        assert self.proc.stdout is not None
        request_id = self.next_id
        self.next_id += 1
        payload = {"jsonrpc": "2.0", "id": request_id, "method": method}
        if params is not None:
            payload["params"] = params
        self.proc.stdin.write(json.dumps(payload) + "\n")
        self.proc.stdin.flush()
        line = self.proc.stdout.readline()
        if not line:
            stderr = self.proc.stderr.read() if self.proc.stderr else ""
            raise RuntimeError(f"No response from MCP server. stderr={stderr}")
        response = json.loads(line)
        if "error" in response:
            raise RuntimeError(response["error"])
        return response["result"]

    def notify(self, method: str, params: dict | None = None) -> None:
        assert self.proc.stdin is not None
        payload = {"jsonrpc": "2.0", "method": method}
        if params is not None:
            payload["params"] = params
        self.proc.stdin.write(json.dumps(payload) + "\n")
        self.proc.stdin.flush()

    def close(self) -> None:
        if self.proc.stdin:
            self.proc.stdin.close()
        self.proc.terminate()
        try:
            self.proc.wait(timeout=2)
        except subprocess.TimeoutExpired:
            self.proc.kill()


def tool_call(client: McpClient, name: str, arguments: dict | None = None) -> dict:
    result = client.request("tools/call", {"name": name, "arguments": arguments or {}})
    text = result["content"][0]["text"]
    return json.loads(text)


def main() -> None:
    client = McpClient()
    try:
        init = client.request(
            "initialize",
            {
                "protocolVersion": "2024-11-05",
                "capabilities": {},
                "clientInfo": {"name": "vietnam-stock-mcp-smoke-test", "version": "0.1.0"},
            },
        )
        client.notify("notifications/initialized")
        tools = client.request("tools/list")["tools"]
        tool_names = {tool["name"] for tool in tools}

        required = {
            "screen_candidate_symbols",
            "available_symbols",
            "get_stock_quote",
            "get_stock_ohlcv",
            "get_market_overview",
            "get_company_news",
            "get_financial_statement",
            "calculate_position_size",
            "calculate_risk_reward",
        }
        missing = sorted(required - tool_names)
        if missing:
            raise RuntimeError(f"Missing tools: {', '.join(missing)}")

        screen = tool_call(client, "screen_candidate_symbols", {"limit": 5})
        quote = tool_call(client, "get_stock_quote", {"symbol": screen["recommended_symbol"] or "FPT"})
        provider = tool_call(client, "provider_status")
        rr = tool_call(
            client,
            "calculate_risk_reward",
            {"entry_price": 127600, "stop_loss": 121200, "take_profit": 141700},
        )
        position = tool_call(
            client,
            "calculate_position_size",
            {"account_value": 500_000_000, "entry_price": 127600, "stop_loss": 121200, "risk_pct": 1},
        )

        provider_name = os.environ.get("VN_STOCK_PROVIDER")
        if provider_name in {"mock_live", "http", "http_live", "external_http"} and quote.get("data_mode") != "live_provider":
            raise RuntimeError(f"Expected live_provider data_mode, got {quote.get('data_mode')}")

        print("Test MCP stdio: PASS")
        print(f"Server: {init['serverInfo']['name']} {init['serverInfo']['version']}")
        print(f"Số lượng tool: {len(tools)}")
        print(f"Provider: {provider['provider']} · data_mode={provider['data_mode']} · simulated={provider['simulated']}")
        print(f"Mã đề xuất: {screen['recommended_symbol']}")
        print(f"Giá: {quote['symbol']} {quote.get('price')} ({quote.get('date')}) · data_mode={quote.get('data_mode')}")
        print(f"Risk/reward: {rr['risk_reward']}")
        print(f"Khối lượng đề xuất: {position['quantity']} cp, vốn {position['capital']} VND")
    finally:
        client.close()


if __name__ == "__main__":
    main()
