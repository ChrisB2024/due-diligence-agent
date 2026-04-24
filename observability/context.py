"""
Module 02 — Per-run context propagation.

Uses contextvars (not threading.local) so run_id/client_id flow correctly
across async boundaries inside one FastAPI request. Set once at /analyze
entry, read from anywhere in the call tree, cleared in finally.

Spec: specs/modules/02_observability_primitives.md § 9, § 11
"""

import contextvars

from observability.types import RunMetrics

# ContextVars are module-level singletons. Defaults apply when code reads
# them outside a real request (e.g. unit tests, startup hooks).
_run_id: contextvars.ContextVar[str] = contextvars.ContextVar(
    "run_id", default="unscoped"
)
_client_id: contextvars.ContextVar[str | None] = contextvars.ContextVar(
    "client_id", default=None
)
_current_metrics: contextvars.ContextVar[RunMetrics | None] = contextvars.ContextVar(
    "metrics", default=None
)


def set_run_context(
    run_id: str,
    client_id: str | None,
    metrics: RunMetrics | None = None,
) -> None:
    """Bind run_id/client_id for this run, and optionally attach RunMetrics.

    The spec'd public API is set_run_context(run_id, client_id). metrics stays
    optional here for backward compatibility with existing internal call sites.
    """
    _run_id.set(run_id)
    _client_id.set(client_id)
    _current_metrics.set(metrics)


def set_current_metrics(metrics: RunMetrics) -> None:
    """Attach the RunMetrics accumulator for the active run."""
    _current_metrics.set(metrics)


def clear_run_context() -> None:
    """Reset all context vars to their defaults. Called in /analyze's finally block."""
    _run_id.set("unscoped")
    _client_id.set(None)
    _current_metrics.set(None)


def get_run_id() -> str:
    """Return the current run_id, or "unscoped" if not set."""
    return _run_id.get()


def get_client_id() -> str | None:
    """Return the current client_id, or None if not set."""
    return _client_id.get()


def get_current_metrics() -> RunMetrics:
    """Return the RunMetrics accumulator for this run.

    Raises RuntimeError if called outside a run — callers (record_api_call,
    time_phase) depend on this being set, and a silent None would mask bugs.
    """
    metrics = _current_metrics.get()
    if metrics is None:
        raise RuntimeError("no active run context")
    return metrics
