# Decision Framework

Use this reference before issuing a final recommendation for a Vietnam stock portfolio decision.

## Data Sources And MCP Tool Map

Use available MCP tools when present. If a tool is unavailable, request the relevant data from the user or mark the evidence gap.

This repository includes a local offline-first MCP server at `mcp/vietnam_stock_mcp/server.py` and a project MCP config at `.mcp.json`. It exposes the tool names below and uses sample/local data from `mcp/vietnam_stock_mcp/data` unless a live provider is added later. Treat `data_mode: offline_sample` as non-live data and lower confidence accordingly.

Market MCP:
- `available_symbols()`
- `screen_candidate_symbols(limit)`
- `get_market_overview()`
- `get_vnindex()`
- `get_sector_flow()`
- `get_stock_quote(symbol)`
- `get_stock_ohlcv(symbol)`
- `get_foreign_flow(symbol)`
- `get_top_gainers()`
- `get_top_losers()`

News MCP:
- `search_news(query)`
- `get_company_news(symbol)`
- `get_macro_news()`
- `get_global_news()`
- `get_sentiment(symbol)`

Fundamental MCP:
- `get_financial_statement(symbol)`
- `get_income_statement(symbol)`
- `get_balance_sheet(symbol)`
- `get_cashflow(symbol)`
- `get_pe_pb(symbol)`
- `get_growth_metrics(symbol)`
- `get_valuation(symbol)`

Portfolio MCP:
- `get_cash_balance()`
- `get_buying_power()`
- `get_positions()`
- `get_portfolio_pnl()`
- `get_transaction_history()`

Risk MCP:
- `calculate_position_size()`
- `calculate_var()`
- `calculate_max_loss()`
- `calculate_risk_reward()`
- `calculate_portfolio_risk()`

Broker MCP:
- `place_buy_order()`
- `place_sell_order()`
- `cancel_order()`
- `modify_order()`
- `get_order_status()`

Notification MCP:
- `send_telegram()`
- `send_email()`
- `send_zalo()`

## Five-Layer Scoring

Layer 1: Market Regime
- Evaluate bull, neutral, or bear market.
- Use VNINDEX trend, VN30 trend if available, market breadth, and liquidity.
- Return `market_score` from 0 to 100.

Layer 2: News Impact
- Evaluate company, industry, macro, and global news.
- Classify as Very Positive, Positive, Neutral, Negative, or Very Negative.
- Return `news_score` from 0 to 100.

Layer 3: Stock Quality
- Technical checks: trend, RSI, MACD, breakout or breakdown, volume confirmation.
- Fundamental checks: revenue growth, profit growth, ROE, PE, PB, valuation.
- Return `stock_score` from 0 to 100.

Layer 4: Portfolio Fit
- Check current weight, sector exposure, concentration risk, and correlation.
- Return `portfolio_fit_score` from 0 to 100.

Layer 5: Risk Management
- Check risk per trade, portfolio risk, stop loss, take profit, and risk/reward.
- Return `risk_score` from 0 to 100.

## Final Score

Calculate:

```text
total_score =
  0.25 * market_score
+ 0.20 * news_score
+ 0.30 * stock_score
+ 0.10 * portfolio_fit_score
+ 0.15 * risk_score
```

Action thresholds:
- `total_score >= 80`: BUY
- `total_score >= 65`: WATCHLIST
- `total_score >= 50`: HOLD
- Otherwise: NO TRADE

Use SELL when stop loss is hit, thesis is invalidated, market regime deteriorates, or news is very negative. SELL can override threshold-based HOLD/WATCHLIST when risk control requires it.

## Hard Rules

Position sizing:
- Account equals 100%.
- Risk per trade: maximum 1%.
- Total portfolio risk: maximum 5%.
- Never all-in.
- Do not use margin when market regime is bear or news is negative.

BUY requires all of:
- Market Positive.
- News Neutral or better.
- Risk/reward at least 2.
- Volume confirmation.

If any BUY requirement is missing, return NO TRADE or WATCHLIST instead of BUY, and explain the missing condition.

## Required Output Format

Use these sections in order. **Each section must interpret data — do not repeat raw numbers without explaining what they mean for the decision.**

