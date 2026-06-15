const state = {
  screen: null,
  analysis: null,
};

const $ = (id) => document.getElementById(id);

function formatMoney(value) {
  if (value === null || value === undefined || Number.isNaN(Number(value))) return "N/A";
  return `${Number(value).toLocaleString("en-US", { maximumFractionDigits: 0 })} VND`;
}

function formatNumber(value, digits = 1) {
  if (value === null || value === undefined || Number.isNaN(Number(value))) return "N/A";
  return Number(value).toLocaleString("en-US", { maximumFractionDigits: digits });
}

function isUnavailable(value) {
  return value === null || value === undefined || ["", "N/A", "NA", "None", "null", "Unknown"].includes(String(value).trim());
}

function displayValue(value, fallback = "Chưa có dữ liệu từ provider") {
  return isUnavailable(value) ? fallback : value;
}

function unavailableNote(payload, fallback) {
  if (payload?.data_mode === "unavailable") return payload.note || fallback;
  return null;
}

function formatLiquidity(liquidity) {
  if (!liquidity) return "Chưa có dữ liệu thanh khoản từ provider";
  const value = liquidity.value_vnd_billion;
  const assessment = translateMarket(liquidity.assessment);
  if (!isUnavailable(value)) {
    const ratio = isUnavailable(liquidity.ratio_vs_20d) ? "" : ` · ${liquidity.ratio_vs_20d}x TB20`;
    const coverage = isUnavailable(liquidity.coverage_count) ? "" : ` · ${liquidity.coverage_count}/${liquidity.universe_count || "?"} mã`;
    return `${formatNumber(value, 1)} tỷ VND · ${displayValue(assessment, "Chưa phân loại")}${ratio}${coverage}`;
  }
  if (!isUnavailable(assessment)) return assessment;
  return "Chưa có dữ liệu thanh khoản từ provider";
}

function formatForeignFlow(foreign) {
  const note = unavailableNote(foreign, "Chưa có dữ liệu khối ngoại live cho mã này");
  if (note) return "Chưa có dữ liệu khối ngoại live cho mã này";
  if (foreign?.signal_type === "market_microstructure_proxy") {
    const parts = [];
    if (!isUnavailable(foreign.total_value_vnd_billion)) parts.push(`GTGD ${formatNumber(foreign.total_value_vnd_billion, 1)} tỷ`);
    if (!isUnavailable(foreign.volume)) parts.push(`KL ${formatNumber(foreign.volume, 0)} cp`);
    if (!isUnavailable(foreign.price_change_pct)) parts.push(`Biến động ${formatNumber(foreign.price_change_pct, 2)}%`);
    if (!isUnavailable(foreign.foreign_room)) parts.push(`Room NN ${formatNumber(foreign.foreign_room, 0)} cp`);
    return parts.length ? `Thay thế: ${parts.join(" · ")}` : "Chưa có khối ngoại, dùng tín hiệu price board thay thế";
  }
  if (!isUnavailable(foreign?.net_buy_vnd_billion)) {
    const asOf = isUnavailable(foreign.as_of) ? "" : ` · ${foreign.as_of}`;
    const estimate = foreign.estimated_value ? "~" : "";
    const volume = isUnavailable(foreign.net_buy_volume) ? "" : ` · KL ròng ${formatNumber(foreign.net_buy_volume, 0)} cp`;
    return `${estimate}${formatNumber(foreign.net_buy_vnd_billion, 1)} tỷ VND · ${displayValue(translateMarket(foreign.assessment), "Chưa phân loại")}${volume}${asOf}`;
  }
  if (!isUnavailable(foreign?.net_buy_volume)) {
    const asOf = isUnavailable(foreign.as_of) ? "" : ` · ${foreign.as_of}`;
    return `${formatNumber(foreign.net_buy_volume, 0)} cp · ${displayValue(translateMarket(foreign.assessment), "Chưa phân loại")}${asOf}`;
  }
  return displayValue(translateMarket(foreign?.assessment), "Chưa có dữ liệu khối ngoại từ provider");
}

function formatMacroNews(macro) {
  const note = unavailableNote(macro, "Provider chưa hỗ trợ tin vĩ mô");
  if (note) return note;
  const first = macro?.items?.[0];
  const indicators = macro?.indicators || [];
  const indicatorText = indicators
    .filter((item) => !isUnavailable(item.value))
    .slice(0, 2)
    .map((item) => `${item.label}: ${formatNumber(item.value, 2)}${item.unit ? ` ${item.unit}` : ""}`)
    .join(" · ");
  if (first || indicatorText) {
    const sentiment = first?.sentiment ? translateSentiment(first.sentiment) : "Có dữ liệu";
    return indicatorText ? `${sentiment} · ${indicatorText}` : `${sentiment} · ${first.title}`;
  }
  return "Chưa có dữ liệu vĩ mô từ provider";
}

