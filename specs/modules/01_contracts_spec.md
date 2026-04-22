# Module 01 — Contracts (`models.py`)

**Skills applied:** Tool & Contract Design (2), System Design (1), Security & Safety (5)
**Dependencies:** None — this module is the foundation
**Build effort:** ~2 hours

---

## 1. Problem

Every module boundary in this system is a contract. If the contracts are vague, every downstream module has to defend against malformed input and agents start guessing at shapes. Tight contracts at the type level turn "did the risk agent return what we expected?" from a runtime question into a compile-time guarantee.

This module defines every data structure that crosses a module boundary. Nothing else gets built until these are locked.

---

## 2. Inputs

None. This is pure type definition.

---

## 3. Outputs

Pydantic models importable by every other module. Three tiers:

- **Public API types** — `AnalyzeRequest`, `MemoOutput` (client contract)
- **Internal pipeline types** — `Chunk`, `Finding`, `IngestionResult`, `AgentOutputs`, `ValidationResult`
- **Persistence types** — `RunRecord`, `StateLog` (Week 3)

---

## 4. State

None. Stateless type definitions.

---

## 5. Invariants (enforced at the type level)

1. `Finding.chunk_ids` must be non-empty (`min_length=1`)
2. `MemoOutput.score` ∈ [0, 100]
3. `MemoOutput.confidence` ∈ [0, 1]
4. `MemoOutput.scope` required — no default
5. `verdict` consistent with `score` (cross-field validator)
6. Every `Citation.marker` > 0
7. `Chunk.content_hash` required (non-tampering proof)
8. `AnalyzeRequest` requires at least one of `url` or `document_urls`

---

## 6. Causality

Models are imported top-down:
```
api layer → MemoOutput, AnalyzeRequest
synthesizer → AgentOutputs, MemoOutput
agents → IngestionResult, Finding, <Agent>Result
validator → AgentOutputs, ValidationResult
ingestion → Chunk, IngestionResult
everyone → SourceType, DataSource, Verdict (enums)
```

---

## 7. Failure modes

| Failure | Handled by |
|---|---|
| Client sends malformed JSON | FastAPI + Pydantic 422 response |
| Agent returns wrong shape | `_parse_response` in each agent — degraded result |
| Score out of range | `field_validator` raises, caught by runner |
| Missing citations in memo | `model_validator` on `MemoOutput`, caught by synthesizer |
| Invalid URL in request | `field_validator` on `AnalyzeRequest` |

---

## 8. Trust boundaries

- `AnalyzeRequest` — **untrusted** (from client), validated at API layer
- `RawDocument` — **untrusted** (from internet), sanitized in ingestion
- `Chunk` — **validated** (post-sanitizer), trusted by agents
- `Finding` — **validated** (schema + chunk_ids required)
- `MemoOutput` — **validated** (full invariant check before return)

---

## 9. Observability hooks

Models include `run_id` fields where relevant so logs can be correlated:
- `IngestionResult.run_id`
- `AgentOutputs.run_id`
- `MemoOutput.run_id`

---

## 10. The type definitions

### Enums

```python
class Verdict(str, Enum):
    PASS = "pass"
    WATCH = "watch"
    AVOID = "avoid"
    INSUFFICIENT_DATA = "insufficient_data"  # confidence < 0.4

class RunStatus(str, Enum):
    PENDING = "pending"
    COMMITTED = "committed"
    REVERTED = "reverted"

class SourceType(str, Enum):
    WEB_BODY = "web_body"
    WEB_NEWS = "web_news"
    PDF_TEXT = "pdf_text"
    PDF_TABLE = "pdf_table"
    FILING = "filing"
    API = "api"

class DataSource(str, Enum):
    PUBLIC_WEB = "public_web"
    SUBMITTED_DOCUMENTS = "submitted_documents"
    PUBLIC_FILINGS = "public_filings"
    FINANCIAL_API = "financial_api"

class AgentName(str, Enum):
    WEB = "web_agent"
    FINANCIAL = "financial_agent"
    RISK = "risk_agent"

class AnalysisDepth(str, Enum):
    QUICK = "quick"       # lighter agent prompts, fewer Tavily queries
    STANDARD = "standard" # default
    DEEP = "deep"         # more queries, deeper context
```

