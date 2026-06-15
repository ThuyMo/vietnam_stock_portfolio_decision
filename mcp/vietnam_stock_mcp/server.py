#!/usr/bin/env python3
"""Offline-first MCP server for the Vietnam stock portfolio decision skill."""

from __future__ import annotations

import csv
import json
import math
import os
import sys
import time
import uuid
from pathlib import Path
from typing import Any, Callable
from urllib.parse import quote, urlencode
from urllib.request import Request, urlopen


ROOT = Path(__file__).resolve().parent
DATA_DIR = Path(os.environ.get("VN_STOCK_DATA_DIR", ROOT / "data")).resolve()
PROVIDER = os.environ.get("VN_STOCK_PROVIDER", "sample").strip().lower()
API_BASE_URL = os.environ.get("VN_STOCK_API_BASE_URL", "").strip().rstrip("/")
API_TOKEN = os.environ.get("VN_STOCK_API_TOKEN", "").strip()
HTTP_TIMEOUT = float(os.environ.get("VN_STOCK_HTTP_TIMEOUT", "30"))
ORDERS_FILE = DATA_DIR / "orders.jsonl"
NOTIFICATIONS_FILE = DATA_DIR / "notifications.jsonl"


def is_http_provider() -> bool:
    return PROVIDER in {"http", "http_live", "external_http"}


def provider_error(message: str) -> dict[str, Any]:
    return {
        "provider": PROVIDER,
        "data_mode": "provider_error",
        "error": message,
    }


def external_get(path: str, query: dict[str, Any] | None = None) -> dict[str, Any]:
    if not API_BASE_URL:
        return provider_error("VN_STOCK_API_BASE_URL chưa được cấu hình.")
    url = f"{API_BASE_URL}{path}"
    if query:
        clean_query = {key: value for key, value in query.items() if value is not None}
        if clean_query:
            url = f"{url}?{urlencode(clean_query)}"
    headers = {"Accept": "application/json"}
    if API_TOKEN:
        headers["Authorization"] = f"Bearer {API_TOKEN}"
    try:
        with urlopen(Request(url, headers=headers), timeout=HTTP_TIMEOUT) as response:
            payload = json.loads(response.read().decode("utf-8"))
    except Exception as exc:
        return provider_error(f"Lỗi gọi external API {url}: {exc}")
    if isinstance(payload, dict):
        payload.setdefault("provider", PROVIDER)
        payload.setdefault("data_mode", "live_provider")
        payload.setdefault("external_api_url", url)
        return payload
    return {"provider": PROVIDER, "data_mode": "live_provider", "external_api_url": url, "items": payload}


def load_json(name: str, default: Any) -> Any:
    path = DATA_DIR / name
    if not path.exists():
        return default
    with path.open("r", encoding="utf-8") as handle:
        return json.load(handle)


def append_jsonl(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(payload, ensure_ascii=False) + "\n")


def provider_status(_: dict[str, Any] | None = None) -> dict[str, Any]:
    mode = "live_provider" if PROVIDER in {"mock_live", "http", "http_live", "external_http"} else "offline_sample"
    return {
        "provider": PROVIDER,
        "data_mode": mode,
        "simulated": PROVIDER == "mock_live",
        "api_base_url": API_BASE_URL if is_http_provider() else None,
        "checked_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "note": (
            "Mock live provider: dùng dữ liệu local để test luồng live_provider, không phải dữ liệu realtime."
            if PROVIDER == "mock_live"
            else "HTTP live provider: MCP gọi dữ liệu qua VN_STOCK_API_BASE_URL."
            if is_http_provider()
            else "Sample provider: dùng dữ liệu offline/local."
        ),
    }


def with_provider_metadata(payload: dict[str, Any]) -> dict[str, Any]:
    if PROVIDER != "mock_live" or not isinstance(payload, dict):
        return payload
    decorated = dict(payload)
    if decorated.get("data_mode") != "missing":
        decorated["source_data_mode"] = decorated.get("data_mode")
        decorated["data_mode"] = "live_provider"
    decorated["provider"] = "mock_live"
    decorated["simulated"] = True
    decorated["provider_note"] = "Mock live provider để test integration; không phải dữ liệu thị trường realtime."
    return decorated


