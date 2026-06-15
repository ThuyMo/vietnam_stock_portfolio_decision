#!/usr/bin/env python3
"""HTTP adapter that exposes vnstock data in the MCP live-provider schema."""

from __future__ import annotations

import json
import math
import os
import sys
import time
from datetime import date, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlparse


ROOT = Path(__file__).resolve().parents[1]
DATA_DIR = ROOT / "mcp" / "vietnam_stock_mcp" / "data"
DEFAULT_SYMBOLS = os.environ.get(
    "VNSTOCK_SYMBOLS",
    "FPT,VCB,ACB,TCB,MWG,HPG,VNM,VIC,VHM,SSI",
)
VNSTOCK_SOURCE = os.environ.get("VNSTOCK_SOURCE", "KBS")
VNSTOCK_API_KEY = os.environ.get("VNSTOCK_API_KEY") or os.environ.get("VN_STOCK_API_TOKEN")
VNSTOCK_CACHE_SECONDS = int(os.environ.get("VNSTOCK_CACHE_SECONDS", "60"))
CACHE: dict[str, tuple[float, Any]] = {}


def import_vnstock() -> tuple[Any | None, str | None]:
    try:
        import vnstock  # type: ignore
    except BaseException as exc:
        return None, str(exc)
    return vnstock, None


VNSTOCK, VNSTOCK_IMPORT_ERROR = import_vnstock()
if VNSTOCK is not None and VNSTOCK_API_KEY:
    register_user = getattr(VNSTOCK, "register_user", None)
    if callable(register_user):
        try:
            register_user(api_key=VNSTOCK_API_KEY)
        except BaseException as exc:
            print(f"[WARN] vnstock register_user failed: {exc}", file=sys.stderr, flush=True)


def now_text() -> str:
    return time.strftime("%Y-%m-%d %H:%M:%S")


def live(payload: dict[str, Any]) -> dict[str, Any]:
    payload = dict(payload)
    if payload.get("data_mode") not in {"provider_error", "missing", "unavailable"}:
        payload["data_mode"] = "live_provider"
    payload.setdefault("provider", "vnstock_adapter")
    payload.setdefault("source", "vnstock")
    payload.setdefault("vnstock_source", VNSTOCK_SOURCE)
    payload.setdefault("simulated", False)
    payload.setdefault("checked_at", now_text())
    return payload


def provider_error(message: str) -> dict[str, Any]:
    return live({"data_mode": "provider_error", "error": message})


def unavailable(message: str, **extra: Any) -> dict[str, Any]:
    payload = {"data_mode": "unavailable", "note": message}
    payload.update(extra)
    return live(payload)


def require_vnstock() -> Any | None:
    if VNSTOCK is None:
        return None
    return VNSTOCK


def dataframe_records(df: Any) -> list[dict[str, Any]]:
    if df is None:
        return []
    if hasattr(df, "to_dict"):
        try:
            return df.to_dict(orient="records")
        except TypeError:
            return df.to_dict("records")
    if isinstance(df, list):
        return [item for item in df if isinstance(item, dict)]
    if isinstance(df, dict):
        return [df]
    return []


def pick(row: dict[str, Any], names: list[str], default: Any = None) -> Any:
    normalized = {str(key).lower().replace(" ", "_"): value for key, value in row.items()}
    for name in names:
        key = name.lower().replace(" ", "_")
        if key in normalized and normalized[key] is not None:
            return normalized[key]
    return default


def to_float(value: Any, default: float | None = None) -> float | None:
    if value is None or value == "":
        return default
    try:
        if isinstance(value, str):
            value = value.replace(",", "")
        number = float(value)
        if math.isnan(number):
            return default
        return number
    except (TypeError, ValueError):
        return default


def to_int(value: Any, default: int = 0) -> int:
    number = to_float(value)
    return int(number) if number is not None else default


def normalize_price(value: float | None, symbol: str) -> float | None:
    if value is None:
        return None
    if symbol.upper().startswith("VNINDEX"):
        return value
    return value * 1000 if abs(value) < 1000 else value


def normalized_symbols() -> list[str]:
    return [symbol.strip().upper() for symbol in DEFAULT_SYMBOLS.split(",") if symbol.strip()]


def cache_get(key: str) -> Any | None:
    cached = CACHE.get(key)
    if not cached:
        return None
    created_at, value = cached
    if time.time() - created_at > VNSTOCK_CACHE_SECONDS:
        CACHE.pop(key, None)
        return None
    return value