### API-layer types

```python
class AnalyzeRequest(BaseModel):
    company_name: str                        # min_length=1, stripped
    url: HttpUrl | None = None
    document_urls: list[HttpUrl] | None = None
    analysis_depth: AnalysisDepth = AnalysisDepth.STANDARD

    @model_validator(mode="after")
    def must_have_input_source(self) -> Self:
        if not (self.url or self.document_urls):
            raise ValueError("At least one of url or document_urls required")
        return self
```

### Ingestion types

```python
class RawDocument(BaseModel):
    """Raw fetched content, before parsing."""
    source_uri: str
    content: bytes
    content_type: str          # "text/html" | "application/pdf"
    fetched_at: datetime
    fetch_status: int          # HTTP status

class ParsedDocument(BaseModel):
    """Post-parse, pre-sanitize."""
    source_uri: str
    source_type: SourceType
    text: str
    tables: list[dict] = []
    pages: list[str] = []      # per-page text for PDFs
    parse_errors: list[str] = []
    confidence: float          # parse quality

class Chunk(BaseModel):
    """Atomic unit of traceability."""
    chunk_id: str              # sha256(source_uri + offset)[:12]
    text: str                  # sanitized
    source_uri: str
    source_type: SourceType
    page: int | None = None
    offset: int
    content_hash: str          # sha256 of raw text
    confidence: float = 1.0
    injection_flagged: bool = False
    redacted: bool = False

class IngestionResult(BaseModel):
    run_id: str
    company_name: str
    chunks: list[Chunk]
    tables: list[dict]
    metadata: dict
    source_uris: list[str]
    confidence: float
    parse_errors: list[str]
    redacted_chunks_count: int
    ingestion_duration_ms: int
```

### Agent types

```python
class Finding(BaseModel):
    """Every agent output is a list of these."""
    finding_id: str
    category: str
    statement: str
    chunk_ids: list[str] = Field(..., min_length=1)  # REQUIRED
    agent: AgentName
    confidence: float

class WebResult(BaseModel):
    findings: list[Finding]
    raw_context: str
    confidence: float
    duration_ms: int

class FinancialResult(BaseModel):
    findings: list[Finding]
    # Structured numeric fields — still citation-backed via findings
    revenue: str | None = None
    revenue_recurring: str | None = None
    ebitda: str | None = None
    gross_margin: str | None = None
    burn_rate: str | None = None
    cash_runway: str | None = None
    growth_rate: str | None = None
    headcount: str | None = None
    raw_context: str
    confidence: float
    duration_ms: int

class RiskResult(BaseModel):
    """FDD-structured. Each pillar is a list of Findings."""
    findings: list[Finding]                              # flat, all findings
    quality_of_earnings: list[Finding] = []
    working_capital: list[Finding] = []
    assets_liabilities: list[Finding] = []
    cash_flow: list[Finding] = []
    key_drivers: list[Finding] = []
    operational: list[Finding] = []
    raw_context: str
    confidence: float
    duration_ms: int

class AgentOutputs(BaseModel):
    run_id: str
    web: WebResult
    financial: FinancialResult
    risk: RiskResult
```

### Validator types

```python
class AgentValidation(BaseModel):
    agent: AgentName
    passed: bool
    errors: list[str] = []
    warnings: list[str] = []
    adjusted_confidence: float

class ValidationResult(BaseModel):
    passed: bool
    agent_results: list[AgentValidation]
    errors: list[str] = []
    warnings: list[str] = []
    overall_confidence: float
```

### Memo types

