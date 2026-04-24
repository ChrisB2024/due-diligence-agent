"""
Module 02 — Cost tracking.

Pure-function cost calculation + side-effecting recorder that appends to
the current run's metrics accumulator.

Golden rule (spec § 4, § 7): record_api_call must never raise. A bug here
must not break a real pipeline run.

Spec: specs/modules/02_observability_primitives.md § 9, § 11
"""

from datetime import UTC, datetime

from observability.context import get_current_metrics
from observability.logger import log_event
from observability.types import ApiCallRecord

# Prices per 1M tokens in USD. Keep this table current — stale prices silently
# under- or over-report cost. Tavily is a flat per-search fee.
COSTS: dict[str, dict] = {
    "anthropic": {
        "claude-sonnet-4-20250514": {"input": 3.00, "output": 15.00},
        "claude-haiku-4-5":         {"input": 1.00, "output": 5.00},
    },
    "tavily": {"per_search": 0.005},
}


def calculate_cost(
    provider: str,
    model: str | None,
    input_tokens: int | None,
    output_tokens: int | None,
) -> float | None:
    """Return USD cost for one API call, or None when cost can't be computed.

    Rules (spec § 11):
      - provider == "tavily"  → flat COSTS["tavily"]["per_search"], regardless of tokens.
      - Unknown provider/model, or missing token counts → None (caller stores None
        on the ApiCallRecord; RunMetrics.cost_usd just skips this call).
      - Otherwise: (input_tokens / 1M) * input_price + (output_tokens / 1M) * output_price.

    Pure function — no logging, no side effects.
    """
    if provider == "tavily":
        return COSTS["tavily"]["per_search"]
    pricing = COSTS.get(provider, {}).get(model)
    if pricing is None or input_tokens is None or output_tokens is None:
        return None
    return (input_tokens / 1_000_000) * pricing["input"] + (output_tokens / 1_000_000) * pricing["output"]


def record_api_call(
    provider: str,
    model: str | None,
    input_tokens: int | None,
    output_tokens: int | None,
    cost_usd: float | None,
    duration_ms: int,
) -> None:
    """Append an ApiCallRecord to the current run's metrics and bump cost_usd.

    Called by agents after every external API call. Caller is responsible for
    passing cost_usd (usually from calculate_cost) — this function does NOT
    re-compute it, so pricing stays explicit at the call site.

    Must never raise. If context isn't set or anything else fails, log a
    warning event and return — the pipeline keeps going.
    """
    try:
        record = ApiCallRecord(
            provider=provider,
            model=model,
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            cost_usd=cost_usd,
            duration_ms=duration_ms,
            timestamp=datetime.now(UTC),
        )
        metrics = get_current_metrics()
        metrics.api_calls.append(record)
        if cost_usd is not None:
            metrics.cost_usd += cost_usd
    except Exception as e:
        log_event(
            "record_api_call_failed",
            level="warning",
            error_class=type(e).__name__,
            error=str(e),
        )
