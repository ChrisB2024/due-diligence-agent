# Due Diligence Agent

An agentic pipeline that produces analyst-grade due diligence memos in minutes. Given a company name, URL, or PDF documents, it runs three parallel research agents — web, financial, and risk — aggregates their findings, and returns a structured JSON memo with an executive summary, financial snapshot, risk flags, and a verdict.

Built as an income-generating product and the foundation for Hiclone's finance vertical.

---

## What it does

```
POST /analyze
  { "company_name": "Acme Corp", "url": "https://acme.com", "documents": ["pitch.pdf"] }

→ {
    "summary": "Acme Corp is a B2B SaaS company...",
    "financials": { "revenue": "$2.1M ARR", "margin": "62%", "burn": "$80K/mo" },
    "risk_flags": ["key-person dependency on founder", "no audited financials"],
    "score": 58,
    "verdict": "watch",
    "confidence": 0.74,
    "citations": ["https://acme.com/about", "crunchbase.com/acme"]
  }
```

---

## Architecture

```
Input (URL / PDF / API)
       ↓
Ingestion & parsing layer
  httpx + BeautifulSoup · pdfplumber · yfinance
       ↓
Three parallel research agents (asyncio.gather)
  Web agent      → news, funding, team
  Financial agent → revenue, margins, burn
  Risk agent     → red flags, legal, market
       ↓
Context aggregator
  Merge · deduplicate · confidence rank · token-budget trim
       ↓
Claude API synthesis
  Structured JSON output with strict schema
       ↓
MemoOutput → POST /analyze response
       ↓
State log (Week 3+)
  Run history · diff · commit/revert
```

---

## Tech stack

| Layer | Tool | Why |
|---|---|---|
| API | FastAPI + asyncio | Your existing stack, async-native |
| Validation | Pydantic | Schema enforcement on input and output |
| Web scraping | httpx + BeautifulSoup | Async, lightweight |
| PDF parsing | pdfplumber | Native table extraction |
| Financial data | yfinance + SEC EDGAR | Free, structured, public companies |
| Search grounding | Tavily API | Purpose-built for agent research |
| AI synthesis | Claude API | Structured JSON output, high reliability |
| Storage | SQLAlchemy async + SQLite | MVP — swap to Postgres in production |
| Diff engine | Custom (diff.py) | Enables Hiclone commit/revert pattern |

---

## Folder structure

```
dd_agent/
│
├── main.py                  # FastAPI app entry point
├── config.py                # Env vars via Pydantic BaseSettings
├── models.py                # AnalyzeRequest, MemoOutput schemas
│
├── ingest/
│   ├── scraper.py           # httpx + BeautifulSoup web scraper
│   ├── pdf_parser.py        # pdfplumber text + table extraction
│   ├── normalizer.py        # Merges all sources → IngestionResult
│   └── chunker.py           # Splits text into tagged 800-token chunks
│
├── agents/
│   ├── web_agent.py         # Tavily search: news, funding, team
│   ├── financial_agent.py   # yfinance + table parsing
│   ├── risk_agent.py        # Claude prompt → red flag list
│   └── runner.py            # asyncio.gather wrapping all three
│
├── synthesizer.py           # Aggregates context → Claude call → MemoOutput
├── diff.py                  # Compares runs, detects drift (Week 3)
│
├── db/
│   ├── database.py          # SQLAlchemy async engine + session
│   └── models.py            # ORM: Company, Run, StateLog
│
├── tests/
│   ├── test_ingest.py
│   ├── test_agents.py
│   └── test_synthesizer.py
│
├── .env                     # API keys — never commit
├── .env.example             # Safe template
├── requirements.txt
└── README.md
```

---

## Setup

### 1. Clone and install

```bash
git clone https://github.com/ChrisB2024/due-diligence-agent
cd dd-agent
python -m venv venv && source venv/bin/activate
pip install -r requirements.txt
```

### 2. Configure environment

```bash
cp .env.example .env
```

Edit `.env`:

```
ANTHROPIC_API_KEY=your_key_here
TAVILY_API_KEY=your_key_here
DATABASE_URL=sqlite+aiosqlite:///./dd_agent.db
```

### 3. Run

```bash
uvicorn main:app --reload
```

API is live at `http://localhost:8000`. Docs at `http://localhost:8000/docs`.

---

## Usage

### Analyze a company by URL

```bash
curl -X POST http://localhost:8000/analyze \
  -H "Content-Type: application/json" \
  -d '{"company_name": "Stripe", "url": "https://stripe.com"}'
```

### Analyze with a PDF document

```bash
curl -X POST http://localhost:8000/analyze \
  -H "Content-Type: application/json" \
  -d '{"company_name": "Acme Corp", "documents": ["/path/to/pitch.pdf"]}'
```

### Response fields

| Field | Type | Description |
|---|---|---|
| `summary` | string | 2–3 sentence executive summary |
| `financials` | dict | Revenue, margin, burn, headcount |
| `risk_flags` | list[str] | Identified risk signals |
| `score` | int (0–100) | Risk score — higher = riskier |
| `verdict` | enum | `pass` / `watch` / `avoid` |
| `confidence` | float | Parse quality signal (0–1) |
| `citations` | list[str] | Sources used in analysis |

---

## The state log pattern (Week 3+)

Every run persists a versioned snapshot to the state log. Future runs on the same company diff against the last committed state — detecting drift, flagging anomalies, and reverting bad runs. This is the Hiclone commit/revert pattern applied to financial data.

```
Run 1 (Jan 1)  →  committed   score: 42, verdict: watch
Run 2 (Feb 1)  →  committed   score: 67, verdict: avoid  ← drift detected, alerted
Run 3 (Mar 1)  →  reverted    score: 91, revenue: $0     ← anomaly, rolled back
```

Enables the monitoring subscription product: weekly automated runs with change alerts delivered to clients.

---

## Monetization

| Tier | Model | Price |
|---|---|---|
| One-time report | Done-for-you, per run | $300–2000 |
| Monitoring | Weekly automated runs, diff alerts | $200–500/mo |
| API access | Hiclone B2B tier, per-call | Usage-based |

**Important framing:** Position as AI-assisted analyst acceleration, not certified due diligence. Always include confidence scores and citations so clients can verify.

---

## Roadmap

- [x] Week 1 — Core pipeline: ingestion, agents, synthesis, memo output
- [ ] Week 2 — First client: sample outputs, outreach, first paid run
- [ ] Week 3 — State log, diff engine, monitoring subscription
- [ ] Week 4+ — Lightweight UI, auth, Hiclone API integration

---

## Dependencies

```
fastapi
uvicorn
httpx
beautifulsoup4
pdfplumber
yfinance
anthropic
tavily-python
sqlalchemy[asyncio]
aiosqlite
pydantic-settings
python-dotenv
pytest
pytest-asyncio
```

---

## Framing note

This agent produces research-quality first-pass memos, not legally certified due diligence. Outputs should be reviewed by a qualified professional before investment decisions. Confidence scores and citations are included in every response to support verification.