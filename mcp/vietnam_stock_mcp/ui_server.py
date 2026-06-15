#!/usr/bin/env python3
"""Local web UI server for the Vietnam stock portfolio decision demo."""

from __future__ import annotations

import importlib.util
import json
import math
import os
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import parse_qs, urlparse
from urllib.request import Request, urlopen


ROOT = Path(__file__).resolve().parents[2]
WEB_DIR = ROOT / "web"
MCP_SERVER = ROOT / "mcp" / "vietnam_stock_mcp" / "server.py"

spec = importlib.util.spec_from_file_location("vietnam_stock_mcp_server", MCP_SERVER)
mcp = importlib.util.module_from_spec(spec)
assert spec.loader is not None
spec.loader.exec_module(mcp)


def money(value: float | int | None) -> str:
    if value is None:
        return "N/A"
    return f"{round(float(value)):,.0f} VND"


def to_float(value: object, default: float) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def classify_news(score: int) -> str:
    if score >= 80:
        return "Very Positive"
    if score >= 65:
        return "Positive"
    if score >= 45:
        return "Neutral"
    if score >= 25:
        return "Negative"
    return "Very Negative"


def action_label(action: str) -> str:
    return {
        "BUY": "MUA",
        "WATCHLIST": "THEO DÕI",
        "HOLD": "NẮM GIỮ",
        "SELL": "BÁN",
        "NO TRADE": "KHÔNG GIAO DỊCH",
    }.get(action, action)


def confidence_label(confidence: str) -> str:
    return {"High": "Cao", "Medium": "Trung bình", "Low": "Thấp"}.get(confidence, confidence)


def sentiment_label(sentiment: str) -> str:
    return {
        "Very Positive": "Rất tích cực",
        "Positive": "Tích cực",
        "Neutral": "Trung tính",
        "Negative": "Tiêu cực",
        "Very Negative": "Rất tiêu cực",
    }.get(sentiment, sentiment)


def score_from_sentiment(sentiment: str | None) -> int:
    return {
        "Very Positive": 90,
        "Positive": 72,
        "Neutral": 50,
        "Negative": 30,
        "Very Negative": 10,
    }.get(sentiment or "Neutral", 50)


def action_from_score(total_score: float) -> str:
    if total_score >= 80:
        return "BUY"
    if total_score >= 65:
        return "WATCHLIST"
    if total_score >= 50:
        return "HOLD"
    return "NO TRADE"


def collect_external_calls(payload: object) -> list[str]:
    calls: list[str] = []
    if isinstance(payload, dict):
        url = payload.get("external_api_url")
        if isinstance(url, str):
            calls.append(url)
        for value in payload.values():
            calls.extend(collect_external_calls(value))
    elif isinstance(payload, list):
        for item in payload:
            calls.extend(collect_external_calls(item))
    return sorted(set(calls))


def is_missing_value(value: object) -> bool:
    if value is None:
        return True
    if isinstance(value, str):
        return value.strip().lower() in {"", "n/a", "na", "none", "null", "unknown"}
    return False


def data_gap(label: str, payload: object, default_note: str) -> str | None:
    if isinstance(payload, dict) and payload.get("data_mode") == "unavailable":
        return f"{label}: {payload.get('note') or default_note}"
    return None


def prune_for_llm(value: object) -> object | None:
    """Remove missing/unavailable payloads before sending data to the LLM."""
    if isinstance(value, dict):
        if value.get("data_mode") in {"unavailable", "missing", "provider_error"}:
            return None
        cleaned = {}
        for key, item in value.items():
            if key in {
                "note",
                "error",
                "external_api_url",
                "provider",
                "checked_at",
                "simulated",
                "vnstock_source",
            }:
                continue
            pruned = prune_for_llm(item)
            if pruned is not None:
                cleaned[key] = pruned
        return cleaned or None
    if isinstance(value, list):
        cleaned_items = [item for item in (prune_for_llm(item) for item in value) if item is not None]
        return cleaned_items or None
    if is_missing_value(value):
        return None
    return value


def collect_data_quality(result: dict) -> dict:
    gaps = []
    market = result.get("market", {})
    overview = market.get("overview", {}) if isinstance(market, dict) else {}
    liquidity = overview.get("liquidity", {}) if isinstance(overview, dict) else {}
    if is_missing_value(liquidity.get("value_vnd_billion")) and is_missing_value(liquidity.get("assessment")):
        gaps.append("Thanh khoản: provider chưa trả giá trị thanh khoản toàn thị trường.")
    elif is_missing_value(liquidity.get("value_vnd_billion")):
        gaps.append("Thanh khoản: provider chưa trả giá trị giao dịch, chỉ có đánh giá tổng quát nếu có.")
    for gap in (
        data_gap("Dòng tiền ngành", market.get("sector"), "provider chưa hỗ trợ sector flow."),
        data_gap("Khối ngoại", market.get("foreign"), "provider chưa hỗ trợ foreign flow."),
        data_gap("Tin vĩ mô", result.get("news", {}).get("macro"), "provider chưa hỗ trợ macro news."),
        data_gap("Tin quốc tế", result.get("news", {}).get("global"), "provider chưa hỗ trợ global news."),
    ):
        if gap:
            gaps.append(gap)
    return {
        "missing_or_unavailable": gaps,
        "note": (
            "Các mục thiếu dữ liệu sẽ không được dùng làm tín hiệu định lượng; AI chỉ được phép nêu là dữ liệu chưa sẵn có."
            if gaps
            else "Các nhóm dữ liệu chính đều có payload từ provider."
        ),
    }