def symbol_key(symbol: str | None) -> str:
    return (symbol or "FPT").upper().strip()


def csv_candidates(symbol: str) -> list[Path]:
    sym = symbol_key(symbol)
    lower = sym.lower()
    return [
        DATA_DIR / f"{sym}.csv",
        DATA_DIR / f"{lower}.csv",
        DATA_DIR / f"sample_{lower}.csv",
        DATA_DIR / f"sample_{sym}.csv",
    ]


def load_ohlcv(symbol: str) -> list[dict[str, Any]]:
    for path in csv_candidates(symbol):
        if path.exists():
            with path.open("r", encoding="utf-8-sig", newline="") as handle:
                rows = []
                for row in csv.DictReader(handle):
                    normalized = {k.lower().strip(): v for k, v in row.items()}
                    rows.append(
                        {
                            "date": normalized.get("date") or normalized.get("time"),
                            "open": float(normalized.get("open", 0) or 0),
                            "high": float(normalized.get("high", 0) or 0),
                            "low": float(normalized.get("low", 0) or 0),
                            "close": float(normalized.get("close", 0) or 0),
                            "volume": int(float(normalized.get("volume", 0) or 0)),
                            "source_file": str(path),
                        }
                    )
                return rows
    return []


def available_symbols(_: dict[str, Any] | None = None) -> dict[str, Any]:
    if is_http_provider():
        return external_get("/symbols")
    symbols: set[str] = set()
    for path in DATA_DIR.glob("*.csv"):
        name = path.stem
        if name.startswith("sample_"):
            name = name.removeprefix("sample_")
        symbols.add(name.upper())
    for item in news_items():
        if item.get("symbol"):
            symbols.add(str(item["symbol"]).upper())
    symbols.update(load_json("fundamentals.json", {}).keys())
    return {"data_mode": "local_files", "symbols": sorted(symbols)}


def screen_candidate_symbols(args: dict[str, Any]) -> dict[str, Any]:
    if is_http_provider():
        return external_get("/screen", {"limit": int(args.get("limit", 5) or 5)})
    limit = int(args.get("limit", 5) or 5)
    candidates = []
    sentiment_scores = {"Very Negative": 10, "Negative": 30, "Neutral": 50, "Positive": 72, "Very Positive": 90}
    for symbol in available_symbols({})["symbols"]:
        rows = load_ohlcv(symbol)
        if len(rows) < 2:
            continue
        last = rows[-1]
        prev = rows[-2]
        first = rows[0]
        change_pct = (last["close"] - prev["close"]) / prev["close"] * 100 if prev["close"] else 0
        trend_pct = (last["close"] - first["close"]) / first["close"] * 100 if first["close"] else 0
        avg_volume = sum(row["volume"] for row in rows) / len(rows)
        volume_ratio = last["volume"] / avg_volume if avg_volume else 0
        f = fundamentals(symbol)
        sentiment = get_sentiment({"symbol": symbol})
        growth_score = 0
        if f.get("revenue_growth_pct") is not None:
            growth_score += min(float(f["revenue_growth_pct"]), 30)
        if f.get("profit_growth_pct") is not None:
            growth_score += min(float(f["profit_growth_pct"]), 30)
        if f.get("roe_pct") is not None:
            growth_score += min(float(f["roe_pct"]), 30)
        score = (
            45
            + min(max(trend_pct, -10), 15) * 1.5
            + min(max(change_pct, -5), 5) * 1.2
            + min(max(volume_ratio - 1, -0.5), 1.5) * 10
            + growth_score * 0.35
            + (sentiment_scores.get(sentiment.get("sentiment", "Neutral"), 50) - 50) * 0.25
        )
        candidates.append(
            {
                "symbol": symbol,
                "score": round(max(0, min(score, 100)), 1),
                "last_price": last["close"],
                "last_date": last["date"],
                "change_pct": round(change_pct, 2),
                "trend_pct_from_first_row": round(trend_pct, 2),
                "volume_ratio_vs_csv_average": round(volume_ratio, 2),
                "sentiment": sentiment.get("sentiment"),
                "data_mode": "local_screen",
                "reason": "Xếp hạng từ xu hướng OHLCV local, xác nhận khối lượng, fundamental mẫu và sentiment mẫu.",
            }
        )
    ranked = sorted(candidates, key=lambda item: item["score"], reverse=True)[:limit]
    return {
        "data_mode": "local_screen",
        "recommended_symbol": ranked[0]["symbol"] if ranked else None,
        "candidates": ranked,
        "note": "Sàng lọc offline từ file local. Cần dữ liệu market/news/fundamental realtime trước khi giao dịch thật.",
    }


