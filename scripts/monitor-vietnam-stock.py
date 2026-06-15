#!/usr/bin/env python3
"""Continuously monitor Vietnam stock MCP data and notify on anomalies."""

from __future__ import annotations

import argparse
from datetime import datetime, time as dt_time, timedelta
import importlib.util
import json
import os
import sys
import time
from pathlib import Path
from urllib.parse import urlencode
from urllib.request import Request, urlopen
from zoneinfo import ZoneInfo


ROOT = Path(__file__).resolve().parents[1]
MCP_SERVER = ROOT / "mcp" / "vietnam_stock_mcp" / "server.py"
DATA_DIR = ROOT / "mcp" / "vietnam_stock_mcp" / "data"
DEFAULT_CONFIG = DATA_DIR / "monitor_config.json"
DEFAULT_STATE = DATA_DIR / "monitor_state.json"
ALERT_LOG = DATA_DIR / "monitor_alerts.jsonl"


spec = importlib.util.spec_from_file_location("vietnam_stock_mcp_server", MCP_SERVER)
mcp = importlib.util.module_from_spec(spec)
assert spec.loader is not None
spec.loader.exec_module(mcp)


def load_json(path: Path, default: dict) -> dict:
    if not path.exists():
        return default
    with path.open("r", encoding="utf-8") as handle:
        return json.load(handle)