def compact_for_llm(result: dict) -> dict:
    """Build a minimal payload for the LLM reasoning call.

    Some thinking models use tokens for internal reasoning before generating
    output. Sending a large JSON can exhaust the token budget before 'content'
    is populated. Keep only the fields that directly drive causal signals.
    """
    stock = result.get("stock", {})
    news = result.get("news", {})
    market = result.get("market", {})
    overview = market.get("overview", {}) if isinstance(market.get("overview"), dict) else {}
    vnindex = market.get("vnindex", {}) if isinstance(market.get("vnindex"), dict) else {}
    company_items = news.get("company", {}).get("items", []) if isinstance(news.get("company"), dict) else []
    scores = result.get("scores", {})
    trade_plan = result.get("trade_plan", {})
    capital_plan = result.get("capital_plan", {})
    candidate = stock.get("candidate") or {}
    fundamentals = stock.get("fundamentals", {}) or {}
    sentiment = news.get("sentiment", {}) if isinstance(news.get("sentiment"), dict) else {}
    liquidity = prune_for_llm(overview.get("liquidity"))
    foreign_flow = prune_for_llm(market.get("foreign"))
    macro = prune_for_llm(news.get("macro", {}))
    fundamentals_payload = prune_for_llm(fundamentals)
    quote_payload = prune_for_llm(stock.get("quote", {}))

    payload = {
        "symbol": result.get("symbol"),
        "action": trade_plan.get("action"),
        "scores": {
            "total": scores.get("total_score"),
            "market": scores.get("market_score"),
            "news": scores.get("news_score"),
            "technical": scores.get("technical_score"),
            "fundamental": scores.get("fundamental_score"),
            "risk": scores.get("risk_score"),
        },
        "market": {
            "regime": overview.get("market_regime"),
            "market_score_hint": overview.get("market_score_hint"),
            "vnindex_change_pct": vnindex.get("change_pct"),
            "liquidity": liquidity,
            "foreign_flow": foreign_flow,
        },
        "quote": quote_payload,
        "volume_ratio": candidate.get("volume_ratio_vs_csv_average"),
        "trend_pct": candidate.get("trend_pct_from_first_row"),
        "fundamentals": (
            {k: fundamentals_payload.get(k) for k in ("pe", "pb", "roe_pct", "revenue_growth_pct", "profit_growth_pct") if k in fundamentals_payload}
            if isinstance(fundamentals_payload, dict)
            else None
        ),
        "news_sentiment": sentiment.get("label") or sentiment.get("classification"),
        "news_score": scores.get("news_score"),
        "macro": macro,
        "headlines": [item.get("title") for item in company_items[:2] if item.get("title")],
        "trade": {
            "entry": trade_plan.get("entry"),
            "stop_loss": trade_plan.get("stop_loss"),
            "take_profit": trade_plan.get("take_profit"),
            "risk_reward": trade_plan.get("risk_reward"),
            "confidence": trade_plan.get("confidence"),
            "buy_gate_passed": trade_plan.get("buy_gate_passed"),
            "gate_notes": trade_plan.get("gate_notes", []),
        },
        "capital": {
            "suggested": capital_plan.get("suggested_capital"),
            "max_loss": capital_plan.get("max_loss"),
            "weight_pct": capital_plan.get("portfolio_weight_pct"),
        },
        "risks_identified": result.get("risks", []),
    }
    return prune_for_llm(payload) or {}