def get_market_overview(_: dict[str, Any]) -> dict[str, Any]:
    if is_http_provider():
        return external_get("/market/overview")
    return load_json(
        "market_overview.json",
        {
            "data_mode": "offline_sample",
            "market_regime": "Neutral",
            "market_score_hint": 62,
            "breadth": {"advancers": 188, "decliners": 214, "unchanged": 73},
            "liquidity": {"value_vnd_billion": 18950, "assessment": "Average"},
            "note": "Sample market data. Replace data files or provider adapter for live usage.",
        },
    )


def get_vnindex(_: dict[str, Any]) -> dict[str, Any]:
    if is_http_provider():
        return external_get("/market/vnindex")
    overview = get_market_overview({})
    return overview.get(
        "vnindex",
        {
            "symbol": "VNINDEX",
            "close": 1305.4,
            "change_pct": 0.28,
            "trend": "Sideways above 20-day average",
            "data_mode": overview.get("data_mode", "offline_sample"),
        },
    )


def get_sector_flow(_: dict[str, Any]) -> dict[str, Any]:
    if is_http_provider():
        return external_get("/market/sector-flow")
    return load_json(
        "sector_flow.json",
        {
            "data_mode": "offline_sample",
            "leaders": ["Technology", "Banking"],
            "laggards": ["Real Estate", "Materials"],
            "net_flow": [
                {"sector": "Technology", "value_vnd_billion": 420},
                {"sector": "Banking", "value_vnd_billion": 310},
                {"sector": "Real Estate", "value_vnd_billion": -260},
            ],
        },
    )


def get_stock_ohlcv(args: dict[str, Any]) -> dict[str, Any]:
    symbol = symbol_key(args.get("symbol"))
    if is_http_provider():
        return external_get(f"/stocks/{quote(symbol)}/ohlcv", {"limit": int(args.get("limit", 120) or 120)})
    rows = load_ohlcv(symbol)
    limit = int(args.get("limit", 120) or 120)
    return {
        "symbol": symbol,
        "data_mode": "csv_local" if rows else "missing",
        "count": len(rows[-limit:]),
        "ohlcv": rows[-limit:],
        "note": None if rows else f"No CSV found for {symbol} in {DATA_DIR}",
    }


def get_stock_quote(args: dict[str, Any]) -> dict[str, Any]:
    symbol = symbol_key(args.get("symbol"))
    if is_http_provider():
        return external_get(f"/stocks/{quote(symbol)}/quote")
    rows = load_ohlcv(symbol)
    if len(rows) >= 2:
        last = rows[-1]
        prev = rows[-2]
        change = last["close"] - prev["close"]
        change_pct = (change / prev["close"] * 100) if prev["close"] else 0
        return {
            "symbol": symbol,
            "data_mode": "csv_local",
            "date": last["date"],
            "price": last["close"],
            "change": round(change, 2),
            "change_pct": round(change_pct, 2),
            "volume": last["volume"],
        }
    return {
        "symbol": symbol,
        "data_mode": "missing",
        "note": f"No quote data found for {symbol}. Add CSV to {DATA_DIR}.",
    }


def get_foreign_flow(args: dict[str, Any]) -> dict[str, Any]:
    symbol = symbol_key(args.get("symbol"))
    if is_http_provider():
        return external_get(f"/stocks/{quote(symbol)}/foreign-flow")
    flow = load_json("foreign_flow.json", {})
    return flow.get(
        symbol,
        {
            "symbol": symbol,
            "data_mode": "offline_sample",
            "net_buy_vnd_billion": 18.5 if symbol == "FPT" else 0,
            "assessment": "Slight net buy" if symbol == "FPT" else "No local data",
        },
    )


def get_top_gainers(_: dict[str, Any]) -> dict[str, Any]:
    if is_http_provider():
        return external_get("/market/top-gainers")
    return load_json(
        "top_gainers.json",
        {"data_mode": "offline_sample", "items": [{"symbol": "FPT", "change_pct": 1.25}]},
    )


