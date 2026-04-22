"""
Module 01 — Contracts.

Every type that crosses a module boundary lives here. Nothing else gets
built until these are locked and tested.

Spec: specs/modules/01_contracts_spec.md
System invariants: specs/00_system_spec.md § 3

Build order (from spec § 11):
  1. Enums
  2. AnalyzeRequest + ErrorResponse
  3. RawDocument → ParsedDocument → Chunk → IngestionResult
  4. Finding
  5. WebResult / FinancialResult / RiskResult / AgentOutputs
  6. AgentValidation / ValidationResult
  7. Citation / Financials / FDDRiskSummary / MemoScope
  8. MemoOutput (with cross-field validators — the hard part)
  9. RunRecord (stub for Week 3)
"""

import re
from datetime import datetime
from enum import Enum
from typing import Self

from pydantic import BaseModel, Field, HttpUrl, field_validator, model_validator


# ─────────────────────────────────────────────────────────────────────────────
# 1. Enums  (spec § 10 — Enums)
# ─────────────────────────────────────────────────────────────────────────────
# These are filled in because they're verbatim from the spec — no decisions to make.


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
    QUICK = "quick"
    STANDARD = "standard"
    DEEP = "deep"


# ─────────────────────────────────────────────────────────────────────────────
# 2. API-layer types  (spec § 10 — API-layer types)
# ─────────────────────────────────────────────────────────────────────────────


class AnalyzeRequest(BaseModel):
    """Untrusted client input. Validated at the API boundary.

    Invariant 8 (spec § 5): at least one of `url` or `document_urls` required.
    """
    company_name: str = Field(..., min_length=1)
    url: HttpUrl | None = None
    document_urls: list[HttpUrl] | None = None
    analysis_depth: AnalysisDepth = AnalysisDepth.STANDARD

    @field_validator("company_name")
    @classmethod
    def strip_company_name(cls, value: str) -> str:
        stripped = value.strip()
        if not stripped:
            raise ValueError("company_name must not be empty")
        return stripped

    @model_validator(mode="after")
    def must_have_input_source(self) -> Self:
        if not (self.url or self.document_urls):
            raise ValueError("At least one of url or document_urls required")
        return self


class ErrorResponse(BaseModel):
    """Returned on any 4xx / 5xx. error_id is for support lookup."""
    error: str
    error_id: str
    detail: str | None = None


# ─────────────────────────────────────────────────────────────────────────────
# 3. Ingestion types  (spec § 10 — Ingestion types)
# ─────────────────────────────────────────────────────────────────────────────


class RawDocument(BaseModel):
    """Raw fetched bytes, before parsing. Untrusted (came from the internet)."""
    source_uri: str
    content: bytes
    content_type: str           # "text/html" | "application/pdf"
    fetched_at: datetime
    fetch_status: int           # HTTP status


class ParsedDocument(BaseModel):
    """Post-parse, pre-sanitize."""
    source_uri: str
    source_type: SourceType
    text: str
    tables: list[dict] = Field(default_factory=list)
    pages: list[str] = Field(default_factory=list)  # per-page text for PDFs
    parse_errors: list[str] = Field(default_factory=list)
    confidence: float               # parse quality


class Chunk(BaseModel):
    """Atomic unit of traceability. Top invariant: no Finding without ≥1 chunk_id.

    Invariant 2 (system spec § 3): every chunk_id has source_uri and content_hash.
    Invariant 7 (module spec § 5): content_hash required (non-tampering proof).
    """
    chunk_id: str               # sha256(source_uri + offset)[:12]
    text: str                   # sanitized
    source_uri: str
    source_type: SourceType
    page: int | None = None
    offset: int
    content_hash: str           # sha256 of raw text
    confidence: float = 1.0
    injection_flagged: bool = False
    redacted: bool = False


class IngestionResult(BaseModel):
    """What the ingestion pipeline hands to the agent runner."""
    run_id: str
    company_name: str
    chunks: list[Chunk]
    tables: list[dict] = Field(default_factory=list)
    metadata: dict
    source_uris: list[str]
    confidence: float
    parse_errors: list[str] = Field(default_factory=list)
    redacted_chunks_count: int
    ingestion_duration_ms: int


# ─────────────────────────────────────────────────────────────────────────────
# 4. Agent types  (spec § 10 — Agent types)
# ─────────────────────────────────────────────────────────────────────────────


class Finding(BaseModel):
    """Every agent output is a list of Findings.

    Invariant 1 (top): chunk_ids must be non-empty — no finding without sources.
    """
    finding_id: str
    category: str
    statement: str
    chunk_ids: list[str] = Field(..., min_length=1)     # REQUIRED
    agent: AgentName
    confidence: float


class WebResult(BaseModel):
    findings: list[Finding]
    raw_context: str
    confidence: float
    duration_ms: int


class FinancialResult(BaseModel):
    """Structured numeric fields are still citation-backed via `findings`."""
    findings: list[Finding]
    # Structured numeric fields - still citation-backed via findings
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
    """FDD-structured. `findings` is the flat list; per-pillar lists are views."""
    findings: list[Finding]                 # flat, all findings
    quality_of_earnings: list[Finding] = Field(default_factory=list)
    working_capital: list[Finding] = Field(default_factory=list)
    assets_liabilities: list[Finding] = Field(default_factory=list)
    cash_flow: list[Finding] = Field(default_factory=list)
    key_drivers: list[Finding] = Field(default_factory=list)
    operational: list[Finding] = Field(default_factory=list)
    raw_context: str
    confidence: float
    duration_ms: int