def parse_llm_json(text: str) -> dict | None:
    """Extract a valid JSON object containing a 'summary' key.

    Thinking models may place the final JSON at the
    end of a long reasoning trace. Simple first-'{' / last-'}' extraction grabs
    the wrong range. Instead, find the last occurrence of '"summary"' in the text
    and walk outward to locate the enclosing '{ ... }' block.
    """
    if not text:
        return None

    # Strategy 1: anchor on the last '"summary"' occurrence and find its object.
    anchor = text.rfind('"summary"')
    if anchor >= 0:
        # Walk left to find the opening '{'.
        start = text.rfind("{", 0, anchor)
        if start >= 0:
            # Walk right to find the matching closing '}'.
            depth = 0
            end = -1
            for i in range(start, len(text)):
                if text[i] == "{":
                    depth += 1
                elif text[i] == "}":
                    depth -= 1
                    if depth == 0:
                        end = i
                        break
            if end > start:
                candidate = text[start : end + 1]
                # Strip markdown code-fence if present.
                candidate = candidate.strip().strip("`").strip()
                if candidate.lower().startswith("json"):
                    candidate = candidate[4:].strip()
                try:
                    parsed = json.loads(candidate)
                    if isinstance(parsed, dict) and "summary" in parsed:
                        return parsed
                except json.JSONDecodeError:
                    pass

    # Strategy 2: plain last-'{' to last-'}' fallback.
    start = text.rfind("{")
    end = text.rfind("}")
    if start >= 0 and end > start:
        try:
            parsed = json.loads(text[start : end + 1])
            if isinstance(parsed, dict):
                return parsed
        except json.JSONDecodeError:
            pass

    return None


def _is_vietnamese(text: str) -> bool:
    """Heuristic: contains Vietnamese-specific diacritics."""
    viet_chars = "àáâãèéêìíòóôõùúăđơưạảấầẩẫắặẻẽếềệỉịọỏốồổỗộớờởỡợụủứừửữựỳỷỹỵ"
    return any(c in text.lower() for c in viet_chars)


def parse_from_thinking(text: str) -> dict | None:
    """Extract structured output from a thinking trace.

    Thinking models write analysis in the reasoning field but exhaust tokens
    before generating the final JSON block. Some models draft content in two passes:
    an English planning pass ("Needs to state X"), then a Vietnamese refined
    pass ("*Signal N:* Tỷ lệ → Cho thấy → Ảnh hưởng"). We extract from the
    refined Vietnamese pass only.
    """
    import re

    if not text or len(text) < 50:
        return None

    # -- summary: prefer the LAST '*Summary:*' or '*Revised Summary:*' that
    #   has Vietnamese text; fall back to any 'Khuyến nghị...' sentence. -----
    summary = ""
    # Find all '*Summary:*' occurrences (refined pass) and take the last Vietnamese one
    for m in reversed(list(re.finditer(
        r"\*+\s*(?:Revised\s+)?Summary\s*:?\*+\s*(.+)", text, re.IGNORECASE
    ))):
        candidate = m.group(1).strip().strip("*").strip()
        if len(candidate) > 20 and _is_vietnamese(candidate):
            summary = candidate
            break

    # Also try 'Let's write the content. *Summary:*' block
    if not summary:
        for m in reversed(list(re.finditer(
            r"[Ss]ummary[:\s]+Khuyến\s+nghị.+", text
        ))):
            candidate = m.group(0).split(":", 1)[-1].strip()
            if len(candidate) > 20:
                summary = candidate
                break

    # Final fallback: first "Khuyến nghị ... do ..." sentence
    if not summary:
        for m in re.finditer(r"Khuyến nghị\s+\S+\s+do\s+[^\.]{20,}\.", text):
            candidate = m.group(0).strip()
            if _is_vietnamese(candidate):
                summary = candidate
                break

    # -- signals: causal chain lines (→) that are Vietnamese ---------------
    signal_lines = []
    for line in text.splitlines():
        stripped = line.strip().strip("*").strip()
        if "→" not in stripped or len(stripped) < 40:
            continue
        if not _is_vietnamese(stripped):
            continue
        # Remove leading signal labels like "Signal 1 (Volume):"
        cleaned = re.sub(r"^\*?(?:Signal|Tín hiệu)\s+\d+[^:]*:\*?\s*", "", stripped, flags=re.IGNORECASE)
        cleaned = re.sub(r'^\d+\.\s*["""\'*]', "", cleaned).strip().strip("*").strip('"').strip()
        if len(cleaned) > 30:
            signal_lines.append(cleaned)

    # Deduplicate: keep the longer/last version when first 50 chars match
    seen_keys: dict[str, int] = {}
    for idx, s in enumerate(signal_lines):
        key = s[:50]
        if key not in seen_keys or len(signal_lines[idx]) > len(signal_lines[seen_keys[key]]):
            seen_keys[key] = idx
    signals = [signal_lines[i] for i in sorted(seen_keys.values())][:5]

    # -- discipline: last Vietnamese discipline sentence -------------------
    discipline = ""
    # Look for refined '*Discipline:*' or '*Revised Discipline:*' with Vietnamese
    for m in reversed(list(re.finditer(
        r"\*+\s*(?:Revised\s+)?Discipline\s*:?\*+\s*(.+)", text, re.IGNORECASE
    ))):
        candidate = m.group(1).strip().strip("*").strip()
        if len(candidate) > 20 and _is_vietnamese(candidate):
            discipline = candidate
            break

    if not discipline:
        for pattern in [
            r"Chỉ (?:kích hoạt|chuyển sang|thực hiện|mua|bán|giải ngân)[^\.]{20,}\.",
            r"Duy trì mức cắt lỗ[^\.]{10,}\.",
        ]:
            for m in reversed(list(re.finditer(pattern, text, re.IGNORECASE))):
                candidate = m.group(0).strip()
                if len(candidate) > 20:
                    discipline = candidate
                    break
            if discipline:
                break

    # -- missing_data: Vietnamese items listed after 'missing data' header --
    missing: list[str] = []
    for section_m in reversed(list(re.finditer(
        r"(?:missing.?data|dữ liệu thiếu|thiếu dữ liệu)[^\n]*\n((?:[ \t]*[\*\-\d][^\n]+\n?)+)",
        text, re.IGNORECASE
    ))):
        for line in section_m.group(1).splitlines():
            item = line.strip().lstrip("*-0123456789. ").strip()
            if item and _is_vietnamese(item) and len(item) > 15:
                missing.append(item)
        if missing:
            break
    missing = missing[:4]

    if not summary and not signals:
        return None

    return {
        "summary": summary or "",
        "signals": signals,
        "missing_data": missing,
        "discipline": discipline,
        "_source": "thinking_trace",
    }


