"""
Module 02 — Structured metrics emission.

Three thin wrappers that turn RunMetrics / AgentMetrics / ChunkMetric into
one `log_event(...)` line each. The actual serialization work lives in
logger.safe_serialize — these functions just pick the shape.

Golden rule (spec § 4, § 7): **must never raise.** log_event already
self-guards, so these functions don't need extra try/except around the
emission itself. Anything else that could explode (attribute access on a
weird input, sampling import) should be wrapped.

Event names (spec § 14) — these are Grafana query primitives:
  - "run_metrics"    (one per run, emitted at /analyze finally)
  - "agent_metrics"  (one per agent, emitted inside each agent)
  - "chunk_metric"   (one per *sampled* chunk — see should_log_chunk)

Spec: specs/modules/02_observability_primitives.md § 9, § 11, § 14
"""

from observability.logger import log_event
from observability.sampling import should_log_chunk
from observability.types import AgentMetrics, ChunkMetric, RunMetrics

def log_run_metrics(metrics: RunMetrics) -> None:
    """Emit one "run_metrics" event summarizing the entire run.

    Shape (spec § 14 sample output): flatten RunMetrics top-level scalars +
    verdict/score/confidence into the envelope. DO NOT flatten phase_timings
    or api_calls — they explode the log line. If you need per-phase detail,
    that's what the "phase_complete" events are for (see timing.py).

    Fields to include (at minimum):
      run_id, client_id, company_name, duration_ms,
      verdict, score, overall_confidence,
      total_findings, total_citations, parse_errors_count,
      validation_passed, retries_triggered, redacted_chunks_count,
      time_budget_exceeded, cost_usd, error_class.

    Emission: log_event("run_metrics", level="info", **fields).
    """
    log_event(
        "run_metrics",
        level="info",
        run_id=metrics.run_id,
        client_id=metrics.client_id,
        company_name=metrics.company_name,
        duration_ms=metrics.duration_ms,
        verdict=metrics.verdict,
        score=metrics.score,
        overall_confidence=metrics.overall_confidence,
        total_findings=metrics.total_findings,
        total_citations=metrics.total_citations,
        parse_errors_count=metrics.parse_errors_count,
        validation_passed=metrics.validation_passed,
        retries_triggered=metrics.retries_triggered,
        redacted_chunks_count=metrics.redacted_chunks_count,
        time_budget_exceeded=metrics.time_budget_exceeded,
        cost_usd=metrics.cost_usd,
        error_class=metrics.error_class
    )



def log_agent_metrics(metrics: AgentMetrics) -> None:
    """Emit one "agent_metrics" event from inside an agent after it finishes.

    Shape: flat — run_id, agent (enum → str), duration_ms, findings_count,
    adjusted_confidence, retry_count, token_usage, cost_usd, error_class.

    Called by web_agent / risk_agent / financial_agent once they've computed
    their AgentMetrics (see spec § 12 integration pattern).
    """
    log_event(
        "agent_metrics",
        level="info",
        run_id=metrics.run_id,
        agent=metrics.agent,
        duration_ms=metrics.duration_ms,
        findings_count=metrics.findings_count,
        adjusted_confidence=metrics.adjusted_confidence,
        retry_count=metrics.retry_count,
        token_usage=metrics.token_usage,
        cost_usd=metrics.cost_usd,
        error_class=metrics.error_class
    )



def log_chunk_metric(metric: ChunkMetric) -> None:
    """Emit a "chunk_metric" event — **only if sampling says so**.

    Chunk volume is high (hundreds per run). Unfiltered logging would flood
    Grafana and cost money. sampling.should_log_chunk decides:
      - injection_flagged=True       → always log
      - confidence < 0.5             → always log
      - otherwise                    → 10% random sample

    Shape: run_id, chunk_id, source_type (enum → str), confidence,
    injection_flagged, used_by_agents (list of enums), referenced_in_memo.
    """
    if not should_log_chunk(metric):
        return
    log_event(
        "chunk_metric",
        level="info",
        run_id=metric.run_id,
        chunk_id=metric.chunk_id,
        source_type=metric.source_type,
        confidence=metric.confidence,
        injection_flagged=metric.injection_flagged,
        used_by_agents=metric.used_by_agents,
        referenced_in_memo=metric.referenced_in_memo
    )