def cache_set(key: str, value: Any) -> Any:
    CACHE[key] = (time.time(), value)
    return value


def cached_ohlcv(symbol: str, minimum_count: int) -> list[dict[str, Any]] | None:
    prefix = f"ohlcv:{symbol}:"
    for key, (created_at, value) in list(CACHE.items()):
        if not key.startswith(prefix):
            continue
        if time.time() - created_at > VNSTOCK_CACHE_SECONDS:
            CACHE.pop(key, None)
            continue
        if isinstance(value, list) and len(value) >= minimum_count:
            return value[-minimum_count:]
    return None


def vnstock_objects() -> dict[str, Any]:
    vnstock = require_vnstock()
    if vnstock is None:
        return {}
    objects: dict[str, Any] = {}
    for name in ("Market", "Reference", "Fundamental", "Quote", "Finance", "Company"):
        value = getattr(vnstock, name, None)
        if value is not None:
            objects[name] = value
    return objects


def call_vnstock_ohlcv(symbol: str, limit: int) -> list[dict[str, Any]]:
    objects = vnstock_objects()
    if not objects:
        return []
    end = date.today()
    start = end - timedelta(days=max(limit * 3, 180))

    errors: list[str] = []
    market_cls = objects.get("Market")
    if market_cls is not None:
        try:
            market = market_cls()
            df = market.equity.ohlcv(symbol=symbol, start=start.isoformat(), end=end.isoformat())
            rows = normalize_ohlcv_rows(dataframe_records(df), symbol)
            if rows:
                return rows[-limit:]
        except BaseException as exc:
            errors.append(f"Market.equity.ohlcv: {exc}")

    quote_cls = objects.get("Quote")
    if quote_cls is not None:
        try:
            quote = quote_cls(symbol=symbol, source=VNSTOCK_SOURCE)
            df = quote.history(length=str(limit), interval="d")
            rows = normalize_ohlcv_rows(dataframe_records(df), symbol)
            if rows:
                return rows[-limit:]
        except BaseException as exc:
            errors.append(f"Quote.history(length): {exc}")
        try:
            quote = quote_cls(symbol=symbol, source=VNSTOCK_SOURCE)
            df = quote.history(start=start.isoformat(), end=end.isoformat(), interval="d")
            rows = normalize_ohlcv_rows(dataframe_records(df), symbol)
            if rows:
                return rows[-limit:]
        except BaseException as exc:
            errors.append(f"Quote.history(start/end): {exc}")

    if errors:
        raise RuntimeError("; ".join(errors))
    return []


def normalize_ohlcv_rows(records: list[dict[str, Any]], symbol: str) -> list[dict[str, Any]]:
    rows = []
    for row in records:
        trading_date = pick(row, ["date", "time", "trading_date", "datetime", "timestamp"])
        close = normalize_price(to_float(pick(row, ["close", "price", "match_price", "last_price"])), symbol)
        if trading_date is None or close is None:
            continue
        open_price = normalize_price(to_float(pick(row, ["open", "open_price"]), close), symbol) or close
        high_price = normalize_price(to_float(pick(row, ["high", "high_price"]), close), symbol) or close
        low_price = normalize_price(to_float(pick(row, ["low", "low_price"]), close), symbol) or close
        rows.append(
            {
                "date": str(trading_date)[:10],
                "open": open_price,
                "high": high_price,
                "low": low_price,
                "close": close,
                "volume": to_int(pick(row, ["volume", "total_volume", "match_volume"])),
                "symbol": symbol,
                "source": "vnstock",
            }
        )
    return sorted(rows, key=lambda item: item["date"])


def get_ohlcv(symbol: str, limit: int = 120) -> dict[str, Any]:
    if VNSTOCK is None:
        return provider_error(
            "Chưa cài vnstock. Chạy: python3 -m pip install -U vnstock"
            + (f" · import error: {VNSTOCK_IMPORT_ERROR}" if VNSTOCK_IMPORT_ERROR else "")
        )
    symbol = symbol.upper()
    cache_key = f"ohlcv:{symbol}:{limit}"
    cached = cache_get(cache_key) or cached_ohlcv(symbol, limit)
    if cached is not None:
        return live({"symbol": symbol, "count": len(cached), "ohlcv": cached, "note": "served_from_cache"})
    try:
        rows = call_vnstock_ohlcv(symbol, limit)
    except BaseException as exc:
        return provider_error(f"Lỗi lấy OHLCV từ vnstock cho {symbol}: {exc}")
    cache_set(cache_key, rows)
    return live(
        {
            "symbol": symbol,
            "count": len(rows),
            "ohlcv": rows,
            "note": None if rows else f"vnstock không trả OHLCV cho {symbol}.",
        }
    )