def fallback_commentary(result: dict, model: str | None, reason: str, enabled: bool = True) -> dict:
    trade_plan = result.get("trade_plan", {})
    scores = result.get("scores", {})
    quote = result.get("stock", {}).get("quote", {})
    candidate = result.get("stock", {}).get("candidate") or {}
    action = trade_plan.get("action_label") or action_label(trade_plan.get("action", "NO TRADE"))
    total_score = scores.get("total_score", "N/A")
    rr = trade_plan.get("risk_reward", "N/A")
    price = quote.get("price") or trade_plan.get("entry")
    gate_notes = trade_plan.get("gate_notes") or []
    buy_gate = trade_plan.get("buy_gate_passed", False)
    if action in {"HOLD", "WATCHLIST", "NO TRADE"}:
        why = gate_notes[0] if gate_notes else "điều kiện thị trường chưa đạt ngưỡng an toàn"
        verdict = f"{result.get('symbol')} chưa đủ điều kiện vào lệnh: {why.rstrip('.')}."
    else:
        verdict = f"{result.get('symbol')} đủ điều kiện {action} với risk/reward {rr}."
    insights = []
    vol = candidate.get("volume_ratio_vs_csv_average")
    if vol is not None:
        vol_note = "khối lượng xác nhận xu hướng" if float(vol) >= 1.15 else "khối lượng chưa xác nhận — động lực yếu"
        insights.append(f"Khối lượng {vol}x trung bình → {vol_note}.")
    if not buy_gate and gate_notes:
        insights.append(f"Cổng BUY chưa mở: {'; '.join(gate_notes)}")
    return {
        "enabled": enabled,
        "source": "llm_empty_fallback" if enabled else "fallback",
        "model": model,
        "summary": verdict,
        "signals": insights,
        "missing_data": [],
        "discipline": f"Không tự động đặt lệnh. {reason}",
    }


def list_llm_models(base_url: str, api_key: str) -> list[str]:
    request = Request(
        f"{base_url}/models",
        headers={"Accept": "application/json", "Authorization": f"Bearer {api_key}"},
        method="GET",
    )
    with urlopen(request, timeout=float(os.environ.get("LLM_TIMEOUT", "90"))) as response:
        payload = json.loads(response.read().decode("utf-8"))
    raw_models = payload.get("data", payload) if isinstance(payload, dict) else payload
    models = []
    if isinstance(raw_models, list):
        for item in raw_models:
            if isinstance(item, str):
                models.append(item)
            elif isinstance(item, dict):
                model_id = item.get("id") or item.get("name") or item.get("model")
                if model_id:
                    models.append(str(model_id))
    return models


def choose_llm_model(models: list[str], exclude: set[str] | None = None) -> str | None:
    exclude = exclude or set()
    candidates = [model for model in models if model and model not in exclude]
    if not candidates:
        return None
    preference = [
        item.strip().lower()
        for item in os.environ.get("LLM_MODEL_PREFERENCE", "gemma,qwen,minimax").split(",")
        if item.strip()
    ]
    lowered = [(model, model.lower()) for model in candidates]
    for token in preference:
        for model, lower in lowered:
            if token in lower:
                return model
    return candidates[0]