def get_top_losers(_: dict[str, Any]) -> dict[str, Any]:
    if is_http_provider():
        return external_get("/market/top-losers")
    return load_json(
        "top_losers.json",
        {"data_mode": "offline_sample", "items": [{"symbol": "NVL", "change_pct": -2.1}]},
    )


def news_items() -> list[dict[str, Any]]:
    return load_json(
        "news.json",
        [
            {
                "symbol": "FPT",
                "title": "FPT keeps technology demand momentum in sample dataset",
                "sentiment": "Positive",
                "impact": "Business outlook supportive, verify with live news before trading.",
                "source": "offline_sample",
            }
        ],
    )


def search_news(args: dict[str, Any]) -> dict[str, Any]:
    if is_http_provider():
        return external_get("/news/search", {"query": args.get("query", "")})
    query = str(args.get("query", "")).lower()
    items = [item for item in news_items() if query in json.dumps(item, ensure_ascii=False).lower()]
    return {"query": args.get("query"), "data_mode": "offline_sample", "items": items}


def get_company_news(args: dict[str, Any]) -> dict[str, Any]:
    symbol = symbol_key(args.get("symbol"))
    if is_http_provider():
        return external_get(f"/news/company/{quote(symbol)}")
    items = [item for item in news_items() if item.get("symbol", "").upper() == symbol]
    return {"symbol": symbol, "data_mode": "offline_sample", "items": items}


def get_macro_news(_: dict[str, Any]) -> dict[str, Any]:
    if is_http_provider():
        return external_get("/news/macro")
    return load_json(
        "macro_news.json",
        {
            "data_mode": "offline_sample",
            "items": [
                {
                    "title": "Vietnam macro backdrop remains sample-neutral",
                    "sentiment": "Neutral",
                    "impact": "Use live macro data for production decisions.",
                }
            ],
        },
    )


def get_global_news(_: dict[str, Any]) -> dict[str, Any]:
    if is_http_provider():
        return external_get("/news/global")
    return load_json(
        "global_news.json",
        {
            "data_mode": "offline_sample",
            "items": [
                {
                    "title": "Global risk appetite mixed in sample dataset",
                    "sentiment": "Neutral",
                    "impact": "No strong global confirmation from offline sample.",
                }
            ],
        },
    )


def get_sentiment(args: dict[str, Any]) -> dict[str, Any]:
    symbol = symbol_key(args.get("symbol"))
    if is_http_provider():
        return external_get(f"/news/sentiment/{quote(symbol)}")
    items = get_company_news({"symbol": symbol})["items"]
    if not items:
        return {"symbol": symbol, "sentiment": "Neutral", "score": 50, "data_mode": "missing"}
    scores = {"Very Negative": 10, "Negative": 30, "Neutral": 50, "Positive": 72, "Very Positive": 90}
    avg = sum(scores.get(item.get("sentiment", "Neutral"), 50) for item in items) / len(items)
    label = "Positive" if avg >= 65 else "Negative" if avg <= 40 else "Neutral"
    return {"symbol": symbol, "sentiment": label, "score": round(avg), "data_mode": "offline_sample"}


def fundamentals(symbol: str) -> dict[str, Any]:
    if is_http_provider():
        return external_get(f"/fundamentals/{quote(symbol_key(symbol))}")
    data = load_json("fundamentals.json", {})
    return data.get(
        symbol_key(symbol),
        {
            "symbol": symbol_key(symbol),
            "data_mode": "offline_sample" if symbol_key(symbol) == "FPT" else "missing",
            "revenue_growth_pct": 19.5 if symbol_key(symbol) == "FPT" else None,
            "profit_growth_pct": 20.1 if symbol_key(symbol) == "FPT" else None,
            "roe_pct": 27.0 if symbol_key(symbol) == "FPT" else None,
            "pe": 23.8 if symbol_key(symbol) == "FPT" else None,
            "pb": 5.4 if symbol_key(symbol) == "FPT" else None,
            "valuation_note": "Sample valuation; replace with live provider before real trading.",
        },
    )


def get_financial_statement(args: dict[str, Any]) -> dict[str, Any]:
    return fundamentals(args.get("symbol"))


