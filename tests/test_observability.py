"""
Tests for Module 02 — Observability primitives.

Spec: specs/modules/02_observability_primitives.md § 15 (Test targets).
Gate to Module 03: all tests green, sample log output matches § 14 format.

Each test below corresponds to one invariant. Keep them tight — prefer a
single assertion per test. Use `capsys` to capture log output; parse as JSON
and assert on fields.

Fixture pattern: most tests need a clean run context. Use the `active_run`
fixture below which sets up + tears down around the test.
"""

import asyncio
import json
from datetime import UTC, datetime

import pytest
from pydantic import BaseModel

from models import AgentName, SourceType, Verdict
from observability import (
    AgentMetrics,
    ApiCallRecord,
    ChunkMetric,
    RunMetrics,
    calculate_cost,
    clear_run_context,
    get_current_metrics,
    get_run_id,
    log_event,
    record_api_call,
    set_current_metrics,
    set_run_context,
    should_log_chunk,
    time_phase,
)


# ─────────────────────────────────────────────────────────────────────────────
# Fixtures
# ─────────────────────────────────────────────────────────────────────────────


@pytest.fixture
def active_run():
    """Bind a fresh run context for the duration of a test, then clear."""
    metrics = RunMetrics(
        run_id="test_run",
        client_id="test_client",
        company_name="Acme",
        started_at=datetime.now(UTC),
        duration_ms=0,
    )
    set_run_context("test_run", "test_client")
    set_current_metrics(metrics)
    try:
        yield metrics
    finally:
        clear_run_context()


def _parse_log_lines(captured_out: str) -> list[dict]:
    """Parse stdout (one JSON object per line) into a list of dicts."""
    return [json.loads(line) for line in captured_out.strip().splitlines() if line.strip()]


# ─────────────────────────────────────────────────────────────────────────────
# Context propagation
# ─────────────────────────────────────────────────────────────────────────────


def test_run_id_propagates_across_async_gather(active_run):
    """Invariant: contextvars flow across asyncio.gather — every coroutine
    reads the same run_id that was set at the outer scope.

    Why this matters: FastAPI handlers use asyncio.gather to fan out agents.
    If run_id doesn't propagate, every agent's logs land on a different line
    and Grafana can't stitch the run back together.
    """
    async def task():
        return get_run_id()
    
    async def main():
        return await asyncio.gather(task(), task(), task())

    results = asyncio.run(main())
    assert all(r == "test_run" for r in results)


# ─────────────────────────────────────────────────────────────────────────────
# Structured logger
# ─────────────────────────────────────────────────────────────────────────────


def test_log_event_serializes_pydantic_models(capsys, active_run):
    """Invariant: Pydantic BaseModel instances flatten via model_dump()
    and end up as a nested dict in the log envelope.
    """
    record = ApiCallRecord(
        provider="anthropic",
        model="claude-sonnet-4-20250514",
        input_tokens=100,
        output_tokens=50,
        cost_usd=0.001,
        duration_ms=250,
        timestamp=datetime.now(UTC)
    )
    log_event("test_event", payload=record)
    records = _parse_log_lines(capsys.readouterr().out)
    assert records[-1]["payload"]["provider"] == "anthropic"
    assert records[-1]["payload"]["input_tokens"] == 100


def test_log_event_redacts_api_keys(capsys, active_run):
    """Invariant: any denylist key (api_key, authorization, token, etc.) —
    case-insensitive — is replaced by "[REDACTED]" before hitting stdout.

    Why this matters: spec § 6 — credentials must never leak, even via a
    careless kwarg name.
    """
    log_event("test_event", 
              api_key="sk-secret-123", 
              API_KEY="also-secret", 
              nested={"authorization": "Bearer XYZ"})
    out = capsys.readouterr().out

    assert "sk-secret-123" not in out
    assert "also-secret" not in out
    assert "Bearer XYZ" not in out

    assert out.count("[REDACTED]") == 3


def test_log_event_handles_non_serializable_gracefully(capsys, active_run):
    """Invariant: an un-JSON-able value must NOT crash log_event. It's
    stringified (or replaced with "<unserializable>") and logging continues.
    """
    log_event("e", obj=object())
    records = _parse_log_lines(capsys.readouterr().out)
    assert len(records) == 1
    assert records[0]["event"] == "e"



def test_log_event_preserves_explicit_run_identifiers(capsys):
    """Explicit run_id/client_id fields should win over missing context."""
    clear_run_context()

    log_event(
        "test_event",
        run_id="explicit_run",
        client_id="explicit_client",
        payload="ok",
    )

    records = _parse_log_lines(capsys.readouterr().out)
    assert records[-1]["run_id"] == "explicit_run"
    assert records[-1]["client_id"] == "explicit_client"


# ─────────────────────────────────────────────────────────────────────────────
# Timing
# ─────────────────────────────────────────────────────────────────────────────

import time