def resolve_llm_model(base_url: str, api_key: str) -> tuple[str | None, str | None, list[str]]:
    configured = os.environ.get("LLM_MODEL", "").strip() or os.environ.get("DEFAULT_LLM_MODEL", "").strip()
    if configured:
        return configured, "configured", []
    try:
        models = list_llm_models(base_url, api_key)
    except Exception as exc:
        return None, f"Không lấy được danh sách model từ {base_url}/models: {exc}", []
    selected = choose_llm_model(models)
    if selected:
        return selected, "auto_selected", models
    return None, "Endpoint không trả model khả dụng. Hãy set LLM_MODEL thủ công.", models


def llm_error_message(exc: Exception, model: str, base_url: str) -> str:
    if isinstance(exc, HTTPError) and exc.code == 401:
        return (
            f"AI model chưa xác thực được (401 Unauthorized). "
            f"Kiểm tra LLM_API_KEY, LLM_BASE_URL và model '{model}'. "
            "Bạn có thể đổi model bằng biến LLM_MODEL."
        )
    if isinstance(exc, HTTPError) and exc.code == 404:
        return (
            f"Không tìm thấy endpoint/model (404 Not Found) cho model '{model}' tại {base_url}. "
            "Hãy kiểm tra LLM_BASE_URL hoặc đổi LLM_MODEL sang model ID có trong catalog."
        )
    return f"AI model chưa trả được luận giải: {exc}"


def request_llm_completion(base_url: str, api_key: str, body: dict) -> dict:
    request = Request(
        f"{base_url}/chat/completions",
        data=json.dumps(body, ensure_ascii=False).encode("utf-8"),
        headers={"Content-Type": "application/json", "Authorization": f"Bearer {api_key}"},
        method="POST",
    )
    with urlopen(request, timeout=float(os.environ.get("LLM_TIMEOUT", "90"))) as response:
        return json.loads(response.read().decode("utf-8"))