function translateAction(action) {
  const labels = {
    BUY: "MUA",
    WATCHLIST: "THEO DÕI",
    HOLD: "NẮM GIỮ",
    SELL: "BÁN",
    "NO TRADE": "KHÔNG GIAO DỊCH",
  };
  return labels[action] || action || "N/A";
}

function translateMarket(value) {
  const labels = {
    "Bull Market": "Thị trường tăng",
    Neutral: "Trung tính",
    "Bear Market": "Thị trường giảm",
    High: "Cao",
    Low: "Thấp",
    Average: "Trung bình",
    "Mild net buy": "Mua ròng nhẹ",
    "Slight net buy": "Mua ròng nhẹ",
    "Net buy": "Mua ròng",
    "Net sell": "Bán ròng",
  };
  return labels[value] || value || "N/A";
}

function translateSentiment(value) {
  const labels = {
    "Very Positive": "Rất tích cực",
    Positive: "Tích cực",
    Neutral: "Trung tính",
    Negative: "Tiêu cực",
    "Very Negative": "Rất tiêu cực",
  };
  return labels[value] || value || "N/A";
}

function translateConfidence(value) {
  const labels = {
    High: "Cao",
    Medium: "Trung bình",
    Low: "Thấp",
  };
  return labels[value] || value || "N/A";
}

async function getJson(url) {
  const response = await fetch(url);
  if (!response.ok) throw new Error(`HTTP ${response.status}`);
  return response.json();
}

function setMetric(id, value, action) {
  const node = $(id);
  node.textContent = value;
  node.className = "";
  if (action) node.classList.add(`action-${action.toLowerCase().replaceAll(" ", "-")}`);
}

function renderKv(id, rows) {
  const node = $(id);
  node.innerHTML = "";
  rows.forEach(([key, value]) => {
    const wrap = document.createElement("div");
    wrap.className = "kv";
    const dt = document.createElement("dt");
    const dd = document.createElement("dd");
    dt.textContent = key;
    dd.textContent = value ?? "N/A";
    wrap.append(dt, dd);
    node.appendChild(wrap);
  });
}

function renderProvider(provider) {
  const mode = provider.data_mode || "unknown";
  const label = $("providerLabel");
  label.textContent = `${provider.provider || "unknown"} · ${mode}`;
  label.className = "status-pill";
  if (mode === "live_provider") label.classList.add("status-live");
  if (mode === "offline_sample") label.classList.add("status-sample");
  if (mode === "provider_error") label.classList.add("status-error");

  $("sourceProvider").textContent = provider.provider || "N/A";
  $("sourceMode").textContent = mode;
  $("sourceBase").textContent = provider.api_base_url || "Không cấu hình";
  $("sourceChecked").textContent = provider.checked_at || "N/A";
  $("sourceNote").textContent = provider.note || "Không có ghi chú provider.";
}

function renderLlmCommentary(commentary, loading = false) {
  const status = $("llmStatus");
  const summary = $("llmSummary");
  const signals = $("llmSignals");
  const discipline = $("llmDiscipline");
  signals.innerHTML = "";

  if (loading) {
    status.textContent = "Đang phân tích thị trường...";
    summary.textContent = "AI đang đánh giá dữ liệu giá, dòng tiền và tin tức mới nhất...";
    discipline.textContent = "";
    return;
  }

  if (!commentary) {
    status.textContent = "Chưa có dữ liệu";
    summary.textContent = "Chưa có luận giải từ AI.";
    discipline.textContent = "";
    return;
  }

  const modelSource = commentary.model_source ? ` · ${commentary.model_source}` : "";
  status.textContent = commentary.enabled ? `${commentary.model || "AI model"} · đã chạy${modelSource}` : "Chưa chạy";
  summary.textContent = commentary.summary || "AI chưa trả nội dung luận giải.";

  const rows = [...(commentary.signals || [])];
  rows.forEach((item) => {
    const li = document.createElement("li");
    li.textContent = item;
    signals.appendChild(li);
  });
  discipline.textContent = commentary.discipline || "Luận giải chỉ hỗ trợ đọc bối cảnh; không tự động đặt lệnh giao dịch thật.";
}