def save_json(path: Path, payload: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(f"{path.suffix}.tmp")
    with tmp.open("w", encoding="utf-8") as handle:
        json.dump(payload, handle, ensure_ascii=False, indent=2)
    tmp.replace(path)


def append_jsonl(path: Path, payload: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(payload, ensure_ascii=False) + "\n")


def now_ts() -> int:
    return int(time.time())


def fmt_pct(value: float | int | None) -> str:
    if value is None:
        return "N/A"
    return f"{float(value):.2f}%"


def default_config() -> dict:
    return {
        "symbols": ["FPT"],
        "interval_seconds": 60,
        "cooldown_minutes": 15,
        "market_hours": {
            "timezone": "Asia/Ho_Chi_Minh",
            "trading_days": [0, 1, 2, 3, 4],
            "sessions": [
                {"start": "09:00", "end": "11:30"},
                {"start": "13:00", "end": "14:45"},
            ],
        },
        "daily_digest": {
            "enabled": True,
            "time": "08:30",
            "window_minutes": 30,
            "trading_days_only": True,
            "top_n": 3,
        },
        "thresholds": {
            "price_change_pct": 2.0,
            "poll_price_change_pct": 1.0,
            "volume_ratio": 1.8,
            "min_sentiment_score": 35,
            "min_market_score": 45,
        },
        "channels": ["console", "telegram"],
    }


def monitor_timezone(config: dict) -> ZoneInfo:
    tz_name = config.get("market_hours", {}).get("timezone", "Asia/Ho_Chi_Minh")
    return ZoneInfo(tz_name)


def local_now(config: dict) -> datetime:
    return datetime.now(monitor_timezone(config))


def parse_hhmm(value: str) -> dt_time:
    hour, minute = value.split(":", 1)
    return dt_time(int(hour), int(minute))


def is_trading_day(moment: datetime, config: dict) -> bool:
    trading_days = config.get("market_hours", {}).get("trading_days", [0, 1, 2, 3, 4])
    return moment.weekday() in set(int(day) for day in trading_days)


def is_market_open(moment: datetime, config: dict) -> bool:
    if not is_trading_day(moment, config):
        return False
    sessions = config.get("market_hours", {}).get("sessions", [])
    current = moment.time()
    for session in sessions:
        start = parse_hhmm(session["start"])
        end = parse_hhmm(session["end"])
        if start <= current <= end:
            return True
    return False


def market_schedule_text(config: dict) -> str:
    sessions = config.get("market_hours", {}).get("sessions", [])
    return ", ".join(f"{item['start']}-{item['end']}" for item in sessions) or "chưa cấu hình"


def get_symbols(config: dict, args: argparse.Namespace) -> list[str]:
    if args.symbols:
        return [symbol.strip().upper() for symbol in args.symbols.split(",") if symbol.strip()]
    symbols = [str(symbol).upper() for symbol in config.get("symbols", []) if symbol]
    if symbols:
        return symbols
    screen = mcp.screen_candidate_symbols({"limit": 5})
    return [item["symbol"] for item in screen.get("candidates", [])]


def average(values: list[float]) -> float:
    return sum(values) / len(values) if values else 0.0


def volume_ratio(symbol: str) -> float | None:
    ohlcv = mcp.get_stock_ohlcv({"symbol": symbol, "limit": 30}).get("ohlcv", [])
    if len(ohlcv) < 2:
        return None
    last_volume = float(ohlcv[-1].get("volume") or 0)
    previous = [float(row.get("volume") or 0) for row in ohlcv[:-1]]
    avg_volume = average(previous)
    if avg_volume <= 0:
        return None
    return last_volume / avg_volume


def should_emit(state: dict, key: str, cooldown_seconds: int) -> bool:
    last_sent = int(state.get("alert_cooldown", {}).get(key, 0))
    return now_ts() - last_sent >= cooldown_seconds


def mark_emitted(state: dict, key: str) -> None:
    state.setdefault("alert_cooldown", {})[key] = now_ts()


def telegram_real_send(message: str) -> None:
    token = os.environ.get("TELEGRAM_BOT_TOKEN")
    chat_id = os.environ.get("TELEGRAM_CHAT_ID")
    if not token or not chat_id:
        return
    body = urlencode({"chat_id": chat_id, "text": message}).encode("utf-8")
    url = f"https://api.telegram.org/bot{token}/sendMessage"
    urlopen(Request(url, data=body, method="POST"), timeout=10).read()


def notify(alert: dict, channels: list[str]) -> None:
    message = alert["message"]
    append_jsonl(ALERT_LOG, alert)
    if "console" in channels:
        print(message, flush=True)
    if "telegram" in channels:
        mcp.send_telegram({"message": message, "recipient": os.environ.get("TELEGRAM_CHAT_ID")})
        try:
            telegram_real_send(message)
        except Exception as exc:
            print(f"[WARN] Gửi Telegram thật thất bại: {exc}", file=sys.stderr, flush=True)
    if "email" in channels:
        mcp.send_email({"message": message, "recipient": os.environ.get("ALERT_EMAIL_TO")})
    if "zalo" in channels:
        mcp.send_zalo({"message": message, "recipient": os.environ.get("ZALO_RECIPIENT")})


def build_alert(kind: str, severity: str, symbol: str, message: str, payload: dict) -> dict:
    return {
        "created_at": now_ts(),
        "kind": kind,
        "severity": severity,
        "symbol": symbol,
        "message": message,
        "payload": payload,
    }


def check_market(thresholds: dict) -> list[dict]:
    alerts = []
    market = mcp.get_market_overview({})
    score = float(market.get("market_score_hint") or 50)
    regime = market.get("market_regime", "Unknown")
    min_score = float(thresholds.get("min_market_score", 45))
    if score <= min_score or regime == "Bear Market":
        alerts.append(
            build_alert(
                "market_regime",
                "high" if regime == "Bear Market" else "medium",
                "MARKET",
                f"[CẢNH BÁO THỊ TRƯỜNG] Regime={regime}, market_score={score:.0f}. Cần giảm rủi ro và tránh FOMO.",
                market,
            )
        )
    return alerts


def check_symbol(symbol: str, thresholds: dict, state: dict) -> list[dict]:
    alerts = []
    quote = mcp.get_stock_quote({"symbol": symbol})
    price = float(quote.get("price") or 0)
    if price <= 0:
        return alerts

    abs_daily = abs(float(quote.get("change_pct") or 0))
    daily_threshold = float(thresholds.get("price_change_pct", 2.0))
    if abs_daily >= daily_threshold:
        alerts.append(
            build_alert(
                "price_change",
                "medium",
                symbol,
                f"[{symbol}] Giá biến động {fmt_pct(quote.get('change_pct'))} trong phiên, giá hiện tại {price:,.0f} VND.",
                quote,
            )
        )

    previous_price = state.setdefault("symbols", {}).get(symbol, {}).get("last_price")
    poll_threshold = float(thresholds.get("poll_price_change_pct", 1.0))
    if previous_price:
        poll_change = (price - float(previous_price)) / float(previous_price) * 100
        if abs(poll_change) >= poll_threshold:
            alerts.append(
                build_alert(
                    "poll_price_change",
                    "high",
                    symbol,
                    f"[{symbol}] Giá thay đổi {fmt_pct(poll_change)} so với lần kiểm tra trước: {previous_price:,.0f} -> {price:,.0f} VND.",
                    {"previous_price": previous_price, "current_price": price, "poll_change_pct": poll_change},
                )
            )

    ratio = volume_ratio(symbol)
    volume_threshold = float(thresholds.get("volume_ratio", 1.8))
    if ratio is not None and ratio >= volume_threshold:
        alerts.append(
            build_alert(
                "volume_spike",
                "medium",
                symbol,
                f"[{symbol}] Khối lượng tăng bất thường: {ratio:.2f}x trung bình gần đây.",
                {"volume_ratio": ratio},
            )
        )

    sentiment = mcp.get_sentiment({"symbol": symbol})
    score = float(sentiment.get("score") or 50)
    min_sentiment = float(thresholds.get("min_sentiment_score", 35))
    if score <= min_sentiment:
        alerts.append(
            build_alert(
                "negative_sentiment",
                "high",
                symbol,
                f"[{symbol}] Sentiment xấu: {sentiment.get('sentiment')} ({score:.0f}/100). Kiểm tra tin tức ngay.",
                sentiment,
            )
        )

    state.setdefault("symbols", {}).setdefault(symbol, {})["last_price"] = price
    state["symbols"][symbol]["last_checked_at"] = now_ts()
    return alerts


def check_positions(thresholds: dict) -> list[dict]:
    alerts = []
    for position in mcp.get_positions({}).get("positions", []):
        symbol = str(position.get("symbol", "")).upper()
        if not symbol:
            continue
        quote = mcp.get_stock_quote({"symbol": symbol})
        price = float(quote.get("price") or 0)
        stop_loss = position.get("stop_loss")
        take_profit = position.get("take_profit")
        if stop_loss is not None and price and price <= float(stop_loss):
            alerts.append(
                build_alert(
                    "stop_loss_hit",
                    "critical",
                    symbol,
                    f"[{symbol}] Giá {price:,.0f} đã chạm/cắt stop loss {float(stop_loss):,.0f}. Cần xử lý vị thế.",
                    {"position": position, "quote": quote},
                )
            )
        if take_profit is not None and price and price >= float(take_profit):
            alerts.append(
                build_alert(
                    "take_profit_hit",
                    "medium",
                    symbol,
                    f"[{symbol}] Giá {price:,.0f} đã chạm take profit {float(take_profit):,.0f}. Cân nhắc chốt lời theo kế hoạch.",
                    {"position": position, "quote": quote},
                )
            )
    return alerts


def digest_due(config: dict, state: dict, args: argparse.Namespace) -> bool:
    if args.force_digest:
        return True
    digest_config = config.get("daily_digest", {})
    if not digest_config.get("enabled", True):
        return False
    moment = local_now(config)
    if digest_config.get("trading_days_only", True) and not is_trading_day(moment, config):
        return False
    digest_time = parse_hhmm(digest_config.get("time", "08:30"))
    if moment.time() < digest_time:
        return False
    window_minutes = int(digest_config.get("window_minutes", 30))
    scheduled_at = datetime.combine(moment.date(), digest_time, tzinfo=moment.tzinfo)
    if window_minutes > 0 and moment > scheduled_at + timedelta(minutes=window_minutes):
        return False
    today_key = moment.date().isoformat()
    return state.get("daily_digest", {}).get("last_sent_date") != today_key


def mark_digest_sent(config: dict, state: dict) -> None:
    today_key = local_now(config).date().isoformat()
    state.setdefault("daily_digest", {})["last_sent_date"] = today_key
    state["daily_digest"]["last_sent_at"] = now_ts()


def build_daily_digest(config: dict, args: argparse.Namespace) -> dict:
    digest_config = config.get("daily_digest", {})
    top_n = int(digest_config.get("top_n", 3))
    market = mcp.get_market_overview({})
    provider = mcp.provider_status({})
    screen = mcp.screen_candidate_symbols({"limit": top_n})
    candidates = screen.get("candidates", [])[:top_n]
    lines = [
        "[ĐỀ XUẤT ĐẦU NGÀY]",
        f"Provider: {provider.get('provider')} · {provider.get('data_mode')}",
        f"Market: {market.get('market_regime', 'Unknown')} · score={market.get('market_score_hint', 'N/A')}",
    ]
    if candidates:
        lines.append("Ứng viên theo dõi:")
        for item in candidates:
            lines.append(
                f"- {item.get('symbol')}: score={item.get('score')}, giá={item.get('last_price'):,.0f}, "
                f"biến động={fmt_pct(item.get('change_pct'))}, volume={item.get('volume_ratio_vs_csv_average')}x"
            )
    else:
        lines.append("Chưa có ứng viên đủ dữ liệu để đề xuất.")
    lines.extend(
        [
            "Kỷ luật: chỉ giải ngân khi Market Positive, News Neutral+, RR >= 2 và có volume confirmation.",
            "Không đặt lệnh tự động; cần xác nhận riêng trước mọi giao dịch.",
        ]
    )
    return build_alert(
        "daily_digest",
        "info",
        "MARKET",
        "\n".join(lines),
        {"provider": provider, "market": market, "screen": screen},
    )


def run_once(config: dict, state: dict, args: argparse.Namespace) -> int:
    thresholds = config.get("thresholds", {})
    channels = args.channels.split(",") if args.channels else config.get("channels", ["console", "telegram"])
    cooldown_seconds = int(float(config.get("cooldown_minutes", 15)) * 60)
    symbols = get_symbols(config, args)
    alerts = []
    moment = local_now(config)
    market_open = is_market_open(moment, config)

    if args.force_digest:
        alerts.append(build_daily_digest(config, args))
    elif market_open or args.ignore_market_hours:
        alerts.extend(check_market(thresholds))
        for symbol in symbols:
            alerts.extend(check_symbol(symbol, thresholds, state))
        alerts.extend(check_positions(thresholds))
    elif digest_due(config, state, args):
        alerts.append(build_daily_digest(config, args))
    else:
        state["market_status"] = {
            "is_open": False,
            "checked_at": moment.isoformat(),
            "schedule": market_schedule_text(config),
        }

    emitted = 0
    for alert in alerts:
        key = f"{alert['kind']}:{alert['symbol']}"
        if alert["kind"] == "daily_digest":
            notify(alert, channels)
            mark_digest_sent(config, state)
            emitted += 1
            continue
        if not should_emit(state, key, cooldown_seconds):
            continue
        notify(alert, channels)
        mark_emitted(state, key)
        emitted += 1

    state["last_run_at"] = now_ts()
    state["last_symbols"] = symbols
    state["last_market_open"] = market_open
    return emitted


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Monitor Vietnam stock MCP data and send alerts.")
    parser.add_argument("--config", default=str(DEFAULT_CONFIG), help="Path to monitor config JSON.")
    parser.add_argument("--state", default=str(DEFAULT_STATE), help="Path to monitor state JSON.")
    parser.add_argument("--symbols", help="Comma-separated symbols. Defaults to config symbols.")
    parser.add_argument("--interval", type=float, help="Polling interval in seconds. Defaults to config.")
    parser.add_argument("--channels", help="Comma-separated channels: console,telegram,email,zalo.")
    parser.add_argument("--once", action="store_true", help="Run one monitoring cycle then exit.")
    parser.add_argument("--dry-run", action="store_true", help="Run checks without writing state.")
    parser.add_argument("--ignore-market-hours", action="store_true", help="Poll anomalies even outside configured market hours.")
    parser.add_argument("--force-digest", action="store_true", help="Send daily investment digest even if it was already sent today.")
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    config_path = Path(args.config)
    state_path = Path(args.state)
    config = load_json(config_path, default_config())
    state = load_json(state_path, {})
    interval = args.interval if args.interval is not None else float(config.get("interval_seconds", 60))

    print("Vietnam stock monitor started.", flush=True)
    print(f"Provider: {mcp.provider_status({}).get('provider')} · {mcp.provider_status({}).get('data_mode')}", flush=True)
    print(f"Config: {config_path}", flush=True)
    print(f"Symbols: {', '.join(get_symbols(config, args))}", flush=True)
    print(f"Market hours: {market_schedule_text(config)} · timezone={config.get('market_hours', {}).get('timezone', 'Asia/Ho_Chi_Minh')}", flush=True)

    while True:
        market_open = is_market_open(local_now(config), config) or args.ignore_market_hours
        emitted = run_once(config, state, args)
        if emitted == 0:
            if market_open:
                print(f"[{time.strftime('%Y-%m-%d %H:%M:%S')}] Không có bất thường mới.", flush=True)
            else:
                print(
                    f"[{time.strftime('%Y-%m-%d %H:%M:%S')}] Ngoài giờ giao dịch; không poll bất thường.",
                    flush=True,
                )
        if not args.dry_run:
            save_json(state_path, state)
        if args.once:
            break
        time.sleep(interval)


if __name__ == "__main__":
    main()
