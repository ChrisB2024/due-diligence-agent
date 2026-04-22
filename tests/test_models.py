"""
Tests for Module 01 — Contracts.

Spec: specs/modules/01_contracts_spec.md § 12 (Test targets).
Gate to Module 02: all tests green, imports clean across the codebase.

Each test below corresponds to one invariant. Implement them as you implement
the validators in models.py — TDD-style is encouraged here since the validators
ARE the contract.
"""

import pytest
from pydantic import ValidationError

from models import (
    AgentName,
    AnalyzeRequest,
    Citation,
    DataSource,
    FDDRiskSummary,
    Financials,
    Finding,
    MemoOutput,
    MemoScope,
    Verdict,
)
# ─────────────────────────────────────────────────────────────────────────────
# AnalyzeRequest
# ─────────────────────────────────────────────────────────────────────────────


def test_analyze_request_validates_input_sources():
    """Invariant: at least one of url or document_urls must be provided."""
    with pytest.raises(ValidationError):
        AnalyzeRequest(company_name="Acme")
    AnalyzeRequest(company_name="Acme", url="https://acme.com")
    AnalyzeRequest(company_name="Acme", document_urls=["https://x.com/a.pdf"])


def test_analyze_request_strips_and_rejects_blank_company_name():
    """company_name should be stripped and must not be whitespace-only."""
    request = AnalyzeRequest(company_name="  Acme  ", url="https://acme.com")
    assert request.company_name == "Acme"

    with pytest.raises(ValidationError):
        AnalyzeRequest(company_name="   ", url="https://acme.com")


# ─────────────────────────────────────────────────────────────────────────────
# Finding
# ─────────────────────────────────────────────────────────────────────────────


def test_finding_requires_chunk_ids():
    """Top invariant: no Finding without ≥1 chunk_id."""
    with pytest.raises(ValidationError):
        Finding(
            finding_id="f1",
            category="risk",
            statement="Founder dependency identified",
            chunk_ids=[],
            agent=AgentName.RISK,
            confidence=0.8,
        )
    Finding(
        finding_id="f1",
        category="risk",
        statement="Founder dependency identified",
        chunk_ids=["abc123"],
        agent=AgentName.RISK,
        confidence=0.8,
    )

# ─────────────────────────────────────────────────────────────────────────────
# MemoOutput — score range
# ─────────────────────────────────────────────────────────────────────────────


def _make_memo(**overrides):
    defaults = dict(
        run_id="r1",
        company_name="Acme",
        summary="no markers here",
        financials=Financials(),
        fdd_risk=FDDRiskSummary(),
        risk_flags=[],
        citations=[],
        score=50,
        verdict=Verdict.WATCH,
        confidence=0.8,
        scope=MemoScope(data_sources=[DataSource.PUBLIC_WEB]),
    )

    return MemoOutput(**{**defaults, **overrides})


def test_memo_score_range():
    """score ∈ [0, 100]."""
    with pytest.raises(ValidationError):
        _make_memo(score=-1)

    with pytest.raises(ValidationError):
        _make_memo(score=101)

    _make_memo(score=0)
    _make_memo(score=100)


# ─────────────────────────────────────────────────────────────────────────────
# MemoOutput — verdict ↔ score consistency
# ─────────────────────────────────────────────────────────────────────────────


def test_verdict_matches_score_cross_validator():
    """Spec § 10 — verdict_matches_score model_validator."""

    with pytest.raises(ValidationError):
        _make_memo(score=10, verdict=Verdict.AVOID)

    with pytest.raises(ValidationError):
        _make_memo(score=90, verdict=Verdict.PASS)

    _make_memo(score=50, verdict=Verdict.WATCH)


# ─────────────────────────────────────────────────────────────────────────────
# MemoOutput — citation completeness
# ─────────────────────────────────────────────────────────────────────────────


def _cite(marker: int) -> Citation:
    return Citation(
        marker=marker,
        chunk_id=f"chunk{marker}",
        source_uri="https://x.com",
        source_label="Source",
        excerpt="...",
    )


def test_every_marker_has_citation():
    """Spec § 10 — every_marker_has_citation model_validator.

    Positive case: prose contains [1] [2], citations array has markers 1 and 2 → ok.
    Negative case A: prose contains [3] but no Citation with marker=3 → raises.
    Negative case B: Citation with marker=4 exists but [4] never appears in prose → raises.
    """
    _make_memo(
        summary="Revenue grew [1].",
        risk_flags=["Founder risk [2]."],
        fdd_risk=FDDRiskSummary(quality_of_earnings=["QoE issue [3]."]),
        citations=[_cite(1), _cite(2), _cite(3)],
    )

    with pytest.raises(ValidationError):
        _make_memo(
            summary="Revenue grew [1].",
            risk_flags=["Unsupported risk [2]."],
            fdd_risk=FDDRiskSummary(quality_of_earnings=["QoE issue [3]."]),
            citations=[_cite(1), _cite(3)],
        )

    with pytest.raises(ValidationError):
        _make_memo(
            summary="Revenue grew [1].",
            risk_flags=["Founder risk [2]."],
            fdd_risk=FDDRiskSummary(quality_of_earnings=["QoE issue [3]."]),
            citations=[_cite(1), _cite(2), _cite(3), _cite(4)],
        )


def test_duplicate_citation_markers_raise():
    """Each citation marker should map to exactly one citation entry."""
    with pytest.raises(ValidationError):
        _make_memo(
            summary="Revenue grew [1].",
            citations=[_cite(1), _cite(1)],
        )


# ─────────────────────────────────────────────────────────────────────────────
# MemoOutput — confidence floor forces INSUFFICIENT_DATA
# ─────────────────────────────────────────────────────────────────────────────


def test_confidence_below_threshold_forces_insufficient_data_verdict():
    """confidence < 0.4 ⇒ verdict must be INSUFFICIENT_DATA."""
    with pytest.raises(ValidationError):
        _make_memo(confidence=0.2, verdict=Verdict.WATCH)

    _make_memo(confidence=0.2, verdict=Verdict.INSUFFICIENT_DATA)