def get_income_statement(args: dict[str, Any]) -> dict[str, Any]:
    symbol = symbol_key(args.get("symbol"))
    data = fundamentals(symbol)
    return {
        "symbol": data.get("symbol", symbol),
        "data_mode": data.get("data_mode", "missing"),
        "revenue_growth_pct": data.get("revenue_growth_pct"),
        "profit_growth_pct": data.get("profit_growth_pct"),
    }


def get_balance_sheet(args: dict[str, Any]) -> dict[str, Any]:
    symbol = symbol_key(args.get("symbol"))
    data = fundamentals(symbol)
    return {"symbol": data.get("symbol", symbol), "data_mode": data.get("data_mode", "missing"), "roe_pct": data.get("roe_pct")}


def get_cashflow(args: dict[str, Any]) -> dict[str, Any]:
    if is_http_provider():
        return external_get(f"/fundamentals/{quote(symbol_key(args.get('symbol')))}/cashflow")
    return {
        "symbol": symbol_key(args.get("symbol")),
        "data_mode": "offline_sample",
        "operating_cashflow_note": "Positive sample cashflow profile; configure live data for production.",
    }


def get_pe_pb(args: dict[str, Any]) -> dict[str, Any]:
    symbol = symbol_key(args.get("symbol"))
    data = fundamentals(symbol)
    return {"symbol": data.get("symbol", symbol), "data_mode": data.get("data_mode", "missing"), "pe": data.get("pe"), "pb": data.get("pb")}


def get_growth_metrics(args: dict[str, Any]) -> dict[str, Any]:
    symbol = symbol_key(args.get("symbol"))
    data = fundamentals(symbol)
    return {
        "symbol": data.get("symbol", symbol),
        "data_mode": data.get("data_mode", "missing"),
        "revenue_growth_pct": data.get("revenue_growth_pct"),
        "profit_growth_pct": data.get("profit_growth_pct"),
        "roe_pct": data.get("roe_pct"),
    }


def get_valuation(args: dict[str, Any]) -> dict[str, Any]:
    symbol = symbol_key(args.get("symbol"))
    data = fundamentals(symbol)
    return {
        "symbol": data.get("symbol", symbol),
        "data_mode": data.get("data_mode", "missing"),
        "pe": data.get("pe"),
        "pb": data.get("pb"),
        "valuation_note": data.get("valuation_note"),
    }


def portfolio() -> dict[str, Any]:
    if is_http_provider():
        return external_get("/portfolio")
    return load_json(
        "portfolio.json",
        {
            "cash_balance": 500_000_000,
            "buying_power": 500_000_000,
            "positions": [],
            "transaction_history": [],
        },
    )


def get_cash_balance(_: dict[str, Any]) -> dict[str, Any]:
    return {"cash_balance": portfolio().get("cash_balance", 0), "currency": "VND"}


def get_buying_power(_: dict[str, Any]) -> dict[str, Any]:
    return {"buying_power": portfolio().get("buying_power", 0), "currency": "VND"}


def get_positions(_: dict[str, Any]) -> dict[str, Any]:
    return {"positions": portfolio().get("positions", [])}


def get_portfolio_pnl(_: dict[str, Any]) -> dict[str, Any]:
    positions = portfolio().get("positions", [])
    total_cost = sum(float(p.get("avg_price", 0)) * int(p.get("quantity", 0)) for p in positions)
    total_market = 0.0
    for position in positions:
        quote = get_stock_quote({"symbol": position.get("symbol")})
        price = float(quote.get("price") or position.get("avg_price", 0))
        total_market += price * int(position.get("quantity", 0))
    pnl = total_market - total_cost
    return {"pnl": round(pnl), "pnl_pct": round(pnl / total_cost * 100, 2) if total_cost else 0}


def get_transaction_history(_: dict[str, Any]) -> dict[str, Any]:
    return {"transaction_history": portfolio().get("transaction_history", [])}