def call_llm_commentary(result: dict) -> dict:
    if os.environ.get("LLM_COMMENTARY_ENABLED", "1").strip().lower() in {"0", "false", "no"}:
        return {"enabled": False, "source": "disabled", "summary": "Luận giải AI đang tắt.", "signals": []}

    api_key = os.environ.get("LLM_API_KEY", "").strip()
    base_url = os.environ.get("LLM_BASE_URL", "https://maas-llm-aiplatform-hcm.api.vngcloud.vn/v1").strip().rstrip("/")
    if not api_key:
        return {
            "enabled": False,
            "source": "not_configured",
            "model": None,
            "summary": "Chưa cấu hình LLM_API_KEY nên phần luận giải AI chưa chạy.",
            "signals": [],
            "missing_data": [],
        }

    model, model_source, available_models = resolve_llm_model(base_url, api_key)
    if not model:
        return {
            "enabled": False,
            "source": "model_not_configured",
            "model": None,
            "summary": model_source or "Chưa chọn được model. Hãy set LLM_MODEL.",
            "signals": [],
            "missing_data": [],
            "available_models": available_models,
        }

    prompt_payload = compact_for_llm(result)
    body = {
        "model": model,
        "temperature": 0.2,
        "max_tokens": 3000,
        "messages": [
            {
                "role": "system",
                "content": (
                    "Bạn là AI Stock Analyst chuyên phân tích thị trường chứng khoán Việt Nam. "
                    "Nhiệm vụ KHÔNG phải mô tả dữ liệu. Nhiệm vụ là: "
                    "(1) tìm insight quan trọng nhất mà dữ liệu ngụ ý, "
                    "(2) xác định cơ hội và rủi ro thực sự, "
                    "(3) đưa ra quyết định đầu tư rõ ràng, "
                    "(4) giải thích lý do ngắn gọn, logic. "
                    "Người dùng không cần biết dữ liệu nói gì — họ cần biết dữ liệu NGỤ Ý điều gì. "
                    "Không lặp lại số liệu đầu vào. Không bịa thêm số liệu ngoài dữ liệu được cung cấp. "
                    "Nếu một nhóm dữ liệu bị thiếu, null, unavailable, missing hoặc provider_error thì bỏ qua hoàn toàn; "
                    "không dùng nó làm luận cứ, không suy đoán thay, và không tạo insight về việc thiếu dữ liệu."
                ),
            },
            {
                "role": "user",
                "content": (
                    "Phân tích dữ liệu sau và trả về JSON hợp lệ với các khóa:\n"
                    "- summary: 1-2 câu verdict — quyết định đầu tư và lý do cốt lõi (viết như analyst, không như báo cáo)\n"
                    "- signals: 3-5 insights, mỗi insight là 1 điều dữ liệu NGỤ Ý (cơ hội HOẶC rủi ro), không phải mô tả dữ liệu\n"
                    "- discipline: 1 câu hành động cụ thể — làm gì ngay bây giờ, điều kiện nào phải đạt trước khi vào lệnh\n\n"
                    "Chỉ luận giải trên các trường đang có giá trị thật trong JSON. Không nhắc đến các trường bị thiếu.\n\n"
                    "Dữ liệu:\n"
                    + json.dumps(prompt_payload, ensure_ascii=False)
                ),
            },
        ],
    }
    try:
        payload = request_llm_completion(base_url, api_key, body)
    except Exception as exc:
        if isinstance(exc, HTTPError) and exc.code == 404 and os.environ.get("LLM_AUTO_FALLBACK", "1").strip().lower() not in {"0", "false", "no"}:
            try:
                models = available_models or list_llm_models(base_url, api_key)
                fallback_model = choose_llm_model(models, exclude={model})
                if fallback_model:
                    body["model"] = fallback_model
                    payload = request_llm_completion(base_url, api_key, body)
                    model = fallback_model
                    model_source = "auto_fallback_after_404"
                else:
                    raise exc
            except Exception as fallback_exc:
                message = llm_error_message(fallback_exc, model, base_url)
                return {
                    "enabled": False,
                    "source": "llm_error",
                    "model": model,
                    "summary": message,
                    "signals": [],
                    "missing_data": [],
                    "available_models": available_models,
                }
        else:
            message = llm_error_message(exc, model, base_url)
            return {
                "enabled": False,
                "source": "llm_error",
                "model": model,
                "summary": message,
                "signals": [],
                "missing_data": [],
                "available_models": available_models,
            }

    choice = payload.get("choices", [{}])[0] if isinstance(payload.get("choices"), list) else {}
    message = choice.get("message", {}) if isinstance(choice, dict) else {}
    content = ""
    if isinstance(message, dict):
        content = (
            message.get("content")
            or message.get("reasoning_content")
            or message.get("reasoning")
            or ""
        )
    if not content and isinstance(choice, dict):
        content = choice.get("text") or ""
    if str(content).strip().lower() in {"", "none", "null"}:
        return fallback_commentary(result, model, "AI model đã được gọi nhưng không trả nội dung luận giải.")
    parsed = parse_llm_json(content) if isinstance(content, str) else None
    source = "llm"
    # Thinking models may exhaust max_tokens during reasoning and
    # never emit the final JSON block. Fall back to extracting structured content
    # directly from the thinking trace instead of dumping raw text.
    if not parsed and isinstance(content, str):
        parsed = parse_from_thinking(content)
        if parsed:
            source = "llm_thinking"
    if not parsed:
        parsed = {"summary": str(content).strip(), "signals": [], "missing_data": [], "discipline": ""}
    summary = str(parsed.get("summary", "")).strip()
    # If summary still contains the raw thinking preamble, it means extraction
    # failed entirely — fall back to the rule-based commentary.
    if not summary or summary.lower() in {"none", "null"} or summary.lower().startswith("thinking process"):
        return fallback_commentary(result, model, "AI model có trả nội dung nhưng hệ thống chưa trích được summary.")
    raw_signals = parsed.get("signals") if isinstance(parsed.get("signals"), list) else []
    signals = []
    for s in raw_signals:
        if isinstance(s, str):
            signals.append(s)
        elif isinstance(s, dict):
            # Model returned causal chain as object keys {data, meaning, impact}
            parts = [s.get("data", ""), s.get("meaning", ""), s.get("impact", "")]
            joined = " → ".join(p for p in parts if p)
            if joined:
                signals.append(joined)

    return {
        "enabled": True,
        "source": source,
        "model": model,
        "model_source": model_source,
        "summary": summary,
        "signals": signals,
        "missing_data": [],
        "discipline": parsed.get("discipline") or "",
    }