class AgentOutputs(BaseModel):
    run_id: str
    web: WebResult
    financial: FinancialResult
    risk: RiskResult


# ─────────────────────────────────────────────────────────────────────────────
# 5. Validator types  (spec § 10 — Validator types)
# ─────────────────────────────────────────────────────────────────────────────


class AgentValidation(BaseModel):
    agent: AgentName
    passed: bool
    errors: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    adjusted_confidence: float


class ValidationResult(BaseModel):
    passed: bool
    agent_results: list[AgentValidation]
    errors: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    overall_confidence: float

# ─────────────────────────────────────────────────────────────────────────────
# 6. Memo types  (spec § 10 — Memo types)
# ─────────────────────────────────────────────────────────────────────────────


class Citation(BaseModel):
    """The lookup-table entry for a [N] marker in the memo prose.

    Invariant 6 (module spec § 5): every Citation.marker > 0.
    """
    marker: int = Field(..., gt=0)
    chunk_id: str
    source_uri: str
    source_label: str       # human-readable
    excerpt: str            # exact source sentence


class Financials(BaseModel):
    """All optional. Each populated field's claim should be backed by a Citation
    via the corresponding Finding."""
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
    """Each string in each list contains [N] markers resolved by MemoOutput.citations."""
    quality_of_earnings: list[str] = Field(default_factory=list)
    working_capital: list[str] = Field(default_factory=list)
    assets_liabilities: list[str] = Field(default_factory=list)
    cash_flow: list[str] = Field(default_factory=list)
    key_drivers: list[str] = Field(default_factory=list)
    operational: list[str] = Field(default_factory=list)

class MemoScope(BaseModel):
    """Always present on MemoOutput (system invariant 3)."""
    data_sources: list[DataSource]
    analysis_type: str = "pre-FDD screening"
    limitations: list[str] = Field(
        default_factory=lambda: [
            "Based on publicly available and submitted data only",
            "No data room or internal financial record access",
            "Does not constitute formal financial due diligence",
            "Findings should be verified by a qualified FDD professional",
        ]
    )
    redacted_chunks_count: int = 0
    time_budget_exceeded: bool = False
    recommended_next_step: str = (
        "If this screening passes, commission a full FDD engagement "
        "with access to audited financials, GL exports, and tax records."
    )


class MemoOutput(BaseModel):
    """The thing that goes back to the client. The contract everything else exists to satisfy.

    Invariants enforced here:
      - score ∈ [0, 100]                          (field_validator)
      - confidence ∈ [0, 1]                       (Field constraint)
      - verdict consistent with score             (model_validator)
      - confidence < 0.4 ⇒ verdict=INSUFFICIENT_DATA  (model_validator)
      - every [N] in prose has a Citation, every Citation is referenced  (model_validator)
    """
    run_id: str
    company_name: str
    summary: str                # contains [N] markers
    financials: Financials
    fdd_risk: FDDRiskSummary    # each string contains [N] markers
    risk_flags: list[str]       # flat, also [N]-marked
    citations: list[Citation]   # the lookup table
    score: int
    verdict: Verdict
    confidence: float = Field(..., ge=0.0, le=1.0)
    scope: MemoScope

    @field_validator("score")
    @classmethod
    def score_in_range(cls, v: int) -> int:
        if not 0 <= v <= 100:
            raise ValueError("score must be 0-100")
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
        marker_pattern = re.compile(r"\[(\d+)\]")

        prose_sections = [self.summary, *self.risk_flags]
        prose_sections.extend(self.fdd_risk.quality_of_earnings)
        prose_sections.extend(self.fdd_risk.working_capital)
        prose_sections.extend(self.fdd_risk.assets_liabilities)
        prose_sections.extend(self.fdd_risk.cash_flow)
        prose_sections.extend(self.fdd_risk.key_drivers)
        prose_sections.extend(self.fdd_risk.operational)

        referenced_markers: set[int] = set()
        for section in prose_sections:
            referenced_markers.update(int(match) for match in marker_pattern.findall(section))

        citation_marker_values = [citation.marker for citation in self.citations]
        duplicate_citations = sorted(
            {
                marker
                for marker in citation_marker_values
                if citation_marker_values.count(marker) > 1
            }
        )
        citation_markers = set(citation_marker_values)

        missing_citations = sorted(referenced_markers - citation_markers)
        orphan_citations = sorted(citation_markers - referenced_markers)

        errors: list[str] = []
        if duplicate_citations:
            errors.append(
                "duplicate citation markers: "
                + ", ".join(f"[{marker}]" for marker in duplicate_citations)
            )
        if missing_citations:
            errors.append(
                "missing citations for markers: "
                + ", ".join(f"[{marker}]" for marker in missing_citations)
            )
        if orphan_citations:
            errors.append(
                "unreferenced citations for markers: "
                + ", ".join(f"[{marker}]" for marker in orphan_citations)
            )
        if errors:
            raise ValueError("; ".join(errors))

        return self



# ─────────────────────────────────────────────────────────────────────────────
# 7. State log types  (Week 3 — define now, implement later)
# ─────────────────────────────────────────────────────────────────────────────


class RunRecord(BaseModel):
    run_id: str
    company_id: str
    company_name: str
    snapshot: MemoOutput
    status: RunStatus = RunStatus.PENDING
    created_at: datetime
    diff_from_previous: dict | None = None