function renderCandidates(screen) {
  const list = $("candidateList");
  list.innerHTML = "";
  if (!screen.candidates.length) {
    list.textContent = "Không tìm thấy mã ứng viên.";
    return;
  }
  $("candidateLabel").textContent = `Đề xuất: ${screen.recommended_symbol}`;
  screen.candidates.forEach((candidate) => {
    const row = document.createElement("div");
    row.className = "candidate";
    row.innerHTML = `
      <strong>${candidate.symbol} · ${candidate.score}</strong>
      <button type="button" data-symbol="${candidate.symbol}">Phân tích</button>
      <small>${candidate.change_pct}% · KL ${candidate.volume_ratio_vs_csv_average}x · ${translateSentiment(candidate.sentiment)}</small>
    `;
    row.querySelector("button").addEventListener("click", () => {
      $("symbolSelect").value = candidate.symbol;
      analyze();
    });
    list.appendChild(row);
  });
}

function drawChart(rows) {
  const canvas = $("priceCanvas");
  const rect = canvas.getBoundingClientRect();
  const scale = window.devicePixelRatio || 1;
  canvas.width = Math.floor(rect.width * scale);
  canvas.height = Math.floor(rect.height * scale);
  const ctx = canvas.getContext("2d");
  ctx.scale(scale, scale);

  const width = rect.width;
  const height = rect.height;
  ctx.clearRect(0, 0, width, height);

  if (!rows || rows.length < 2) {
    ctx.fillStyle = "#647276";
    ctx.font = "14px system-ui";
    ctx.fillText("Chưa có dữ liệu biểu đồ", 18, 30);
    return;
  }

  const pad = { left: 54, right: 18, top: 20, bottom: 54 };
  const plotW = width - pad.left - pad.right;
  const plotH = height - pad.top - pad.bottom;
  const highs = rows.map((row) => row.high);
  const lows = rows.map((row) => row.low);
  const volumes = rows.map((row) => row.volume);
  const maxPrice = Math.max(...highs);
  const minPrice = Math.min(...lows);
  const maxVolume = Math.max(...volumes);
  const priceRange = maxPrice - minPrice || 1;

  ctx.strokeStyle = "#d8e0de";
  ctx.lineWidth = 1;
  for (let i = 0; i <= 4; i += 1) {
    const y = pad.top + (plotH * i) / 4;
    ctx.beginPath();
    ctx.moveTo(pad.left, y);
    ctx.lineTo(width - pad.right, y);
    ctx.stroke();
    const price = maxPrice - (priceRange * i) / 4;
    ctx.fillStyle = "#647276";
    ctx.font = "11px system-ui";
    ctx.fillText(formatNumber(price, 0), 8, y + 4);
  }

  const candleW = Math.max(4, Math.min(16, plotW / rows.length - 4));
  rows.forEach((row, index) => {
    const x = pad.left + (plotW * index) / Math.max(1, rows.length - 1);
    const highY = pad.top + ((maxPrice - row.high) / priceRange) * plotH;
    const lowY = pad.top + ((maxPrice - row.low) / priceRange) * plotH;
    const openY = pad.top + ((maxPrice - row.open) / priceRange) * plotH;
    const closeY = pad.top + ((maxPrice - row.close) / priceRange) * plotH;
    const up = row.close >= row.open;
    const color = up ? "#0f766e" : "#b42318";

    const volumeH = maxVolume ? (row.volume / maxVolume) * 42 : 0;
    ctx.fillStyle = "rgba(100, 114, 118, 0.22)";
    ctx.fillRect(x - candleW / 2, height - pad.bottom + 10 + (42 - volumeH), candleW, volumeH);

    ctx.strokeStyle = color;
    ctx.beginPath();
    ctx.moveTo(x, highY);
    ctx.lineTo(x, lowY);
    ctx.stroke();

    ctx.fillStyle = color;
    ctx.fillRect(x - candleW / 2, Math.min(openY, closeY), candleW, Math.max(2, Math.abs(closeY - openY)));
  });

  ctx.fillStyle = "#647276";
  ctx.font = "11px system-ui";
  ctx.fillText(rows[0].date, pad.left, height - 12);
  ctx.fillText(rows[rows.length - 1].date, width - pad.right - 84, height - 12);
}