def analyze_symbol(symbol: str, account_value: float, risk_pct: float) -> dict:
    symbol = mcp.symbol_key(symbol)
    provider = mcp.provider_status({})
    screen = mcp.screen_candidate_symbols({"limit": 10})
    candidates = screen.get("candidates", [])
    candidate = next((item for item in candidates if item["symbol"] == symbol), None)
    quote = mcp.get_stock_quote({"symbol": symbol})
    ohlcv = mcp.get_stock_ohlcv({"symbol": symbol, "limit": 80})
    market = mcp.get_market_overview({})
    vnindex = mcp.get_vnindex({})
    sector = mcp.get_sector_flow({})
    foreign = mcp.get_foreign_flow({"symbol": symbol})
    company_news = mcp.get_company_news({"symbol": symbol})
    macro_news = mcp.get_macro_news({})
    global_news = mcp.get_global_news({})
    sentiment = mcp.get_sentiment({"symbol": symbol})
    fundamentals = mcp.get_financial_statement({"symbol": symbol})
    valuation = mcp.get_valuation({"symbol": symbol})
    user_account = round(account_value)
    portfolio = {
        "cash": {"cash_balance": user_account, "currency": "VND", "source": "analysis_input"},
        "buying_power": {"buying_power": user_account, "currency": "VND", "source": "analysis_input"},
        "positions": mcp.get_positions({}),
        "pnl": mcp.get_portfolio_pnl({}),
        "risk": mcp.calculate_portfolio_risk({}),
    }

    price = to_float(quote.get("price"), 0)
    if price <= 0:
        return {
            "symbol": symbol,
            "error": f"Chưa có dữ liệu giá cho {symbol}. Hãy thêm CSV vào mcp/vietnam_stock_mcp/data.",
            "provider": provider,
            "raw": {"quote": quote, "screen": screen},
            "data_calls": collect_external_calls({"quote": quote, "screen": screen, "provider": provider}),
        }

    stop_loss = round(price * 0.95, -2)
    take_profit = round(price + (price - stop_loss) * 2.2, -2)
    rr = mcp.calculate_risk_reward({"entry_price": price, "stop_loss": stop_loss, "take_profit": take_profit})
    position = mcp.calculate_position_size(
        {
            "account_value": account_value,
            "entry_price": price,
            "stop_loss": stop_loss,
            "risk_pct": risk_pct,
            "max_position_pct": 25,
        }
    )
    max_loss = mcp.calculate_max_loss(
        {"entry_price": price, "stop_loss": stop_loss, "quantity": position.get("quantity", 0)}
    )

    market_score = int(market.get("market_score_hint", 55))
    foreign_net = to_float(foreign.get("net_buy_vnd_billion"), 0) if isinstance(foreign, dict) else 0
    if foreign_net > 0:
        market_score += 2
    elif foreign_net < 0:
        market_score -= 2
    market_score = max(0, min(100, market_score))

    company_news_score = int(sentiment.get("score", 50))
    macro_items = macro_news.get("items", []) if isinstance(macro_news, dict) else []
    macro_sentiment = macro_items[0].get("sentiment") if macro_items and isinstance(macro_items[0], dict) else "Neutral"
    macro_score = score_from_sentiment(macro_sentiment)
    news_score = round(company_news_score * 0.75 + macro_score * 0.25)
    fundamental_score = 50
    if fundamentals.get("revenue_growth_pct") is not None:
        fundamental_score += min(to_float(fundamentals.get("revenue_growth_pct"), 0), 25) * 0.45
    if fundamentals.get("profit_growth_pct") is not None:
        fundamental_score += min(to_float(fundamentals.get("profit_growth_pct"), 0), 25) * 0.45
    if fundamentals.get("roe_pct") is not None:
        fundamental_score += min(to_float(fundamentals.get("roe_pct"), 0), 30) * 0.5
    technical_score = candidate["score"] if candidate else 55
    stock_score = round(min(100, technical_score * 0.55 + fundamental_score * 0.45), 1)
    portfolio_fit_score = 82 if not portfolio["positions"]["positions"] else 68
    risk_score = 78 if rr.get("risk_reward", 0) >= 2 else 48
    total_score = round(
        0.25 * market_score
        + 0.20 * news_score
        + 0.30 * stock_score
        + 0.10 * portfolio_fit_score
        + 0.15 * risk_score,
        1,
    )

    base_action = action_from_score(total_score)
    market_positive = market.get("market_regime") == "Bull Market" or market_score >= 70
    news_neutral_plus = news_score >= 45
    volume_confirmed = bool(candidate and candidate.get("volume_ratio_vs_csv_average", 0) >= 1.15)
    rr_ok = rr.get("risk_reward", 0) >= 2
    buy_gate_passed = market_positive and news_neutral_plus and volume_confirmed and rr_ok
    action = base_action
    gate_notes = []
    if base_action == "BUY" and not buy_gate_passed:
        action = "WATCHLIST"
    if not market_positive:
        gate_notes.append("Thị trường chưa đủ tích cực cho lệnh MUA.")
    if not news_neutral_plus:
        gate_notes.append("Cảm tính tin tức thấp hơn mức trung tính.")
    if not volume_confirmed:
        gate_notes.append("Xác nhận khối lượng chưa đủ mạnh.")
    if not rr_ok:
        gate_notes.append("Risk/reward dưới 2.")

    confidence = "High" if total_score >= 80 and buy_gate_passed else "Medium" if total_score >= 65 else "Low"
    risks = [
        "Dữ liệu demo là mẫu offline, chưa phải realtime.",
        "Chế độ thị trường hiện chưa xác nhận xu hướng tăng rõ ràng.",
        "Định giá có thể không còn hấp dẫn nếu PE/PB tăng hoặc tăng trưởng chậm lại.",
    ]
    if provider.get("data_mode") == "live_provider":
        risks[0] = (
            "Dữ liệu đến từ live_provider cấu hình qua MCP. Vẫn cần kiểm tra chất lượng/độ trễ của API nguồn."
        )

    result = {
        "symbol": symbol,
        "generated_from": provider.get("data_mode", "unknown"),
        "provider": provider,
        "scores": {
            "market_score": market_score,
            "news_score": news_score,
            "company_news_score": company_news_score,
            "macro_score": macro_score,
            "technical_score": round(technical_score, 1),
            "fundamental_score": round(fundamental_score, 1),
            "stock_score": stock_score,
            "portfolio_fit_score": portfolio_fit_score,
            "risk_score": risk_score,
            "total_score": total_score,
        },
        "market": {"overview": market, "vnindex": vnindex, "sector": sector, "foreign": foreign},
        "news": {
            "company": company_news,
            "macro": macro_news,
            "global": global_news,
            "sentiment": sentiment,
            "impact": classify_news(news_score),
            "impact_label": sentiment_label(classify_news(news_score)),
        },
        "stock": {
            "quote": quote,
            "ohlcv": ohlcv,
            "fundamentals": fundamentals,
            "valuation": valuation,
            "candidate": candidate,
        },
        "trade_plan": {
            "action": action,
            "action_label": action_label(action),
            "base_action_from_score": base_action,
            "base_action_label": action_label(base_action),
            "entry": price,
            "stop_loss": stop_loss,
            "take_profit": take_profit,
            "risk_reward": rr.get("risk_reward"),
            "confidence": confidence,
            "confidence_label": confidence_label(confidence),
            "buy_gate_passed": buy_gate_passed,
            "gate_notes": gate_notes,
        },
        "capital_plan": {
            "buying_power": portfolio["buying_power"].get("buying_power"),
            "suggested_capital": position.get("capital"),
            "position_size": position.get("quantity"),
            "portfolio_weight_pct": position.get("portfolio_weight_pct"),
            "max_loss": max_loss.get("max_loss"),
            "risk_pct": risk_pct,
        },
        "risks": risks,
        "next_action": (
            "Theo dõi thêm, chỉ cân nhắc giải ngân khi market regime cải thiện và dữ liệu realtime xác nhận."
            if action == "WATCHLIST"
            else "Không giao dịch mới cho tới khi điều kiện rủi ro/lợi nhuận và bối cảnh thị trường rõ hơn."
            if action == "NO TRADE"
            else "Giữ kỷ luật theo stop loss/take profit đã nêu."
        ),
    }
    result["data_quality"] = collect_data_quality(result)
    result["data_calls"] = collect_external_calls(result)
    return result