The pattern for every data point is: **[value] → [what it signals] → [how it shifts the recommendation]**.
Never write a section that only restates the data the user already has.

```markdown
## MARKET SUMMARY

Market Regime: [bull/neutral/bear] — [1 sentence: what specific signals confirm this regime, and whether it opens or blocks a BUY today]

VNINDEX: [value & change] — [what the trend and breadth say about risk appetite right now]

Liquidity: [value] — [thin or solid? how does this affect execution risk for this trade]

Foreign Flow: [net value] — [buying or selling? what it signals about institutional conviction]

**Market Verdict:** [1 decisive sentence: is the market a tailwind, headwind, or neutral for this trade?]

## NEWS SUMMARY

Key News: [headline(s)]

**Thesis Impact:** [does this news confirm, challenge, or invalidate the investment thesis? explain the causal link, not just the sentiment]

**Sentiment:** [classification] — [why this specific news moves sentiment this direction, and whether it is priced in or new information]

## STOCK ANALYSIS

Symbol: [symbol] — [business description in 1 line: what does this company actually do]

Current Price: [value] — [where it stands relative to support/resistance and recent trend]

**Technical Reasoning:** [describe the chart pattern in plain language: is price in an uptrend, consolidation, or breakdown? what do RSI and MACD signal about momentum? is volume confirming or diverging? conclude with whether the technical setup is ready for entry]

**Fundamental Reasoning:** [is this company growing revenue and profit? is ROE healthy? is valuation (PE/PB) stretched or reasonable versus peers? conclude with whether fundamentals justify the current price or represent a risk]

**Stock Score: [score]/100** — [1 sentence summarising why this score, not just listing inputs]

## TRADE PLAN

**Action: [BUY / WATCHLIST / HOLD / SELL / NO TRADE]**

**Why this action:** [2-3 sentences connecting the market verdict, news impact, and stock analysis to this specific action. If NO TRADE or WATCHLIST, state which hard gate failed and what would need to change]

Entry: [price] — [why this level: support zone, breakout trigger, or moving average confluence?]

Stop Loss: [price] — [why here: the level where the thesis is wrong, not just an arbitrary percentage]

Take Profit: [price] — [why here: resistance, valuation target, or sector ceiling?]

Risk/Reward: [ratio] — [is 2:1 or better met? if not, explain why this trade does not qualify]

Confidence: [Low / Medium / High] — [what is the main reason confidence is at this level: data quality, market uncertainty, or thesis strength?]

## CAPITAL PLAN

Buying Power: [value]

Suggested Capital: [value] — [why this amount: position sizing from the 1% rule applied to the stop distance]

Position Size: [shares] at [price] = [total cost]

Portfolio Weight: [%] — [is this within concentration limits? any sector overlap to flag?]

## RISKS

For each risk, state what it is, why it matters specifically for this trade, and what would trigger re-evaluation:

- **[Risk 1]:** [what could go wrong] — [early warning sign to watch for]
- **[Risk 2]:** [what could go wrong] — [early warning sign to watch for]
- **[Risk 3]:** [what could go wrong] — [early warning sign to watch for]

## NEXT ACTION

[Concrete instruction starting with the evidence: "Because [key finding], the investor should [specific action] by [when/condition]. Watch for [specific trigger] as the first sign the thesis is playing out / breaking down."]
```

When data is missing, add:

```markdown
## DATA QUALITY

- Available: [list what data was used]
- Missing: [list what is absent]
- **Impact On Confidence:** [explain concretely how the missing data could change the recommendation — do not just say "lower confidence"]
```

## Order Execution Rule

Do not place an order immediately. Always ask:

```text
Bạn có xác nhận đặt lệnh này không?
```

Only after the user explicitly confirms a buy using "Xác nhận mua", "Đồng ý mua", "Đặt lệnh", or an equally clear instruction, call `place_buy_order()`.

For sell, cancel, or modify actions, use the same explicit confirmation standard before calling broker tools.

## After-Trade Monitor

After a buy:
- Monitor price.
- Monitor news.
- Monitor foreign flow.
- Monitor market regime.

Send an immediate alert via notification MCP tools when:
- Stop loss is hit.
- News shock occurs.
- Market crash or sharp regime deterioration occurs.