```python
class Citation(BaseModel):
    marker: int                # [1], [2] — must be > 0
    chunk_id: str
    source_uri: str
    source_label: str          # human-readable
    excerpt: str               # exact source sentence

class Financials(BaseModel):
    revenue: str | None = None
    revenue_recurring: str | None = None
    revenue_concentration: str | None = None
    ebitda: str | None = None
    gross_margin: str | None = None
    burn_rate: str | None = None
    cash_runway: str | None = None
    growth_rate: str | None = None
    headcount: str | None = None

class FDDRiskSummary(BaseModel):
    quality_of_earnings: list[str] = []   # each string contains [N] markers
    working_capital: list[str] = []
    assets_liabilities: list[str] = []
    cash_flow: list[str] = []
    key_drivers: list[str] = []
    operational: list[str] = []

class MemoScope(BaseModel):
    data_sources: list[DataSource]
    analysis_type: str = "pre-FDD screening"
    limitations: list[str] = [
        "Based on publicly available and submitted data only",
        "No data room or internal financial record access",
        "Does not constitute formal financial due diligence",
        "Findings should be verified by a qualified FDD professional",
    ]
    redacted_chunks_count: int = 0
    time_budget_exceeded: bool = False
    recommended_next_step: str = (
        "If this screening passes, commission a full FDD engagement "
        "with access to audited financials, GL exports, and tax records."
    )

class MemoOutput(BaseModel):
    run_id: str
    company_name: str
    summary: str                   # contains [N] markers
    financials: Financials
    fdd_risk: FDDRiskSummary       # each string contains [N] markers
    risk_flags: list[str]          # flat, also [N]-marked
    citations: list[Citation]      # the lookup table
    score: int                     # 0–100
    verdict: Verdict
    confidence: float
    scope: MemoScope

    @field_validator("score")
    @classmethod
    def score_in_range(cls, v: int) -> int:
        if not 0 <= v <= 100:
            raise ValueError("score must be 0–100")
        return v

    @model_validator(mode="after")
    def verdict_matches_score(self) -> Self:
        if self.confidence < 0.4 and self.verdict != Verdict.INSUFFICIENT_DATA:
            raise ValueError("low confidence requires verdict=insufficient_data")
        if self.score < 30 and self.verdict == Verdict.AVOID:
            raise ValueError("verdict 'avoid' inconsistent with low score")
        if self.score > 70 and self.verdict == Verdict.PASS:
            raise ValueError("verdict 'pass' inconsistent with high score")
        return self

    @model_validator(mode="after")
    def every_marker_has_citation(self) -> Self:
        """Scans all prose fields for [N] markers and verifies each has a Citation."""
        # implementation: regex r'\[(\d+)\]' across summary + fdd_risk + risk_flags
        # verify each N found has a matching Citation.marker
        # verify every Citation.marker appears at least once in prose
        ...
        return self
```

### State log types (Week 3 — define now, implement later)

```python
class RunRecord(BaseModel):
    run_id: str
    company_id: str
    company_name: str
    snapshot: MemoOutput
    status: RunStatus = RunStatus.PENDING
    created_at: datetime
    diff_from_previous: dict | None = None

class ErrorResponse(BaseModel):
    error: str
    error_id: str              # for support lookup
    detail: str | None = None
```

---

## 11. Build order within this module

1. Enums first (no dependencies)
2. `AnalyzeRequest` + `ErrorResponse` (API boundary)
3. `RawDocument` → `ParsedDocument` → `Chunk` → `IngestionResult` (pipeline order)
4. `Finding` (referenced by all agent results)
5. `WebResult` / `FinancialResult` / `RiskResult` / `AgentOutputs`
6. `AgentValidation` / `ValidationResult`
7. `Citation` / `Financials` / `FDDRiskSummary` / `MemoScope`
8. `MemoOutput` with cross-field validators
9. `RunRecord` (stub, for Week 3)
10. Tests for every validator — especially the two on `MemoOutput`

---

## 12. Test targets

Write tests BEFORE moving to Module 02:
- `test_analyze_request_validates_input_sources()`
- `test_finding_requires_chunk_ids()`
- `test_memo_score_range()`
- `test_verdict_matches_score_cross_validator()`
- `test_every_marker_has_citation()` — include positive + negative cases
- `test_confidence_below_threshold_forces_insufficient_data_verdict()`

**Gate to Module 02:** all tests green, imports clean across the codebase.