def calculate_position_size(args: dict[str, Any]) -> dict[str, Any]:
    account_value = float(args.get("account_value") or portfolio().get("buying_power", 0))
    entry_price = float(args.get("entry_price") or 0)
    stop_loss = float(args.get("stop_loss") or 0)
    risk_pct = float(args.get("risk_pct", 1.0))
    max_position_pct = float(args.get("max_position_pct", 25.0))
    if entry_price <= 0 or stop_loss <= 0 or entry_price <= stop_loss:
        return {"error": "entry_price must be greater than stop_loss and both must be positive"}
    risk_amount = account_value * risk_pct / 100
    risk_per_share = entry_price - stop_loss
    raw_quantity = math.floor(risk_amount / risk_per_share)
    max_capital = account_value * max_position_pct / 100
    max_quantity = math.floor(max_capital / entry_price)
    quantity = max(0, min(raw_quantity, max_quantity))
    return {
        "account_value": round(account_value),
        "risk_pct": risk_pct,
        "risk_amount": round(risk_amount),
        "risk_per_share": round(risk_per_share, 2),
        "quantity": quantity,
        "capital": round(quantity * entry_price),
        "portfolio_weight_pct": round(quantity * entry_price / account_value * 100, 2) if account_value else 0,
    }


def calculate_var(args: dict[str, Any]) -> dict[str, Any]:
    portfolio_value = float(args.get("portfolio_value") or portfolio().get("buying_power", 0))
    daily_volatility_pct = float(args.get("daily_volatility_pct", 2.0))
    confidence_z = float(args.get("confidence_z", 1.65))
    var_amount = portfolio_value * daily_volatility_pct / 100 * confidence_z
    return {"portfolio_value": round(portfolio_value), "var_1d": round(var_amount), "confidence_z": confidence_z}


def calculate_max_loss(args: dict[str, Any]) -> dict[str, Any]:
    entry_price = float(args.get("entry_price") or 0)
    stop_loss = float(args.get("stop_loss") or 0)
    quantity = int(args.get("quantity") or 0)
    return {"max_loss": round(max(0, entry_price - stop_loss) * quantity), "currency": "VND"}


def calculate_risk_reward(args: dict[str, Any]) -> dict[str, Any]:
    entry_price = float(args.get("entry_price") or 0)
    stop_loss = float(args.get("stop_loss") or 0)
    take_profit = float(args.get("take_profit") or 0)
    risk = entry_price - stop_loss
    reward = take_profit - entry_price
    ratio = reward / risk if risk > 0 else 0
    return {"risk": round(risk, 2), "reward": round(reward, 2), "risk_reward": round(ratio, 2)}


def calculate_portfolio_risk(_: dict[str, Any]) -> dict[str, Any]:
    positions = portfolio().get("positions", [])
    estimated_risk = sum(float(p.get("risk_amount", 0)) for p in positions)
    account_value = portfolio().get("cash_balance", 0) + sum(
        float(p.get("avg_price", 0)) * int(p.get("quantity", 0)) for p in positions
    )
    return {
        "estimated_open_risk": round(estimated_risk),
        "portfolio_risk_pct": round(estimated_risk / account_value * 100, 2) if account_value else 0,
        "rule": "Total risk should stay <= 5%",
    }


def place_order(side: str, args: dict[str, Any]) -> dict[str, Any]:
    confirmed = bool(args.get("confirmed", False))
    paper_trading = bool(args.get("paper_trading", True))
    if not confirmed:
        return {
            "status": "rejected_confirmation_required",
            "message": "Order not placed. User confirmation is required.",
        }
    if not paper_trading:
        return {
            "status": "rejected_live_broker_not_configured",
            "message": "Live broker execution is disabled in this local MCP server.",
        }
    order = {
        "order_id": f"PAPER-{uuid.uuid4().hex[:10].upper()}",
        "side": side,
        "symbol": symbol_key(args.get("symbol")),
        "quantity": int(args.get("quantity") or 0),
        "price": float(args.get("price") or 0),
        "status": "paper_submitted",
        "created_at": int(time.time()),
    }
    append_jsonl(ORDERS_FILE, order)
    return order


def place_buy_order(args: dict[str, Any]) -> dict[str, Any]:
    return place_order("BUY", args)


def place_sell_order(args: dict[str, Any]) -> dict[str, Any]:
    return place_order("SELL", args)


def cancel_order(args: dict[str, Any]) -> dict[str, Any]:
    return {"order_id": args.get("order_id"), "status": "paper_cancel_requested"}