function renderAnalysis(data) {
  state.analysis = data;
  if (data.error) {
    setMetric("actionMetric", "THIẾU DỮ LIỆU", "NO TRADE");
    $("quoteLabel").textContent = data.error;
    if (data.provider) renderProvider(data.provider);
    renderLlmCommentary(data.llm_commentary);
    return;
  }

  const action = data.trade_plan.action;
  setMetric("actionMetric", translateAction(action), action);
  setMetric("scoreMetric", `${data.scores.total_score}/100`);
  setMetric("rrMetric", `${data.trade_plan.risk_reward}`);
  setMetric("positionMetric", `${formatNumber(data.capital_plan.position_size, 0)} cp`);

  $("quoteLabel").textContent = `${data.symbol} · ${formatMoney(data.trade_plan.entry)} · ${data.stock.quote.change_pct}%`;
  $("confidenceLabel").textContent = `Độ tin cậy: ${translateConfidence(data.trade_plan.confidence)}`;
  renderProvider(data.provider || {});

  renderKv("marketSummary", [
    ["Chế độ", translateMarket(data.market.overview.market_regime)],
    ["VNINDEX", `${data.market.vnindex.close} · ${data.market.vnindex.change_pct}%`],
    ["Thanh khoản", formatLiquidity(data.market.overview.liquidity)],
    ["Khối ngoại", formatForeignFlow(data.market.foreign)],
  ]);

  const firstNews = data.news.company.items?.[0];
  renderKv("newsSummary", [
    ["Cảm tính", `${translateSentiment(data.news.sentiment.sentiment)} · ${data.news.sentiment.score}/100`],
    ["Tác động", translateSentiment(data.news.impact)],
    ["Tin chính", firstNews ? firstNews.title : "Chưa có tin doanh nghiệp từ provider"],
    ["Vĩ mô", formatMacroNews(data.news.macro)],
  ]);

  renderKv("tradePlan", [
    ["Hành động", translateAction(data.trade_plan.action)],
    ["Điểm vào", formatMoney(data.trade_plan.entry)],
    ["Cắt lỗ", formatMoney(data.trade_plan.stop_loss)],
    ["Chốt lời", formatMoney(data.trade_plan.take_profit)],
    ["Điều kiện BUY", data.trade_plan.buy_gate_passed ? "Đạt" : data.trade_plan.gate_notes.join(" ")],
  ]);

  renderKv("capitalPlan", [
    ["Sức mua", formatMoney(data.capital_plan.buying_power)],
    ["Vốn đề xuất", formatMoney(data.capital_plan.suggested_capital)],
    ["Khối lượng", `${formatNumber(data.capital_plan.position_size, 0)} cp`],
    ["Lỗ tối đa", formatMoney(data.capital_plan.max_loss)],
  ]);

  renderLlmCommentary(data.llm_commentary);
  drawChart(data.stock.ohlcv.ohlcv);
}

async function loadSymbols() {
  const [symbols, screen] = await Promise.all([getJson("/api/symbols"), getJson("/api/screen")]);
  state.screen = screen;
  const select = $("symbolSelect");
  select.innerHTML = "";
  symbols.symbols.forEach((symbol) => {
    const option = document.createElement("option");
    option.value = symbol;
    option.textContent = symbol;
    select.appendChild(option);
  });
  if (screen.recommended_symbol) select.value = screen.recommended_symbol;
  renderCandidates(screen);
}

async function loadProvider() {
  const provider = await getJson("/api/provider");
  renderProvider(provider, []);
}

async function analyze() {
  const symbol = $("symbolSelect").value || state.screen?.recommended_symbol || "FPT";
  const account = $("accountInput").value || 500000000;
  const risk = $("riskInput").value || 1;
  const params = `symbol=${encodeURIComponent(symbol)}&account_value=${account}&risk_pct=${risk}`;
  $("analyzeBtn").disabled = true;
  $("analyzeBtn").textContent = "Đang tải";
  try {
    const data = await getJson(`/api/analyze?${params}`);
    renderAnalysis(data);
    renderLlmCommentary(null, true);  // show loading state immediately
    // Fetch LLM commentary in the background — doesn't block the UI
    getJson(`/api/commentary?${params}`)
      .then((res) => renderLlmCommentary(res.llm_commentary))
      .catch(() => renderLlmCommentary({ enabled: false, summary: "Không lấy được luận giải AI.", signals: [], discipline: "" }));
  } finally {
    $("analyzeBtn").disabled = false;
    $("analyzeBtn").textContent = "Phân tích";
  }
}

async function screenAndAnalyze() {
  const screen = await getJson("/api/screen");
  state.screen = screen;
  renderCandidates(screen);
  if (screen.recommended_symbol) {
    $("symbolSelect").value = screen.recommended_symbol;
    await analyze();
  }
}

$("analyzeBtn").addEventListener("click", analyze);
$("screenBtn").addEventListener("click", screenAndAnalyze);
window.addEventListener("resize", () => {
  if (state.analysis?.stock?.ohlcv?.ohlcv) drawChart(state.analysis.stock.ohlcv.ohlcv);
});

loadProvider().catch(() => {});
loadSymbols().then(analyze).catch((error) => {
  $("quoteLabel").textContent = error.message;
});
