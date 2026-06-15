# GreenNode AgentBase Skills

A bundle of [SKILL.md](https://www.mintlify.com/blog/skill-md)-compatible skills that drive the full **GreenNode AgentBase** lifecycle — scaffold → configure → code → test → deploy → monitor → teardown — from inside your AI coding tool.

Drop them into **Claude Code**, **Cursor**, **OpenAI Codex**, or any other SKILL.md-aware client and you get slash commands like `/agentbase-wizard`, `/agentbase-deploy`, `/agentbase-monitor`. The skills are plain Markdown + shell — no client-specific runtime — so the **full lifecycle works in every tool that can read SKILL.md and run a shell**.

---

## TL;DR — Install in 30 Seconds

```bash
git clone https://github.com/vngcloud/greennode-agentbase-skills.git

# Pick the install target for your tool (see table below)
#   Claude Code  → ~/.claude/skills        or  <project>/.claude/skills
#   Cursor       → ~/.cursor/skills        or  <project>/.cursor/skills
#   Codex        → ~/.agents/skills        or  <project>/.agents/skills

mkdir -p ~/.claude/skills
cp -r greennode-agentbase-skills/.claude/skills/* ~/.claude/skills/
```

Then restart your tool and type `/agentbase-wizard` (or just say *"build me a Telegram bot"*).

---

## Install Per Tool

All skills live under `.claude/skills/`. They are plain folders with a `SKILL.md` file inside — no build step. Each client auto-discovers them from a known directory.

### 1. Claude Code

The native home for these skills.

```bash
# Global (recommended — available in every project)
mkdir -p ~/.claude/skills
cp -r greennode-agentbase-skills/.claude/skills/* ~/.claude/skills/

# OR project-scoped
mkdir -p <your-project>/.claude/skills
cp -r greennode-agentbase-skills/.claude/skills/* <your-project>/.claude/skills/
```

Launch and use:

```bash
cd <your-project> && claude
> /agentbase-wizard          # slash command
> "deploy my agent"           # or just describe intent — Claude picks the skill
```

> **Tip:** `claude` will auto-load every `SKILL.md` it finds. To verify, run `/help` and look for the skills section.

### 2. Cursor

Cursor's skills support and exact path have evolved across releases — **check your version's docs** for the correct skills directory before installing. Typical layout:

```bash
mkdir -p ~/.cursor/skills
cp -r greennode-agentbase-skills/.claude/skills/* ~/.cursor/skills/
# or project-scoped: <your-project>/.cursor/skills/
```

Open Cursor → Agent chat → type `/` to search skills. Agent mode runs bash / curl, so deploy / monitor / teardown work end-to-end.

### 3. OpenAI Codex

```bash
export OPENAI_API_KEY="..."
cd <your-project> && codex
```

Codex CLI reads SKILL.md-style files; **the exact discovery path depends on your Codex version** (commonly `~/.agents/skills/` or `<project>/.agents/skills/` — check your version's docs). Once discovered, the CLI executes shell + HTTP calls, so the full lifecycle works.

### 4. Other SKILL.md-compatible Clients

Any client that (a) reads SKILL.md frontmatter (`name`, `description`) and (b) can run shell commands will work. Point the client at the `.claude/skills/` directory or copy folders into whatever skills path it expects.

### Compatibility Matrix

The skills are **tool-agnostic** — they're just Markdown procedures plus `bash` / `curl` calls to the GreenNode REST APIs. Every SKILL.md-aware client with shell access can run them end-to-end. Differences below are about **UX**, not capability.

| | Claude Code | Cursor | Codex | Other SKILL.md clients |
|---|:-:|:-:|:-:|:-:|
| Typical skills directory | `.claude/skills/` | `.cursor/skills/` | `.agents/skills/` | client-specific |
| Invocation | `/skill-name` | `/skill-name` (Agent) | natural language / CLI | varies |
| Auto-routing by description | ✅ native | ✅ | ✅ | depends on client |
| Runs shell / HTTP from skills | ✅ | ✅ (Agent mode) | ✅ | requires shell tool |
| Full deploy & monitor pipeline | ✅ | ✅ | ✅ | ✅ if shell available |

> The skills are authored and tuned primarily on Claude Code — that's where routing and prompts are validated. Functionally though, every tool with shell access can run them; Cursor / Codex / other clients just don't have a dedicated test pass yet.

---

## Prerequisites

Before any skill that hits the platform, set GreenNode IAM credentials:

```bash
export GREENNODE_CLIENT_ID="<service-account-client-id>"
export GREENNODE_CLIENT_SECRET="<service-account-secret>"
```

Put them in your shell profile or in a project-local `.env` (never commit it — `.env.example` is the tracked template).

Skills that only read local files (e.g. `agentbase-wizard init`) work without credentials.

---

## Skills Index

| Skill | What it does |
|---|---|
| `/agentbase-wizard` | **Start here.** Guided 9-step lifecycle: scaffold → configure → code → test → deploy → verify. Also handles `init`, `test`, `resume`. |
| `/agentbase` | Platform reference — architecture, services, IAM, "which skill should I use". |
| `/agentbase-identity` | Register agent identities; store API keys / OAuth2 credentials for external services (OpenAI, Google, Slack, …). |
| `/agentbase-llm` | Manage **platform** LLM access — API keys, model catalog, rate limits, OpenAI-compatible endpoint. |
| `/agentbase-memory` | Conversation history, semantic memory, long-term memory stores (LangChain/LangGraph integration). |
| `/agentbase-deploy` | Build & push Docker image, create/update Custom Agent runtimes (PUBLIC/VPC), deploy OpenClaw Telegram/Zalo bots, manage the Container Registry. |
| `/agentbase-monitor` | Runtime logs, endpoint logs, CPU/RAM metrics, unified resource dashboard. |
| `/agentbase-gateway` | Resource Gateway (MCP) CRUD; inbound auth (NONE / IAM / JWT); per-target outbound auth (APIKEY / OAUTH 2LO / 3LO); VPC routes; Policy Group binding. |
| `/agentbase-policy` | Authorization policies — Policy Groups, Policies, and `statement` bodies (effect / principal / actions / resources / condition). Enforced today on the Resource Gateway. |
| `/agentbase-teardown` | Delete **all** resources for a project. Always supports `--dry-run`. |
| `/vietnam-stock-portfolio-decision` | Vietnam equity decision workflow for BUY/HOLD/SELL/WATCHLIST/NO TRADE analysis with market, news, macro, technical, fundamental, portfolio, and risk controls. |

### Vietnam Stock MCP Setup

This repo includes a local offline-first MCP server for `/vietnam-stock-portfolio-decision`.

```bash
cd trade_agent
python3 mcp/vietnam_stock_mcp/server.py --self-test
```

MCP protocol smoke test:

```bash
./scripts/test-vietnam-stock-mcp.py
```

Mock `live_provider` smoke test:

```bash
./scripts/test-vietnam-stock-live-provider.sh
```

This validates the MCP live-provider integration path with `VN_STOCK_PROVIDER=mock_live`. It returns `data_mode=live_provider` and `simulated=true`, but it is not realtime market data.

External HTTP API provider smoke test:

```bash
./scripts/test-vietnam-stock-external-api.sh
```

This starts a separate mock HTTP API, then runs the MCP server with:

```bash
VN_STOCK_PROVIDER=http
VN_STOCK_API_BASE_URL=http://127.0.0.1:8899
```

Vnstock HTTP adapter:

```bash
python3 -m pip install -U vnstock
./scripts/test-vietnam-stock-vnstock-adapter.sh
```

This starts `scripts/vnstock-http-adapter.py`, which calls the `vnstock` Python library and exposes a REST API that matches the MCP HTTP provider contract:

```bash
VN_STOCK_PROVIDER=http
VN_STOCK_API_BASE_URL=http://127.0.0.1:8898
```

Optional adapter environment:

```bash
export VNSTOCK_API_KEY="vnstock_xxx"          # optional, if you registered a vnstock key
export VNSTOCK_SYMBOLS="FPT,VCB,ACB,TCB,MWG" # optional scan universe
export VNSTOCK_SOURCE="KBS"                  # optional vnstock source
export VNSTOCK_CACHE_SECONDS=60              # optional cache to avoid rate-limit pressure
export VN_STOCK_HTTP_TIMEOUT=45              # optional MCP -> adapter timeout
export VN_STOCK_FOREIGN_FLOW_URL="https://your-api/foreign-flow/{symbol}" # optional live foreign flow feed
export VN_STOCK_MACRO_URL="https://your-api/macro"                         # optional live macro feed
export VN_STOCK_PUBLIC_FOREIGN_URLS="https://finance.vietstock.vn/{symbol}/thong-ke-giao-dich.htm" # optional comma-separated public pages
```

The adapter exposes JSON endpoints such as:

```text
GET /symbols
GET /screen?limit=5
GET /market/overview
GET /market/vnindex
GET /market/sector-flow
GET /stocks/{symbol}/quote
GET /stocks/{symbol}/ohlcv?limit=120
GET /stocks/{symbol}/foreign-flow
GET /news/company/{symbol}
GET /news/sentiment/{symbol}
GET /fundamentals/{symbol}
GET /portfolio
```

Some endpoints depend on what the installed `vnstock` version/source supports. If unavailable, the adapter returns `data_mode=unavailable` with a clear note instead of silently falling back to sample data. The free guest tier is rate-limited, so keep `VNSTOCK_SYMBOLS` small for demos or register a `VNSTOCK_API_KEY` for a higher quota.

Liquidity is derived from `close * volume` across `VNSTOCK_SYMBOLS` and compared with the 20-session average. Foreign flow is resolved in this order: `VN_STOCK_FOREIGN_FLOW_URL`, `vnstock` price board foreign buy/sell volume, `vnstock.trades()` if the source exposes foreign columns, public pages from `VN_STOCK_PUBLIC_FOREIGN_URLS`, then a price-board proxy signal, then `mcp/vietnam_stock_mcp/data/foreign_flow.json`. Price board foreign value is estimated as net foreign volume times current price. If foreign buy/sell is unavailable, the proxy uses available market microstructure fields such as trading value, volume, price change, and foreign room. Public pages are best-effort because some sites render data with JavaScript or block scraping. Use a proper API feed for production. Macro context comes from `VN_STOCK_MACRO_URL`, then World Bank public indicators, then `mcp/vietnam_stock_mcp/data/macro_news.json`.

Quick demo:

```bash
./scripts/demo-vietnam-stock.sh
```

By default the demo asks the MCP server to screen local symbols and suggest a candidate automatically.

Browser UI demo:

```bash
./scripts/demo-vietnam-stock-ui.sh
```

Then open `http://127.0.0.1:8765`.

Browser UI demo through MCP HTTP provider:

```bash
./scripts/demo-vietnam-stock-ui-external.sh
```

Then open `http://127.0.0.1:8766`. The UI shows the active provider and the HTTP API URLs called by MCP.

Browser UI demo through vnstock adapter:

```bash
./scripts/demo-vietnam-stock-ui-vnstock.sh
```

Then open `http://127.0.0.1:8768`.

Test AI Stock Analyst with live provider + real model:

```bash
export LLM_API_KEY="your_model_api_key"
# Optional: leave unset to auto-pick from the endpoint /models catalog.
export LLM_MODEL="your-model-id"
./scripts/test-ai-stock-analyst-live.sh FPT "${LLM_MODEL:-}" 8930
```

This starts the vnstock HTTP adapter, builds a live-provider analysis payload, calls the configured model, and prints the AI analyst `summary`, `signals`, and `discipline`. Missing data groups are pruned before the model call.

The AI analyst is not tied to Qwen. If `LLM_MODEL` is unset, the app calls `GET /models` on `LLM_BASE_URL` and auto-selects an available model using `LLM_MODEL_PREFERENCE` (`gemma,qwen,minimax` by default). You can still pin a model by changing `LLM_MODEL`:

```bash
export LLM_MODEL_PREFERENCE="gemma,qwen,minimax"
export LLM_MODEL="your-gemma-model-id"
export LLM_MODEL="your-qwen-model-id"
export LLM_MODEL="your-minimax-model-id"
```

If you see `401 Unauthorized`, the model call reached the endpoint but authentication failed. Check `LLM_API_KEY`, `LLM_BASE_URL`, and whether the selected `LLM_MODEL` is enabled for that key. If you see `404 Not Found`, the configured model ID or `LLM_BASE_URL` path is not found; unset `LLM_MODEL` to let the app auto-pick from `/models`, or set a valid model ID from your catalog.

Continuous market monitor:

```bash
./scripts/monitor-vietnam-stock.sh --once --channels console
./scripts/monitor-vietnam-stock.sh --interval 60 --channels console,telegram
```

By default, the monitor only follows anomalies during configured Vietnam market sessions: `09:00-11:30` and `13:00-14:45`, Monday-Friday, timezone `Asia/Ho_Chi_Minh`. Outside market hours it does not poll anomaly checks continuously; it sends one beginning-of-day investment digest inside the configured window, `08:30-09:00` by default, if the monitor is running.

Useful monitor commands:

```bash
# Normal one-cycle check. Outside market hours this will only send the daily digest when due.
./scripts/monitor-vietnam-stock.sh --once --channels console

# Continuous follow during market hours, plus one beginning-of-day digest outside market hours.
./scripts/monitor-vietnam-stock.sh --interval 60 --channels console,telegram

# Force the beginning-of-day investment digest for demo/testing.
./scripts/monitor-vietnam-stock.sh --once --force-digest --channels console

# Force anomaly polling even outside market hours for debugging.
./scripts/monitor-vietnam-stock.sh --once --ignore-market-hours --channels console
```

The monitor checks market regime, price jumps, poll-to-poll price changes, volume spikes, negative sentiment, and position stop loss/take profit when the market is open. It writes alerts to `mcp/vietnam_stock_mcp/data/monitor_alerts.jsonl` and notification logs to `notifications.jsonl`.

To monitor through a real HTTP provider:

```bash
VN_STOCK_PROVIDER=http \
VN_STOCK_API_BASE_URL=http://127.0.0.1:8898 \
./scripts/monitor-vietnam-stock.sh --interval 60 --channels console,telegram
```

For real Telegram alerts, set:

```bash
export TELEGRAM_BOT_TOKEN="<bot-token>"
export TELEGRAM_CHAT_ID="<chat-id>"
```

Optional arguments:

```bash
./scripts/demo-vietnam-stock.sh FPT "500 triệu" "1%"
./scripts/demo-vietnam-stock-ui.sh 8766
./scripts/demo-vietnam-stock-ui-external.sh 8767 8898
```

Claude-compatible clients can load the project MCP config from `.mcp.json`:

```json
{
  "mcpServers": {
    "vietnam-stock": {
      "command": "python3",
      "args": ["mcp/vietnam_stock_mcp/server.py"],
      "env": {
        "VN_STOCK_DATA_DIR": "mcp/vietnam_stock_mcp/data"
      }
    }
  }
}
```

The server exposes market, news, fundamental, portfolio, risk, paper broker, and notification tools. It starts with offline sample data, so real trading decisions still require replacing the sample files or adding live provider adapters.

### Lifecycle Map

```
┌────────────────────────────────────────────────────────┐
│ GET STARTED                                            │
│   /agentbase-wizard ────── guided A → Z                │
│   /agentbase ───────────── platform reference          │
├────────────────────────────────────────────────────────┤
│ BUILD & CONFIGURE                                      │
│   /agentbase-wizard init ── scaffold project           │
│   /agentbase-llm ────────── platform LLM access        │
│   /agentbase-identity ───── identities & external auth │
│   /agentbase-memory ─────── memory stores              │
├────────────────────────────────────────────────────────┤
│ TEST & DEPLOY                                          │
│   /agentbase-wizard test ── validate / local / docker  │
│   /agentbase-deploy ─────── build, push, deploy        │
├────────────────────────────────────────────────────────┤
│ OPERATE                                                │
│   /agentbase-monitor ────── logs, metrics, dashboard   │
│   /agentbase-gateway ────── Resource Gateway (MCP)     │
│   /agentbase-policy ─────── access policies            │
├────────────────────────────────────────────────────────┤
│ ADVANCED                                               │
│   /agentbase-deploy cr ──── Container Registry         │
│   /agentbase-teardown ───── delete everything          │
└────────────────────────────────────────────────────────┘
```

### Common Subcommands

```text
/agentbase-wizard   [init <name> [--langchain|--langgraph] | test [validate|local|docker|preflight] | resume | step-N | reset]
/agentbase-identity identity <create|list|get|update|delete>          [name]
                    auth     <apikey|delegated|oauth2> <create|list|get|update|delete|retrieve> [name]
/agentbase-llm      <api-keys|models> <create|list|get|update|delete|enable|disable|rate-limit> [name-or-uuid]
/agentbase-memory   memory  <create|list|get|delete> [id]
                    events  <list|create|delete>
                    records <browse|search|generate-from-session|generate-from-content|insert|delete>
/agentbase-deploy   Custom Agent: build → push → deploy, runtime CRUD, scale, versions
                    OpenClaw:     create|list|start|stop|switch-version (Telegram/Zalo templates)
                    Container Registry: repo info, credentials, images, artifacts
/agentbase-monitor  <runtime-logs|endpoint-logs|metrics|dashboard> [runtime-id] [endpoint-id]
/agentbase-gateway  <create|list|get|update|delete|routes|repair|flavors> [gateway-name]
/agentbase-policy   <group|policy> <create|list|get|update|delete> [group-id-or-name] [policy-id-or-name]
/agentbase-teardown <project-name> [--dry-run]
```

> These skills are driven by natural language — the syntax above is a quick reference, not a strict CLI. Tell the model what you want and it picks the right operation.

---

## End-to-End Example — Build a Chatbot

```bash
/agentbase-wizard init my-chatbot --langgraph   # scaffold
/agentbase-llm api-keys create my-chatbot-key   # platform LLM key
/agentbase-memory create                         # optional memory store
/agentbase-wizard test local                     # smoke test locally
/agentbase-deploy deploy                         # build → push → deploy
/agentbase-monitor runtime-logs <runtime-id>     # watch it run
```

Or, first time, just:

```text
/agentbase-wizard
```

…and follow the prompts.

---

## Troubleshooting

| Symptom | Fix |
|---|---|
| Skill doesn't appear | Confirm the file is at `<skills-dir>/<skill-name>/SKILL.md` with valid `name` + `description` frontmatter, then restart the tool. |
| `401 Unauthorized` | `GREENNODE_CLIENT_ID` / `GREENNODE_CLIENT_SECRET` missing, expired, or service account lacks IAM policies. |
| `OOMKilled` during deploy | Pick a larger flavor — ask `/agentbase-deploy` to list eligible flavors and resize the runtime. |
| Want to resume a half-finished session | State persists in `.agentbase-state.json` — run `/agentbase-wizard resume`. |
| Different skill behavior across tools | Tightest validator wins (typically Claude Desktop). Re-read the SKILL.md frontmatter; description length / characters may need trimming. |

---

## Repo Layout

```
greennode-agentbase-skills/
├── .mcp.json                   # local MCP config for vietnam-stock tools
├── .claude/skills/             # <-- the skills you install
│   ├── agentbase/              # platform reference
│   ├── agentbase-wizard/       # guided full-lifecycle wizard
│   ├── agentbase-deploy/       # build, push, deploy + Container Registry + OpenClaw
│   ├── agentbase-identity/     # agent identities & outbound auth
│   ├── agentbase-llm/          # platform LLM API keys & models
│   ├── agentbase-memory/       # conversation + semantic memory
│   ├── agentbase-monitor/      # logs, metrics, dashboard
│   ├── agentbase-gateway/      # Resource Gateway (MCP)
│   ├── agentbase-policy/       # authorization policies
│   └── agentbase-teardown/     # delete all resources
├── vietnam-stock-portfolio-decision/ # VN stock skill source
├── mcp/vietnam_stock_mcp/      # local offline-first VN stock MCP server
├── scripts/test-vietnam-stock-mcp.py # stdio MCP protocol smoke test
├── scripts/test-vietnam-stock-live-provider.sh # mock live_provider test
├── scripts/test-vietnam-stock-external-api.sh # HTTP external API provider test
├── scripts/test-vietnam-stock-vnstock-adapter.sh # vnstock adapter provider test
├── scripts/mock-external-stock-api.py # mock HTTP API for provider testing
├── scripts/vnstock-http-adapter.py # HTTP adapter wrapping the vnstock Python library
├── scripts/monitor-vietnam-stock.py # continuous anomaly monitor
├── scripts/monitor-vietnam-stock.sh # monitor wrapper
├── scripts/demo-vietnam-stock.sh # one-command local demo
├── scripts/demo-vietnam-stock-ui.sh # browser UI demo
├── scripts/demo-vietnam-stock-ui-external.sh # browser UI via HTTP provider
├── scripts/demo-vietnam-stock-ui-vnstock.sh # browser UI via vnstock adapter
├── web/                         # static browser UI
└── README.md
```

Each skill folder contains a `SKILL.md` (the contract read by the AI tool) and any helper `scripts/` or `references/` it needs.
The Vietnam stock skill keeps its source at the repo root. To auto-discover it as a Claude skill, copy or symlink it into `.claude/skills/` when needed.

---

## Contributing & Extending

- Each skill is just a folder with a `SKILL.md` file — copy an existing one as a template.
- Frontmatter (`name`, `description`) is a public contract — renaming breaks downstream tools. Update `README.md` cross-references when you rename.
- Skill descriptions must satisfy the **tightest** client validator (typically Claude Desktop's character limit). Verify before committing.
- Test the skill end-to-end in Claude Code (or your target client) before opening a PR — descriptions drive auto-routing, so a small wording change can shift which skill is picked.

---

## Important Notes

1. **Verify IAM credentials first** — the majority of platform errors are missing `GREENNODE_CLIENT_ID` / `GREENNODE_CLIENT_SECRET` or insufficient policies.
2. **Validate before deploy** — `/agentbase-wizard test validate`.
3. **Always `--dry-run` teardown** before the real delete.
4. **Never commit `.env`** — only `.env.example` is tracked.
5. **First time? Use `/agentbase-wizard`** — it covers the full 9-step path.