class Handler(BaseHTTPRequestHandler):
    def log_message(self, format: str, *args: object) -> None:
        return

    def send_json(self, payload: object, status: int = 200) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def send_file(self, path: Path) -> None:
        if not path.exists() or not path.is_file():
            self.send_error(404)
            return
        content_types = {
            ".html": "text/html; charset=utf-8",
            ".css": "text/css; charset=utf-8",
            ".js": "application/javascript; charset=utf-8",
        }
        body = path.read_bytes()
        self.send_response(200)
        self.send_header("Content-Type", content_types.get(path.suffix, "application/octet-stream"))
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self) -> None:
        parsed = urlparse(self.path)
        if parsed.path == "/health":
            self.send_json({"status": "ok", "service": "vietnam-stock-ui"})
            return
        if parsed.path == "/api/screen":
            self.send_json(mcp.screen_candidate_symbols({"limit": 10}))
            return
        if parsed.path == "/api/symbols":
            self.send_json(mcp.available_symbols({}))
            return
        if parsed.path == "/api/provider":
            self.send_json(mcp.provider_status({}))
            return
        if parsed.path == "/api/analyze":
            params = parse_qs(parsed.query)
            symbol = params.get("symbol", ["FPT"])[0]
            account_value = to_float(params.get("account_value", [500_000_000])[0], 500_000_000)
            risk_pct = to_float(params.get("risk_pct", [1])[0], 1)
            self.send_json(analyze_symbol(symbol, account_value, risk_pct))
            return
        if parsed.path == "/api/commentary":
            params = parse_qs(parsed.query)
            symbol = params.get("symbol", ["FPT"])[0]
            account_value = to_float(params.get("account_value", [500_000_000])[0], 500_000_000)
            risk_pct = to_float(params.get("risk_pct", [1])[0], 1)
            result = analyze_symbol(symbol, account_value, risk_pct)
            self.send_json({"llm_commentary": call_llm_commentary(result)})
            return
        if parsed.path == "/":
            self.send_file(WEB_DIR / "index.html")
            return
        safe = parsed.path.lstrip("/")
        self.send_file(WEB_DIR / safe)


def main() -> None:
    port = int(os.environ.get("VN_STOCK_UI_PORT", "8765"))
    server = ThreadingHTTPServer(("0.0.0.0", port), Handler)
    print(f"Vietnam Stock UI running at http://0.0.0.0:{port}", flush=True)
    server.serve_forever()


if __name__ == "__main__":
    main()