def modify_order(args: dict[str, Any]) -> dict[str, Any]:
    return {"order_id": args.get("order_id"), "status": "paper_modify_requested", "changes": args}


def get_order_status(args: dict[str, Any]) -> dict[str, Any]:
    order_id = args.get("order_id")
    if not ORDERS_FILE.exists():
        return {"order_id": order_id, "status": "not_found"}
    with ORDERS_FILE.open("r", encoding="utf-8") as handle:
        for line in handle:
            order = json.loads(line)
            if order.get("order_id") == order_id:
                return order
    return {"order_id": order_id, "status": "not_found"}


def send_notification(channel: str, args: dict[str, Any]) -> dict[str, Any]:
    payload = {
        "channel": channel,
        "recipient": args.get("recipient"),
        "message": args.get("message"),
        "status": "logged_offline",
        "created_at": int(time.time()),
    }
    append_jsonl(NOTIFICATIONS_FILE, payload)
    return payload


def send_telegram(args: dict[str, Any]) -> dict[str, Any]:
    return send_notification("telegram", args)


def send_email(args: dict[str, Any]) -> dict[str, Any]:
    return send_notification("email", args)


def send_zalo(args: dict[str, Any]) -> dict[str, Any]:
    return send_notification("zalo", args)


TOOLS: dict[str, tuple[str, dict[str, Any], Callable[[dict[str, Any]], dict[str, Any]]]] = {}


def register(name: str, description: str, handler: Callable[[dict[str, Any]], dict[str, Any]], properties: dict[str, Any] | None = None) -> None:
    def wrapped_handler(args: dict[str, Any]) -> dict[str, Any]:
        return with_provider_metadata(handler(args))

    TOOLS[name] = (
        description,
        {"type": "object", "properties": properties or {}, "additionalProperties": True},
        wrapped_handler,
    )


SYMBOL_ARG = {"symbol": {"type": "string", "description": "Vietnam stock ticker, for example FPT"}}

for tool_name, desc, fn, props in [
    ("provider_status", "Show configured data provider mode.", provider_status, {}),
    ("available_symbols", "List symbols found in local MCP data files.", available_symbols, {}),
    ("screen_candidate_symbols", "Rank local symbols and recommend a candidate for analysis.", screen_candidate_symbols, {"limit": {"type": "integer"}}),
    ("get_market_overview", "Get offline/sample Vietnam market overview.", get_market_overview, {}),
    ("get_vnindex", "Get VNINDEX snapshot.", get_vnindex, {}),
    ("get_sector_flow", "Get sector flow snapshot.", get_sector_flow, {}),
    ("get_stock_quote", "Get latest quote from local CSV.", get_stock_quote, SYMBOL_ARG),
    ("get_stock_ohlcv", "Get OHLCV rows from local CSV.", get_stock_ohlcv, SYMBOL_ARG | {"limit": {"type": "integer"}}),
    ("get_foreign_flow", "Get foreign flow by symbol.", get_foreign_flow, SYMBOL_ARG),
    ("get_top_gainers", "Get sample top gainers.", get_top_gainers, {}),
    ("get_top_losers", "Get sample top losers.", get_top_losers, {}),
    ("search_news", "Search local/sample news.", search_news, {"query": {"type": "string"}}),
    ("get_company_news", "Get company news by symbol.", get_company_news, SYMBOL_ARG),
    ("get_macro_news", "Get macro news.", get_macro_news, {}),
    ("get_global_news", "Get global news.", get_global_news, {}),
    ("get_sentiment", "Get sentiment by symbol.", get_sentiment, SYMBOL_ARG),
    ("get_financial_statement", "Get financial statement summary.", get_financial_statement, SYMBOL_ARG),
    ("get_income_statement", "Get income statement summary.", get_income_statement, SYMBOL_ARG),
    ("get_balance_sheet", "Get balance sheet summary.", get_balance_sheet, SYMBOL_ARG),
    ("get_cashflow", "Get cashflow summary.", get_cashflow, SYMBOL_ARG),
    ("get_pe_pb", "Get PE/PB valuation metrics.", get_pe_pb, SYMBOL_ARG),
    ("get_growth_metrics", "Get growth metrics.", get_growth_metrics, SYMBOL_ARG),
    ("get_valuation", "Get valuation summary.", get_valuation, SYMBOL_ARG),
    ("get_cash_balance", "Get cash balance.", get_cash_balance, {}),
    ("get_buying_power", "Get buying power.", get_buying_power, {}),
    ("get_positions", "Get current positions.", get_positions, {}),
    ("get_portfolio_pnl", "Get portfolio PnL.", get_portfolio_pnl, {}),
    ("get_transaction_history", "Get transaction history.", get_transaction_history, {}),
    ("calculate_position_size", "Calculate disciplined position size.", calculate_position_size, {}),
    ("calculate_var", "Calculate simple one-day VaR.", calculate_var, {}),
    ("calculate_max_loss", "Calculate max loss to stop loss.", calculate_max_loss, {}),
    ("calculate_risk_reward", "Calculate risk/reward ratio.", calculate_risk_reward, {}),
    ("calculate_portfolio_risk", "Calculate portfolio risk.", calculate_portfolio_risk, {}),
    ("place_buy_order", "Place paper buy order only after confirmation.", place_buy_order, {}),
    ("place_sell_order", "Place paper sell order only after confirmation.", place_sell_order, {}),
    ("cancel_order", "Cancel paper order.", cancel_order, {"order_id": {"type": "string"}}),
    ("modify_order", "Modify paper order.", modify_order, {"order_id": {"type": "string"}}),
    ("get_order_status", "Get paper order status.", get_order_status, {"order_id": {"type": "string"}}),
    ("send_telegram", "Log Telegram notification offline.", send_telegram, {}),
    ("send_email", "Log email notification offline.", send_email, {}),
    ("send_zalo", "Log Zalo notification offline.", send_zalo, {}),
]:
    register(tool_name, desc, fn, props)