def get_quote(symbol: str) -> dict[str, Any]:
    symbol = symbol.upper()
    ohlcv = get_ohlcv(symbol, 5)
    rows = ohlcv.get("ohlcv", [])
    if ohlcv.get("data_mode") == "provider_error":
        return ohlcv
    if len(rows) < 1:
        return live({"symbol": symbol, "data_mode": "missing", "note": f"Không có quote cho {symbol}."})
    last = rows[-1]
    prev = rows[-2] if len(rows) >= 2 else last
    change = float(last["close"]) - float(prev["close"])
    change_pct = change / float(prev["close"]) * 100 if float(prev["close"]) else 0
    return live(
        {
            "symbol": symbol,
            "date": last["date"],
            "price": last["close"],
            "change": round(change, 2),
            "change_pct": round(change_pct, 2),
            "volume": last.get("volume", 0),
        }
    )


def get_symbols() -> dict[str, Any]:
    if VNSTOCK is None:
        return provider_error("Chưa cài vnstock. Chạy: python3 -m pip install -U vnstock")
    objects = vnstock_objects()
    ref_cls = objects.get("Reference")
    symbols = set(normalized_symbols())
    if ref_cls is not None:
        try:
            ref = ref_cls()
            df = ref.equity.list()
            for row in dataframe_records(df):
                symbol = pick(row, ["symbol", "ticker", "code"])
                if symbol:
                    symbols.add(str(symbol).upper())
        except Exception:
            pass
    return live({"symbols": sorted(symbols)})


def score_symbol(symbol: str) -> dict[str, Any] | None:
    rows = get_ohlcv(symbol, 60).get("ohlcv", [])
    if len(rows) < 2:
        return None
    first = rows[0]
    last = rows[-1]
    prev = rows[-2]
    change_pct = (float(last["close"]) - float(prev["close"])) / float(prev["close"]) * 100 if prev["close"] else 0
    trend_pct = (float(last["close"]) - float(first["close"])) / float(first["close"]) * 100 if first["close"] else 0
    avg_volume = sum(float(row.get("volume") or 0) for row in rows) / len(rows)
    volume_ratio = (float(last.get("volume") or 0) / avg_volume) if avg_volume else 0
    score = 50 + min(max(trend_pct, -12), 18) * 1.4 + min(max(change_pct, -5), 5) * 1.3
    score += min(max(volume_ratio - 1, -0.5), 2) * 8
    return {
        "symbol": symbol,
        "score": round(max(0, min(score, 100)), 1),
        "last_price": last["close"],
        "last_date": last["date"],
        "change_pct": round(change_pct, 2),
        "trend_pct_from_first_row": round(trend_pct, 2),
        "volume_ratio_vs_csv_average": round(volume_ratio, 2),
        "sentiment": "Neutral",
        "reason": "Xếp hạng từ OHLCV vnstock: xu hướng giá, biến động phiên gần nhất và xác nhận khối lượng.",
    }


def screen(limit: int) -> dict[str, Any]:
    symbols = normalized_symbols()
    candidates = [item for item in (score_symbol(symbol) for symbol in symbols) if item]
    ranked = sorted(candidates, key=lambda item: item["score"], reverse=True)[:limit]
    return live(
        {
            "recommended_symbol": ranked[0]["symbol"] if ranked else None,
            "candidates": ranked,
            "note": "Sàng lọc qua adapter vnstock. Mở rộng VNSTOCK_SYMBOLS để scan thêm mã.",
        }
    )


def get_vnindex() -> dict[str, Any]:
    for symbol in ("VNINDEX", "VNINDEX.VN"):
        quote = get_quote(symbol)
        if quote.get("data_mode") == "live_provider":
            return live(
                {
                    "symbol": "VNINDEX",
                    "close": quote.get("price"),
                    "change_pct": quote.get("change_pct"),
                    "trend": "Derived from vnstock index OHLCV",
                }
            )
    return unavailable(
        "Adapter chưa lấy được VNINDEX từ vnstock trong môi trường này.",
        symbol="VNINDEX",
        close=None,
        change_pct=None,
        trend="Unknown",
    )


