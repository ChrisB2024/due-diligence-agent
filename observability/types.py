"""
Module 02 — Observability types.

These extend the Module 01 contracts. Pure data classes — no logic here.
Validators and serialization live in the other observability/ files.

Spec: specs/modules/02_observability_primitives.md § 10
"""

from dataclasses import dataclass
from datetime import datetime

from pydantic import BaseModel, Field

from models import AgentName, SourceType, Verdict


class ApiCallRecord(BaseModel):
    """One external API call. Appended to RunMetrics.api_calls by record_api_call()."""
    provider: str
    model: str | None
    input_tokens: int | None
    output_tokens: int | None
    cost_usd: float | None      # None when cost can't be computed (unknown model)
    duration_ms: int
    timestamp: datetime


class RunMetrics(BaseModel):
    """Aggregated per-run metrics. Built up over the run, emitted at run end.

    Populated incrementally:
      - run_id, client_id, company_name, started_at:  set at /analyze entry
      - phase_timings[phase]:                         appended by time_phase()
      - api_calls[]:                                  appended by record_api_call()
      - cost_usd:                                     summed from api_calls
      - verdict/score/confidence/citations/findings:  set after memo build
      - time_budget_exceeded:                         set by time_phase when exceeded
      - error_class:                                  set in /analyze except block
      - duration_ms:                                  set in /analyze finally
    """
    run_id: str
    client_id: str | None
    company_name: str
    started_at: datetime
    duration_ms: int
    verdict: Verdict | None = None
    score: int | None = None
    overall_confidence: float | None = None
    total_findings: int = 0
    total_citations: int = 0
    parse_errors_count: int = 0
    validation_passed: bool = False
    retries_triggered: int = 0
    redacted_chunks_count: int = 0
    time_budget_exceeded: bool = False
    cost_usd: float = 0.0
    api_calls: list[ApiCallRecord] = Field(default_factory=list)
    phase_timings: dict[str, int] = Field(default_factory=dict)
    error_class: str | None = None


class AgentMetrics(BaseModel):
    """Per-agent metrics. Emitted inside each agent after work completes."""
    run_id: str
    agent: AgentName
    duration_ms: int
    findings_count: int
    adjusted_confidence: float
    retry_count: int = 0
    token_usage: int | None = None
    cost_usd: float | None = None
    error_class: str | None = None


class ChunkMetric(BaseModel):
    """Per-chunk metric. Emission gated by sampling.should_log_chunk()."""
    run_id: str
    chunk_id: str
    source_type: SourceType
    confidence: float
    injection_flagged: bool
    used_by_agents: list[AgentName] = Field(default_factory=list)
    referenced_in_memo: bool = False


@dataclass
class PhaseTimer:
    """Yielded by time_phase(). Mutable by design — the context manager updates
    duration_ms and time_budget_exceeded on exit.

    Not a BaseModel: started_at is a monotonic float (never serialized), and
    callers mutate this in a hot path — dataclass avoids per-assignment validation.
    """
    phase_name: str
    started_at: float           # time.monotonic() timestamp
    duration_ms: int = 0
    budget_ms: int | None = None
    time_budget_exceeded: bool = False
