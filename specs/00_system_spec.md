# DD Agent — System-Level Specification (Pass 1)

**Audience:** Angel investors / VCs doing pre-investment screening
**Deployment:** Hosted API on Railway/Fly
**Top invariant:** Every claim in the memo is traceable to a source chunk
**Mode:** Synchronous, 60s hard cap
**Injection defense:** Balanced — redact suspicious chunks, flag in scope

---

## 1. The full data flow

```
Client (VC)
  ↓  POST /analyze (API key auth, rate-limited)
AnalyzeRequest { company_name, url?, document_urls[]?, analysis_depth }
  ↓
IngestionPipeline (time budget: 15s)
  ├─ Fetcher      → RawDocument[]         (HTTP + document URL fetch)
  ├─ Parser       → ParsedDocument[]      (HTML strip, PDF extract, OCR fallback)
  ├─ Sanitizer    → SanitizedDocument[]   (injection detection + redaction)
  ├─ Chunker      → Chunk[] with stable chunk_id
  └─ Ranker       → Chunks ranked per-agent for context relevance
  ↓
IngestionResult
  ↓
Parallel agents (time budget: 25s, asyncio.gather)
  ├─ WebAgent       → WebResult     (Findings, each with chunk_ids[])
  ├─ FinancialAgent → FinancialResult
  └─ RiskAgent      → RiskResult    (FDD-structured)
  ↓
ValidationGate (rule-based, ~10ms)
  ↓ (confidence adjusted, never raises)
ContextAggregator (token-budget trim, preserves chunk_id provenance)
  ↓
Synthesizer (time budget: 15s)
  Claude structured output call
  prompt enforces [N] markers + citations array
  ↓
CitationResolver (time budget: 5s)
  maps chunk_ids → human-readable Citation objects
  validates every [N] has matching citation
  ↓
MemoOutput (inline markers + structured citations array)
  ↓
PersistRun → StateLog (async, doesn't block response)
  ↓
Response to client
```

**Time budget total: 60s hard cap**
- Ingestion: 15s
- Agents (parallel): 25s
- Synthesis: 15s
- Citation resolution: 5s

---

## 2. Global contracts (the types that cross module boundaries)

### Chunk — the atom of traceability

```python
chunk_id: str              # stable: sha256(source_uri + offset)[:12]
text: str                  # sanitized content
source_uri: str            # URL or document URL
source_type: SourceType    # web_body | web_news | pdf_text | pdf_table | filing | api
page: int | None
offset: int                # character position in source
content_hash: str          # sha256 of raw text — proves non-tampering
confidence: float          # parse quality (0–1)
injection_flagged: bool    # sanitizer marked this chunk
redacted: bool             # sanitizer redacted content
```

### Finding — the atom of every agent output

```python
finding_id: str
category: str              # FDD pillar or agent category
statement: str             # the observation sentence
chunk_ids: list[str]       # REQUIRED — no finding without sources
agent: str                 # which agent produced it
confidence: float
```

### Citation — the atom of the memo

```python
marker: int                # 1, 2, 3 — matches [N] in memo prose
chunk_id: str              # back-reference
source_uri: str
source_label: str          # human-readable: "Acme press release, p.2"
excerpt: str               # the exact source sentence
```

### MemoScope — always present

```python
data_sources: list[DataSource]
analysis_type: str = "pre-FDD screening"
limitations: list[str]
redacted_chunks_count: int # transparency on injection defense
time_budget_exceeded: bool # did any phase time out
recommended_next_step: str
```

---

## 3. Global invariants

1. **Traceability (top):** No `Finding` without ≥1 `chunk_id`. No memo claim without a `[N]` marker backed by a `Citation`.
2. **Integrity:** Every `chunk_id` has `source_uri` and `content_hash`.
3. **Scope:** `MemoOutput.scope` is always populated.
4. **Injection safety:** No flagged content reaches agents; no flagged content reaches synthesizer.
5. **Confidence monotonicity:** Confidence can decrease downstream, never increase. A memo's confidence ≤ min(all agent confidences).
6. **Verdict coherence:** `verdict` must be consistent with `score` (cross-field validator).
7. **Reliability:** Every external call has a timeout and retry policy.
8. **Observability:** Every run has a `run_id` logged across all layers.
9. **Time budget:** No phase exceeds its budget — timeout before hang.
10. **Citation completeness:** Every `[N]` in prose has a matching `Citation`; every `Citation` is referenced.

---

## 4. Failure taxonomy

| Class | Examples | Policy |
|---|---|---|
| Transient | Timeout, rate limit, 503 | Retry w/ backoff, then degrade |
| Data quality | Empty scrape, corrupt PDF | Degrade confidence, log gap in scope |
| Validation | Malformed JSON, empty output | Retry once, then degraded default |
| Injection | Suspicious pattern in source | Redact chunk, flag in scope, continue |
| Time budget | Phase exceeds budget | Use partial results, flag in scope |
| Fatal | Invalid API key, invariant violation | 5xx with error_id — never bad memo |

**Rule:** Degrade by default. Fail only on invariant violations or auth failures.

---

## 5. Observability

### Run-level (one per /analyze)
```
run_id, client_id, company_name, duration_ms, verdict, score,
overall_confidence, total_findings, total_citations,
parse_errors_count, validation_passed, retries_triggered,
redacted_chunks_count, time_budget_exceeded, cost_usd
```

### Agent-level (three per run)
```
run_id, agent, duration_ms, findings_count, adjusted_confidence,
retry_count, token_usage, error_class | None
```

### Chunk-level (sampled)
```
run_id, chunk_id, source_type, confidence, injection_flagged,
used_by_agents[], referenced_in_memo: bool
```

---

## 6. Build order

1. Contracts (`models.py`)
2. Observability primitives (`logging.py`)
3. Ingestion pipeline (fetcher → parser → sanitizer → chunker → ranker)
4. Validator
5. Web agent
6. Financial agent
7. Risk agent
8. Context aggregator
9. Synthesizer
10. Citation resolver
11. API layer (FastAPI + auth + rate limit)
12. State log (Week 3)
13. Diff engine (Week 3)