def get_market_overview() -> dict[str, Any]:
    vnindex = get_vnindex()
    change_pct = to_float(vnindex.get("change_pct"), 0) or 0
    score = 62 + max(min(change_pct * 8, 12), -12)
    regime = "Bull Market" if score >= 70 else "Bear Market" if score <= 45 else "Neutral"
    return live(
        {
            "market_regime": regime,
            "market_score_hint": round(score),
            "vnindex": vnindex,
            "breadth": {"advancers": None, "decliners": None, "unchanged": None},
            "liquidity": {"value_vnd_billion": None, "assessment": "Unknown"},
            "foreign_flow": {"net_buy_vnd_billion": None, "assessment": "Unknown"},
            "note": "Market overview suy luận từ VNINDEX nếu vnstock trả được dữ liệu chỉ số.",
        }
    )


def get_company_news(symbol: str) -> dict[str, Any]:
    if VNSTOCK is None:
        return provider_error("Chưa cài vnstock. Chạy: python3 -m pip install -U vnstock")
    objects = vnstock_objects()
    rows: list[dict[str, Any]] = []
    ref_cls = objects.get("Reference")
    company_cls = objects.get("Company")
    errors: list[str] = []
    if ref_cls is not None:
        try:
            ref = ref_cls()
            rows = dataframe_records(ref.company.news(symbol=symbol))
        except BaseException as exc:
            errors.append(f"Reference.company.news: {exc}")
    if not rows and company_cls is not None:
        try:
            company = company_cls(symbol=symbol, source=VNSTOCK_SOURCE)
            rows = dataframe_records(company.news())
        except BaseException as exc:
            errors.append(f"Company.news: {exc}")
    items = []
    for row in rows[:10]:
        title = pick(row, ["title", "news_title", "name", "headline"], "")
        if not title:
            continue
        items.append(
            {
                "symbol": symbol,
                "title": str(title),
                "sentiment": "Neutral",
                "impact": "Cần đọc chi tiết tin trước khi ra quyết định.",
                "source": "vnstock",
                "published_at": str(pick(row, ["publish_date", "date", "time", "created_at"], "")),
                "url": pick(row, ["url", "link"]),
            }
        )
    return live(
        {
            "symbol": symbol,
            "items": items,
            "note": None if items else "vnstock chưa trả news cho mã này." + (f" Errors: {'; '.join(errors)}" if errors else ""),
        }
    )


def get_sentiment(symbol: str) -> dict[str, Any]:
    news = get_company_news(symbol)
    titles = " ".join(item.get("title", "") for item in news.get("items", []))
    positive = ["tăng", "lãi", "lợi nhuận", "hợp đồng", "cổ tức", "kỷ lục", "mở rộng"]
    negative = ["giảm", "lỗ", "phạt", "điều tra", "rủi ro", "suy giảm", "nợ"]
    score = 50 + sum(8 for word in positive if word.lower() in titles.lower())
    score -= sum(10 for word in negative if word.lower() in titles.lower())
    score = max(0, min(score, 100))
    label = "Positive" if score >= 65 else "Negative" if score <= 40 else "Neutral"
    return live({"symbol": symbol, "sentiment": label, "score": score})


def get_fundamentals(symbol: str) -> dict[str, Any]:
    if VNSTOCK is None:
        return provider_error("Chưa cài vnstock. Chạy: python3 -m pip install -U vnstock")
    objects = vnstock_objects()
    finance_cls = objects.get("Finance")
    fundamental_cls = objects.get("Fundamental")
    rows: list[dict[str, Any]] = []
    errors: list[str] = []
    if fundamental_cls is not None:
        try:
            fund = fundamental_cls()
            rows = dataframe_records(fund.equity.ratio(symbol=symbol, period="year", lang="vi"))
        except BaseException as exc:
            errors.append(f"Fundamental.equity.ratio: {exc}")
    if not rows and finance_cls is not None:
        try:
            finance = finance_cls(symbol=symbol, source=VNSTOCK_SOURCE)
            rows = dataframe_records(finance.ratio(period="year", lang="vi"))
        except BaseException as exc:
            errors.append(f"Finance.ratio: {exc}")
    latest = rows[-1] if rows else {}
    payload = {
        "symbol": symbol,
        "revenue_growth_pct": to_float(pick(latest, ["revenue_growth", "revenue_growth_pct", "tăng_trưởng_doanh_thu"])),
        "profit_growth_pct": to_float(pick(latest, ["profit_growth", "profit_growth_pct", "tăng_trưởng_lợi_nhuận"])),
        "roe_pct": to_float(pick(latest, ["roe", "roe_pct"])),
        "pe": to_float(pick(latest, ["pe", "p/e"])),
        "pb": to_float(pick(latest, ["pb", "p/b"])),
        "valuation_note": "Fundamental lấy từ vnstock ratio nếu có. Kiểm tra lại đơn vị/cột với nguồn dữ liệu.",
        "raw_latest": latest,
        "note": None if latest else "vnstock chưa trả được ratio/fundamental." + (f" Errors: {'; '.join(errors)}" if errors else ""),
    }
    return live(payload)


