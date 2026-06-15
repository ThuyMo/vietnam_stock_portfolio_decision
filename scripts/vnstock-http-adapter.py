#!/usr/bin/env python3
"""HTTP adapter that exposes vnstock data in the MCP live-provider schema."""

from __future__ import annotations

import json
import math
import os
import re
import sys
import time
from html import unescape
from datetime import date, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlparse
from urllib.request import Request, urlopen


ROOT = Path(__file__).resolve().parents[1]
DATA_DIR = Path(os.environ.get("VN_STOCK_DATA_DIR", ROOT / "mcp" / "vietnam_stock_mcp" / "data")).resolve()
DEFAULT_SYMBOLS = os.environ.get(
    "VNSTOCK_SYMBOLS",
    "FPT,VCB,ACB,TCB,MWG,HPG,VNM,VIC,VHM,SSI",
)
DEFAULT_PUBLIC_FOREIGN_URLS = (
    "https://finance.vietstock.vn/ket-qua-giao-dich?tab=gd-khop-lenh-nn,"
    "https://finance.vietstock.vn/{symbol}/thong-ke-giao-dich.htm,"
    "https://s.cafef.vn/hose/{symbol}.chn"
)
VNSTOCK_SOURCE = os.environ.get("VNSTOCK_SOURCE", "KBS")
VNSTOCK_API_KEY = os.environ.get("VNSTOCK_API_KEY") or os.environ.get("VN_STOCK_API_TOKEN")
VNSTOCK_CACHE_SECONDS = int(os.environ.get("VNSTOCK_CACHE_SECONDS", "60"))
EXTERNAL_TIMEOUT = float(os.environ.get("VN_STOCK_EXTERNAL_TIMEOUT", "8"))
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
    if payload.get("data_mode") not in {
        "provider_error",
        "missing",
        "unavailable",
        "derived_live",
        "public_snapshot",
        "reference_snapshot",
    }:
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


def load_json(name: str, default: Any) -> Any:
    path = DATA_DIR / name
    if not path.exists():
        return default
    try:
        with path.open("r", encoding="utf-8") as handle:
            return json.load(handle)
    except (OSError, json.JSONDecodeError):
        return default


def external_json(url: str) -> dict[str, Any] | None:
    if not url:
        return None
    try:
        with urlopen(Request(url, headers={"Accept": "application/json"}), timeout=EXTERNAL_TIMEOUT) as response:
            payload = json.loads(response.read().decode("utf-8"))
    except Exception:
        return None
    return payload if isinstance(payload, dict) else {"items": payload}


def external_text(url: str) -> str | None:
    if not url:
        return None
    try:
        with urlopen(
            Request(
                url,
                headers={
                    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
                    "User-Agent": "Mozilla/5.0 vn-stock-portfolio-decision/1.0",
                },
            ),
            timeout=EXTERNAL_TIMEOUT,
        ) as response:
            raw = response.read()
    except Exception:
        return None
    for encoding in ("utf-8", "utf-8-sig", "cp1258"):
        try:
            return raw.decode(encoding)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", errors="ignore")


def html_text(html: str) -> str:
    text = re.sub(r"(?is)<script.*?</script>|<style.*?</style>", " ", html)
    text = re.sub(r"(?s)<[^>]+>", " ", text)
    return re.sub(r"\s+", " ", unescape(text)).strip()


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


def parse_vn_number(value: str) -> float | None:
    cleaned = re.sub(r"[^\d,.\-]", "", value or "")
    if not cleaned or cleaned in {"-", ".", ","}:
        return None
    if "," in cleaned and "." in cleaned:
        cleaned = cleaned.replace(".", "").replace(",", ".")
    elif "," in cleaned:
        cleaned = cleaned.replace(",", ".")
    try:
        return float(cleaned)
    except ValueError:
        return None


def normalize_price(value: float | None, symbol: str) -> float | None:
    if value is None:
        return None
    if symbol.upper().startswith("VNINDEX"):
        return value
    return value * 1000 if abs(value) < 1000 else value


def normalized_symbols() -> list[str]:
    return [symbol.strip().upper() for symbol in DEFAULT_SYMBOLS.split(",") if symbol.strip()]