def test_time_phase_emits_warning_on_budget_exceed(capsys, active_run):
    """Invariant: exceeding budget_ms sets timer.time_budget_exceeded=True,
    emits a "phase_budget_exceeded" warning, but does NOT raise.
    """
    with time_phase("slow_phase", budget_ms=1) as timer:
        time.sleep(0.05)

    records = _parse_log_lines(capsys.readouterr().out)
    assert any(
        r["event"] == "phase_budget_exceeded" and r["level"] == "warning" 
        for r in records
    )
    assert timer.time_budget_exceeded is True
    assert active_run.time_budget_exceeded is True



def test_time_phase_records_duration_on_exception(capsys, active_run):
    """Invariant: an exception inside the with block propagates, but the timer
    still records duration and error_class before re-raising.
    """
    with pytest.raises(ValueError):
        with time_phase("boom") as timer:
            raise ValueError("kaboom")

    assert timer.duration_ms >= 0
    records = _parse_log_lines(capsys.readouterr().out)
    phase_complete = next(
        (r for r in records if r["event"] == "phase_complete"),
        None,
    )
    assert phase_complete is not None
    assert phase_complete["error_class"] == "ValueError"


# ─────────────────────────────────────────────────────────────────────────────
# Cost tracking
# ─────────────────────────────────────────────────────────────────────────────


def test_cost_calculator_known_models():
    """Invariant: calculate_cost applies the COSTS table arithmetic correctly
    for known (provider, model) pairs, and treats tavily as a flat per-search.
    """
    sonnet_cost = calculate_cost(
        "anthropic",
        "claude-sonnet-4-20250514",
        input_tokens=1_000_000,
        output_tokens=1_000_000,
    )
    assert sonnet_cost == pytest.approx(3.00 + 15.00)

    haiku_cost = calculate_cost(
        "anthropic",
        "claude-haiku-4-5",
        input_tokens=1_000_000,
        output_tokens=1_000_000,
    )
    assert haiku_cost == pytest.approx(1.00 + 5.00)

    assert calculate_cost("tavily", None, None, None) == pytest.approx(0.005)


def test_cost_calculator_unknown_model_returns_none():
    """Invariant: unknown provider, unknown model, or missing token counts → None.
    Caller must handle None (ApiCallRecord.cost_usd accepts it).
    """
    assert calculate_cost("openai", "gpt-5", 1000, 1000) is None

    assert calculate_cost("anthropic", "claude-unreleased-v9", 1000, 1000) is None

    assert calculate_cost("anthropic", "claude-sonnet-4-20250514", None, 100) is None


# ─────────────────────────────────────────────────────────────────────────────
# Sampling
# ─────────────────────────────────────────────────────────────────────────────


def test_chunk_sampling_always_logs_flagged():
    """Invariant: injection_flagged=True or confidence<0.5 → should_log_chunk
    returns True 100% of the time. No randomness involved.
    """
    flagged = ChunkMetric(
        run_id="test_run",
        chunk_id="c1",
        source_type=SourceType.WEB_BODY,
        confidence=0.9,
        injection_flagged=True,
    )

    for _ in range(200):
        assert should_log_chunk(flagged) is True

    low_conf = ChunkMetric(
        run_id="test_run",
        chunk_id="c2",
        source_type=SourceType.WEB_BODY,
        confidence=0.3,
        injection_flagged=False,
    )
    for _ in range(200):
        assert should_log_chunk(low_conf) is True
# ─────────────────────────────────────────────────────────────────────────────
# Run metrics accumulation
# ─────────────────────────────────────────────────────────────────────────────


def test_run_metrics_accumulates_phase_timings(active_run):
    """Invariant: time_phase writes each phase's duration into
    current_metrics.phase_timings under the phase_name key.
    """
    with time_phase("ingest"):
        pass

    with time_phase("web_agent"):
        pass

    metrics = get_current_metrics()
    assert "ingest" in metrics.phase_timings
    assert "web_agent" in metrics.phase_timings
    assert all(d >= 0 for d in metrics.phase_timings.values())


def test_time_phase_accumulates_repeated_phase_durations(active_run):
    """Repeated timings for the same phase should accumulate, not overwrite."""
    with time_phase("retryable_phase"):
        pass
    first_total = get_current_metrics().phase_timings["retryable_phase"]

    with time_phase("retryable_phase"):
        pass
    second_total = get_current_metrics().phase_timings["retryable_phase"]

    assert second_total >= first_total


# ─────────────────────────────────────────────────────────────────────────────
# Robustness — the golden rule
# ─────────────────────────────────────────────────────────────────────────────


def test_observability_never_raises_on_logging_failure(monkeypatch, active_run):
    """Invariant (spec § 4, § 7): a bug or failure inside logging must NEVER
    propagate. Even if stdout.write raises, log_event swallows it.

    Why this matters: the whole pipeline depends on this. One bad log call
    should not take down a real run.
    """
    def boom(*args, **kwargs):
        raise RuntimeError("disk full")

    monkeypatch.setattr("sys.stdout.write", boom)
    log_event("test")

    record_api_call(
        provider="unknown",
        model=None,
        input_tokens=None,
        output_tokens=None,
        cost_usd=None,
        duration_ms=0,
    )