def portfolio() -> dict[str, Any]:
    cash = to_int(os.environ.get("VN_STOCK_ACCOUNT_VALUE"), 500_000_000)
    return live({"cash_balance": cash, "buying_power": cash, "positions": [], "transaction_history": []})


class Handler(BaseHTTPRequestHandler):
    def log_message(self, format: str, *args: object) -> None:
        return

    def send_json(self, payload: dict[str, Any], status: int = 200) -> None:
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
                self.send_json(
                    live(
                        {
                            "ok": VNSTOCK is not None,
                            "dependency": "vnstock",
                            "dependency_available": VNSTOCK is not None,
                            "import_error": VNSTOCK_IMPORT_ERROR,
                            "install": "python3 -m pip install -U vnstock" if VNSTOCK is None else None,
                        }
                    )
                )
                return
            if parsed.path == "/symbols":
                self.send_json(get_symbols())
                return
            if parsed.path == "/screen":
                self.send_json(screen(int(params.get("limit", [5])[0] or 5)))
                return
            if parsed.path == "/market/overview":
                self.send_json(get_market_overview())
                return
            if parsed.path == "/market/vnindex":
                self.send_json(get_vnindex())
                return
            if parsed.path == "/market/sector-flow":
                self.send_json(unavailable("vnstock adapter chưa cung cấp sector flow.", leaders=[], laggards=[], net_flow=[]))
                return
            if parsed.path == "/market/top-gainers":
                ranked = sorted(screen(20).get("candidates", []), key=lambda item: item.get("change_pct", 0), reverse=True)[:5]
                self.send_json(live({"items": ranked}))
                return
            if parsed.path == "/market/top-losers":
                ranked = sorted(screen(20).get("candidates", []), key=lambda item: item.get("change_pct", 0))[:5]
                self.send_json(live({"items": ranked}))
                return
            if parsed.path == "/news/search":
                self.send_json(unavailable("Search news toàn thị trường chưa được map trong adapter.", query=params.get("query", [""])[0], items=[]))
                return
            if parsed.path == "/news/macro":
                self.send_json(unavailable("vnstock adapter chưa cung cấp macro news.", items=[]))
                return
            if parsed.path == "/news/global":
                self.send_json(unavailable("vnstock adapter chưa cung cấp global news.", items=[]))
                return
            if parsed.path == "/portfolio":
                self.send_json(portfolio())
                return
            if len(parts) >= 3 and parts[0] == "stocks":
                symbol = parts[1].upper()
                endpoint = parts[2]
                if endpoint == "quote":
                    self.send_json(get_quote(symbol))
                    return
                if endpoint == "ohlcv":
                    self.send_json(get_ohlcv(symbol, int(params.get("limit", [120])[0] or 120)))
                    return
                if endpoint == "foreign-flow":
                    self.send_json(unavailable("vnstock adapter chưa cung cấp foreign flow.", symbol=symbol, net_buy_vnd_billion=None, assessment="Unknown"))
                    return
            if len(parts) >= 3 and parts[0] == "news":
                endpoint = parts[1]
                symbol = parts[2].upper()
                if endpoint == "company":
                    self.send_json(get_company_news(symbol))
                    return
                if endpoint == "sentiment":
                    self.send_json(get_sentiment(symbol))
                    return
            if len(parts) >= 2 and parts[0] == "fundamentals":
                symbol = parts[1].upper()
                if len(parts) == 2:
                    self.send_json(get_fundamentals(symbol))
                    return
                if parts[2] == "cashflow":
                    self.send_json(unavailable("Cashflow chi tiết chưa được map trong adapter.", symbol=symbol))
                    return
            self.send_json({"error": f"Unknown endpoint: {parsed.path}"}, 404)
        except BaseException as exc:
            self.send_json(provider_error(str(exc)), 500)


def main() -> None:
    port = int(os.environ.get("VNSTOCK_ADAPTER_PORT", "8898"))
    server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    print(f"Vnstock HTTP adapter running at http://127.0.0.1:{port}", flush=True)
    server.serve_forever()


if __name__ == "__main__":
    main()