def tool_list() -> list[dict[str, Any]]:
    return [
        {"name": name, "description": desc, "inputSchema": schema}
        for name, (desc, schema, _) in sorted(TOOLS.items())
    ]


def handle_request(request: dict[str, Any]) -> dict[str, Any] | None:
    method = request.get("method")
    request_id = request.get("id")
    if method == "initialize":
        return {
            "jsonrpc": "2.0",
            "id": request_id,
            "result": {
                "protocolVersion": "2024-11-05",
                "capabilities": {"tools": {}},
                "serverInfo": {"name": "vietnam-stock-mcp", "version": "0.1.0"},
            },
        }
    if method == "notifications/initialized":
        return None
    if method == "tools/list":
        return {"jsonrpc": "2.0", "id": request_id, "result": {"tools": tool_list()}}
    if method == "tools/call":
        params = request.get("params", {})
        name = params.get("name")
        args = params.get("arguments") or {}
        if name not in TOOLS:
            return {
                "jsonrpc": "2.0",
                "id": request_id,
                "error": {"code": -32601, "message": f"Unknown tool: {name}"},
            }
        try:
            result = TOOLS[name][2](args)
            return {
                "jsonrpc": "2.0",
                "id": request_id,
                "result": {
                    "content": [{"type": "text", "text": json.dumps(result, ensure_ascii=False, indent=2)}]
                },
            }
        except Exception as exc:
            return {
                "jsonrpc": "2.0",
                "id": request_id,
                "error": {"code": -32000, "message": str(exc)},
            }
    if request_id is None:
        return None
    return {
        "jsonrpc": "2.0",
        "id": request_id,
        "error": {"code": -32601, "message": f"Unsupported method: {method}"},
    }


def run_stdio() -> None:
    for line in sys.stdin:
        if not line.strip():
            continue
        response = handle_request(json.loads(line))
        if response is not None:
            print(json.dumps(response, ensure_ascii=False), flush=True)


def self_test() -> None:
    checks = [
        screen_candidate_symbols({"limit": 3}),
        get_stock_quote({"symbol": "FPT"}),
        get_company_news({"symbol": "FPT"}),
        calculate_risk_reward({"entry_price": 100, "stop_loss": 95, "take_profit": 112}),
        calculate_position_size({"account_value": 500_000_000, "entry_price": 100_000, "stop_loss": 95_000}),
    ]
    print(json.dumps({"ok": True, "checks": checks, "tool_count": len(TOOLS)}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    if "--self-test" in sys.argv:
        self_test()
    else:
        run_stdio()