def assessment_from_ratio(ratio: float | None) -> str:
    if ratio is None:
        return "Unknown"
    if ratio >= 1.25:
        return "High"
    if ratio <= 0.75:
        return "Low"
    return "Average"


def sentiment_score(sentiment: str | None) -> int:
    return {
        "Very Positive": 90,
        "Positive": 72,
        "Neutral": 50,
        "Negative": 30,
        "Very Negative": 10,
    }.get(sentiment or "Neutral", 50)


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
    for name in ("Market", "Reference", "Fundamental", "Quote", "Finance", "Company", "Trading"):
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


def get_market_liquidity() -> dict[str, Any]:
    symbols = normalized_symbols()
    latest_value = 0.0
    avg_value = 0.0
    advancers = 0
    decliners = 0
    unchanged = 0
    covered = []
    dates = []

    for symbol in symbols:
        rows = get_ohlcv(symbol, 25).get("ohlcv", [])
        if len(rows) < 2:
            continue
        last = rows[-1]
        prev = rows[-2]
        close = to_float(last.get("close"), 0) or 0
        prev_close = to_float(prev.get("close"), close) or close
        volume = to_float(last.get("volume"), 0) or 0
        latest_value += close * volume
        values = [
            (to_float(row.get("close"), 0) or 0) * (to_float(row.get("volume"), 0) or 0)
            for row in rows[-20:]
        ]
        avg_value += sum(values) / len(values) if values else 0
        if close > prev_close:
            advancers += 1
        elif close < prev_close:
            decliners += 1
        else:
            unchanged += 1
        covered.append(symbol)
        if last.get("date"):
            dates.append(str(last.get("date")))

    ratio = (latest_value / avg_value) if avg_value else None
    return {
        "value_vnd_billion": round(latest_value / 1_000_000_000, 1) if latest_value else None,
        "avg_20d_value_vnd_billion": round(avg_value / 1_000_000_000, 1) if avg_value else None,
        "ratio_vs_20d": round(ratio, 2) if ratio is not None else None,
        "assessment": assessment_from_ratio(ratio),
        "coverage_symbols": covered,
        "coverage_count": len(covered),
        "universe_count": len(symbols),
        "latest_date": max(dates) if dates else None,
        "source": "derived_from_vnstock_ohlcv",
        "note": "Thanh khoản được tính từ tổng close*volume của rổ VNSTOCK_SYMBOLS, không phải toàn thị trường nếu rổ chưa đủ rộng.",
        "breadth": {"advancers": advancers, "decliners": decliners, "unchanged": unchanged},
    }


def get_market_overview() -> dict[str, Any]:
    vnindex = get_vnindex()
    change_pct = to_float(vnindex.get("change_pct"), 0) or 0
    liquidity = get_market_liquidity()
    liquidity_ratio = to_float(liquidity.get("ratio_vs_20d"), 1) or 1
    liquidity_adjustment = 3 if liquidity_ratio >= 1.25 else -3 if liquidity_ratio <= 0.75 else 0
    score = 62 + max(min(change_pct * 8, 12), -12)
    score += liquidity_adjustment
    regime = "Bull Market" if score >= 70 else "Bear Market" if score <= 45 else "Neutral"
    return live(
        {
            "market_regime": regime,
            "market_score_hint": round(score),
            "vnindex": vnindex,
            "breadth": liquidity.get("breadth", {"advancers": None, "decliners": None, "unchanged": None}),
            "liquidity": liquidity,
            "foreign_flow": {"net_buy_vnd_billion": None, "assessment": "Unknown"},
            "note": "Market overview suy luận từ VNINDEX và thanh khoản tính từ OHLCV rổ theo dõi.",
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


def normalize_foreign_flow(symbol: str, payload: dict[str, Any], source: str, mode: str = "reference_snapshot") -> dict[str, Any]:
    net = to_float(
        pick(payload, ["net_buy_vnd_billion", "net_foreign_buy_value", "foreign_net_value", "net_buy_value"]),
    )
    if net is not None and abs(net) > 1_000_000:
        net = net / 1_000_000_000
    buy = to_float(pick(payload, ["buy_vnd_billion", "foreign_buy_value", "buy_value"]))
    sell = to_float(pick(payload, ["sell_vnd_billion", "foreign_sell_value", "sell_value"]))
    if net is None and buy is not None and sell is not None:
        divisor = 1_000_000_000 if max(abs(buy), abs(sell)) > 1_000_000 else 1
        net = (buy - sell) / divisor
    assessment = pick(payload, ["assessment"], None)
    if assessment is None:
        assessment = "Net buy" if (net or 0) > 0 else "Net sell" if (net or 0) < 0 else "Neutral"
    return live(
        {
            "symbol": symbol,
            "data_mode": mode,
            "net_buy_vnd_billion": round(net, 2) if net is not None else None,
            "buy_vnd_billion": round(buy, 2) if buy is not None and abs(buy) < 1_000_000 else buy,
            "sell_vnd_billion": round(sell, 2) if sell is not None and abs(sell) < 1_000_000 else sell,
            "net_buy_volume": to_int(pick(payload, ["net_buy_volume", "foreign_net_volume"]), 0)
            if pick(payload, ["net_buy_volume", "foreign_net_volume"]) is not None
            else None,
            "buy_volume": to_int(pick(payload, ["buy_volume", "foreign_buy_volume"]), 0)
            if pick(payload, ["buy_volume", "foreign_buy_volume"]) is not None
            else None,
            "sell_volume": to_int(pick(payload, ["sell_volume", "foreign_sell_volume"]), 0)
            if pick(payload, ["sell_volume", "foreign_sell_volume"]) is not None
            else None,
            "foreign_room": to_int(pick(payload, ["foreign_room"]), 0)
            if pick(payload, ["foreign_room"]) is not None
            else None,
            "signal_type": payload.get("signal_type") or "foreign_flow",
            "total_value_vnd_billion": round(to_float(pick(payload, ["total_value_vnd_billion"]), 0) or 0, 2)
            if pick(payload, ["total_value_vnd_billion"]) is not None
            else None,
            "volume": to_int(pick(payload, ["volume", "volume_accumulated"]), 0)
            if pick(payload, ["volume", "volume_accumulated"]) is not None
            else None,
            "price_change_pct": round(to_float(pick(payload, ["price_change_pct", "percent_change"]), 0) or 0, 2)
            if pick(payload, ["price_change_pct", "percent_change"]) is not None
            else None,
            "estimated_value": bool(payload.get("estimated_value")),
            "assessment": assessment,
            "source": source,
            "as_of": payload.get("as_of") or payload.get("date") or payload.get("trading_date"),
            "note": payload.get("note") or "Dữ liệu khối ngoại lấy từ nguồn bổ sung; kiểm tra timestamp trước khi dùng cho giao dịch.",
        }
    )


def price_board_rows(symbol: str) -> list[tuple[str, dict[str, Any]]]:
    objects = vnstock_objects()
    trading_cls = objects.get("Trading")
    if trading_cls is None:
        return []

    sources = []
    for source in (VNSTOCK_SOURCE, "KBS"):
        normalized = str(source or "").upper()
        if normalized and normalized not in sources:
            sources.append(normalized)

    results = []
    for source in sources:
        try:
            trading = trading_cls(source=source.lower(), symbol=symbol)
            try:
                df = trading.price_board(symbols_list=[symbol], get_all=True)
            except TypeError:
                df = trading.price_board([symbol], get_all=True)
            rows = dataframe_records(df)
        except BaseException:
            continue
        for row in rows:
            results.append((source, row))
    return results


def foreign_flow_from_price_board(symbol: str) -> dict[str, Any] | None:
    for source, row in price_board_rows(symbol):
        buy_volume = to_float(pick(row, ["foreign_buy_volume"]))
        sell_volume = to_float(pick(row, ["foreign_sell_volume"]))
        if buy_volume is None and sell_volume is None:
            continue
        buy_volume = buy_volume or 0
        sell_volume = sell_volume or 0
        net_volume = buy_volume - sell_volume
        price = normalize_price(
            to_float(pick(row, ["close_price", "match_price", "last_price", "average_price", "reference_price"])),
            symbol,
        )
        net_value = (net_volume * price / 1_000_000_000) if price is not None else None
        assessment = "Net buy" if net_volume > 0 else "Net sell" if net_volume < 0 else "Neutral"
        return normalize_foreign_flow(
            symbol,
            {
                "net_buy_vnd_billion": net_value,
                "net_buy_volume": net_volume,
                "buy_volume": buy_volume,
                "sell_volume": sell_volume,
                "foreign_room": pick(row, ["foreign_room"]),
                "assessment": assessment,
                "trading_date": pick(row, ["TD", "trading_date"]),
                "estimated_value": net_value is not None,
                "note": (
                    "Khối ngoại lấy từ vnstock price_board: volume mua/bán là dữ liệu live; "
                    "giá trị ròng VND được ước tính bằng net volume * giá hiện tại."
                ),
            },
            f"vnstock_price_board:{source}",
            "live_provider",
        )
    return None


def market_proxy_from_price_board(symbol: str) -> dict[str, Any] | None:
    for source, row in price_board_rows(symbol):
        total_value = to_float(pick(row, ["total_value"]))
        volume = to_float(pick(row, ["volume_accumulated", "volume"]))
        change_pct = to_float(pick(row, ["percent_change", "change_pct"]))
        foreign_room = pick(row, ["foreign_room"])
        if total_value is None and volume is None and change_pct is None and foreign_room is None:
            continue
        value_billion = total_value / 1_000_000_000 if total_value is not None else None
        if change_pct is not None and change_pct > 100:
            change_pct = change_pct / 100
        assessment = (
            "Positive"
            if (change_pct or 0) > 0.5
            else "Negative"
            if (change_pct or 0) < -0.5
            else "Neutral"
        )
        return normalize_foreign_flow(
            symbol,
            {
                "signal_type": "market_microstructure_proxy",
                "total_value_vnd_billion": value_billion,
                "volume": volume,
                "price_change_pct": change_pct,
                "foreign_room": foreign_room,
                "assessment": assessment,
                "trading_date": pick(row, ["TD", "trading_date"]),
                "note": (
                    "Chưa có khối ngoại mua/bán cho mã này; dùng tín hiệu thay thế từ price board "
                    "gồm giá trị giao dịch, khối lượng, biến động giá và room ngoại nếu có."
                ),
            },
            f"vnstock_price_board_proxy:{source}",
            "live_provider",
        )
    return None


def foreign_flow_from_vnstock_trades(symbol: str) -> dict[str, Any] | None:
    objects = vnstock_objects()
    market_cls = objects.get("Market")
    if market_cls is None:
        return None
    try:
        market = market_cls()
        equity = market.equity()
        df = equity.trades(symbol=symbol, source=VNSTOCK_SOURCE)
        rows = dataframe_records(df)
    except BaseException:
        return None
    if not rows:
        return None
    latest = rows[-1]
    keys = {str(key).lower().replace(" ", "_") for key in latest.keys()}
    if not any("foreign" in key or key.startswith("nn_") or "nuoc_ngoai" in key for key in keys):
        return None
    return normalize_foreign_flow(symbol, latest, "vnstock_trades", "live_provider")


def foreign_flow_text_window(symbol: str, text: str) -> str:
    lower = text.lower()
    anchors = [
        lower.find(symbol.lower()),
        lower.find("nđtnn"),
        lower.find("ndtnn"),
        lower.find("nhà đầu tư nước ngoài"),
        lower.find("nha dau tu nuoc ngoai"),
        lower.find("nước ngoài"),
        lower.find("nuoc ngoai"),
        lower.find("foreign"),
    ]
    anchors = [anchor for anchor in anchors if anchor >= 0]
    if not anchors:
        return text[:5000]
    anchor = min(anchors)
    return text[max(0, anchor - 1200) : anchor + 2400]


def parse_public_foreign_text(symbol: str, text: str, source: str) -> dict[str, Any] | None:
    window = foreign_flow_text_window(symbol, text)
    normalized = window.lower()
    if not any(
        marker in normalized
        for marker in (
            "nđtnn",
            "ndtnn",
            "nước ngoài",
            "nuoc ngoai",
            "foreign",
            "mua ròng",
            "ban rong",
            "bán ròng",
        )
    ):
        return None

    date_match = re.search(r"\b(\d{1,2}[/-]\d{1,2}[/-]\d{4})\b", window)
    as_of = date_match.group(1) if date_match else None

    for pattern, sign in (
        (r"(?:mua\s+ròng|mua\s+rong|net\s+buy)[^\d\-]{0,60}(-?[\d.,]+)\s*(?:tỷ|ty|billion)", 1),
        (r"(?:bán\s+ròng|ban\s+rong|net\s+sell)[^\d\-]{0,60}(-?[\d.,]+)\s*(?:tỷ|ty|billion)", -1),
    ):
        match = re.search(pattern, normalized, flags=re.IGNORECASE)
        if match:
            value = parse_vn_number(match.group(1))
            if value is not None:
                return {
                    "net_buy_vnd_billion": sign * abs(value),
                    "assessment": "Net buy" if sign > 0 else "Net sell",
                    "as_of": as_of,
                    "note": "Best-effort public scrape; đối chiếu lại với nguồn gốc trước khi giao dịch.",
                }

    buy_match = re.search(
        r"(?:nđtnn|ndtnn|nước ngoài|nuoc ngoai|foreign).{0,120}?(?:mua|buy)[^\d]{0,30}([\d.,]+)\s*(?:tỷ|ty|billion)",
        normalized,
        flags=re.IGNORECASE,
    )
    sell_match = re.search(
        r"(?:nđtnn|ndtnn|nước ngoài|nuoc ngoai|foreign).{0,180}?(?:bán|ban|sell)[^\d]{0,30}([\d.,]+)\s*(?:tỷ|ty|billion)",
        normalized,
        flags=re.IGNORECASE,
    )
    if buy_match and sell_match:
        buy = parse_vn_number(buy_match.group(1))
        sell = parse_vn_number(sell_match.group(1))
        if buy is not None and sell is not None:
            net = buy - sell
            return {
                "buy_vnd_billion": buy,
                "sell_vnd_billion": sell,
                "net_buy_vnd_billion": net,
                "assessment": "Net buy" if net > 0 else "Net sell" if net < 0 else "Neutral",
                "as_of": as_of,
                "note": "Best-effort public scrape; đối chiếu lại với nguồn gốc trước khi giao dịch.",
            }
    return None


def public_foreign_urls() -> list[str]:
    raw = os.environ.get("VN_STOCK_PUBLIC_FOREIGN_URLS", DEFAULT_PUBLIC_FOREIGN_URLS)
    return [item.strip() for item in raw.split(",") if item.strip()]


def foreign_flow_from_public_pages(symbol: str) -> dict[str, Any] | None:
    for template in public_foreign_urls():
        url = template.format(symbol=symbol.upper(), symbol_lower=symbol.lower())
        html = external_text(url)
        if not html:
            continue
        parsed = parse_public_foreign_text(symbol, html_text(html), url)
        if parsed:
            return normalize_foreign_flow(symbol, parsed, f"public_page:{url}", "public_snapshot")
    return None


def get_foreign_flow(symbol: str) -> dict[str, Any]:
    symbol = symbol.upper()
    url_template = os.environ.get("VN_STOCK_FOREIGN_FLOW_URL", "").strip()
    if url_template:
        payload = external_json(url_template.format(symbol=symbol))
        if payload:
            return normalize_foreign_flow(symbol, payload, "external_foreign_flow_api", "live_provider")

    price_board_payload = foreign_flow_from_price_board(symbol)
    if price_board_payload:
        return price_board_payload

    vnstock_payload = foreign_flow_from_vnstock_trades(symbol)
    if vnstock_payload:
        return vnstock_payload

    public_payload = foreign_flow_from_public_pages(symbol)
    if public_payload:
        return public_payload

    proxy_payload = market_proxy_from_price_board(symbol)
    if proxy_payload:
        return proxy_payload

    local = load_json("foreign_flow.json", {})
    if isinstance(local, dict):
        payload = local.get(symbol) or local.get(symbol.lower())
        if isinstance(payload, dict):
            return normalize_foreign_flow(symbol, payload, payload.get("source", "local_foreign_flow_file"))

    return unavailable(
        "Chưa có dữ liệu khối ngoại live cho mã này.",
        symbol=symbol,
        net_buy_vnd_billion=None,
        assessment="Unknown",
    )


def latest_worldbank_indicator(code: str) -> dict[str, Any] | None:
    url = f"https://api.worldbank.org/v2/country/VNM/indicator/{code}?format=json&per_page=8"
    try:
        with urlopen(Request(url, headers={"Accept": "application/json"}), timeout=EXTERNAL_TIMEOUT) as response:
            payload = json.loads(response.read().decode("utf-8"))
    except Exception:
        return None
    if not isinstance(payload, list) or len(payload) < 2 or not isinstance(payload[1], list):
        return None
    for row in payload[1]:
        if isinstance(row, dict) and row.get("value") is not None:
            return row
    return None


def get_macro_news() -> dict[str, Any]:
    macro_url = os.environ.get("VN_STOCK_MACRO_URL", "").strip()
    if macro_url:
        payload = external_json(macro_url)
        if payload:
            payload.setdefault("data_mode", "live_provider")
            payload.setdefault("source", "external_macro_api")
            return live(payload)

    indicator_specs = [
        ("NY.GDP.MKTP.KD.ZG", "Tăng trưởng GDP", "% YoY"),
        ("FP.CPI.TOTL.ZG", "Lạm phát CPI", "% YoY"),
        ("FR.INR.RINR", "Lãi suất thực", "%"),
        ("PA.NUS.FCRF", "Tỷ giá USD/VND bình quân", "VND/USD"),
    ]
    indicators = []
    for code, label, unit in indicator_specs:
        row = latest_worldbank_indicator(code)
        if row:
            value = to_float(row.get("value"))
            indicators.append(
                {
                    "code": code,
                    "label": label,
                    "value": round(value, 2) if value is not None else None,
                    "unit": unit,
                    "period": row.get("date"),
                    "source": "World Bank",
                }
            )

    if indicators:
        inflation = next((item for item in indicators if item["code"] == "FP.CPI.TOTL.ZG"), {})
        gdp = next((item for item in indicators if item["code"] == "NY.GDP.MKTP.KD.ZG"), {})
        inflation_value = to_float(inflation.get("value"), 0) or 0
        gdp_value = to_float(gdp.get("value"), 0) or 0
        sentiment = "Positive" if gdp_value >= 6 and inflation_value <= 4.5 else "Negative" if inflation_value >= 6 else "Neutral"
        items = [
            {
                "title": "Bối cảnh vĩ mô Việt Nam từ World Bank",
                "sentiment": sentiment,
                "impact": (
                    "Tăng trưởng và lạm phát đang ủng hộ khẩu vị rủi ro."
                    if sentiment == "Positive"
                    else "Lạm phát/tăng trưởng chưa đủ thuận lợi, nên giảm mức tự tin khi giải ngân."
                    if sentiment == "Negative"
                    else "Bối cảnh vĩ mô trung tính; cần kết hợp thêm lãi suất, tỷ giá và dòng tiền thị trường."
                ),
                "source": "World Bank API",
            }
        ]
        return live(
            {
                "data_mode": "live_provider",
                "items": items,
                "indicators": indicators,
                "source": "worldbank_api",
                "note": "World Bank là dữ liệu vĩ mô chính thức nhưng thường có độ trễ theo năm; dùng để đặt bối cảnh, không thay thế tin vĩ mô realtime.",
            }
        )

    local = load_json("macro_news.json", {})
    if isinstance(local, dict) and local:
        local.setdefault("data_mode", "reference_snapshot")
        local.setdefault("source", "local_macro_file")
        return live(local)

    return unavailable(
        "Chưa lấy được dữ liệu vĩ mô. Cấu hình VN_STOCK_MACRO_URL hoặc cập nhật mcp/vietnam_stock_mcp/data/macro_news.json.",
        items=[],
        indicators=[],
    )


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
                self.send_json(get_macro_news())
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
                    self.send_json(get_foreign_flow(symbol))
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
