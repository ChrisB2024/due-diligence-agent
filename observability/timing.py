"""
Module 02 — Phase timing.

One context manager, `time_phase`, wraps a unit of work and records how long
it took — plus whether it exceeded its soft budget. Agents use it per-call;
the API layer uses it for the full run.

Behavior (spec § 11):
  - Exceptions inside the `with` block propagate. time_phase records the
    error_class and duration before the exception re-raises.
  - If the budget is exceeded, it's a *soft* failure: logs a warning,
    marks the timer, but DOES NOT raise. Hard budgets belong elsewhere
    (asyncio.timeout, etc.).
  - The phase's duration is accumulated into the current RunMetrics
    under metrics.phase_timings[phase_name]. If no run context is set
    (e.g. during tests), skip the accumulation silently.

Spec: specs/modules/02_observability_primitives.md § 9, § 11
"""

import time
from collections.abc import Iterator
from contextlib import contextmanager

from observability.context import get_current_metrics
from observability.logger import log_event
from observability.types import PhaseTimer


@contextmanager
def time_phase(
    phase_name: str,
    budget_ms: int | None = None,
) -> Iterator[PhaseTimer]:
    """Time a block of code; yield a PhaseTimer the caller can inspect mid-run.

    Usage:
        with time_phase("web_agent", budget_ms=15_000) as timer:
            ... work ...
            # timer.duration_ms is 0 here — only set on exit.

    On exit:
      1. Set timer.duration_ms from time.monotonic() delta.
      2. If budget_ms given and exceeded, set timer.time_budget_exceeded=True
         and log_event("phase_budget_exceeded", level="warning", ...).
      3. log_event("phase_complete", phase=phase_name, duration_ms=...,
         error_class=... or None).
      4. If a RunMetrics is in context, write duration to
         metrics.phase_timings[phase_name] and propagate time_budget_exceeded.
      5. If an exception was raised inside the block, re-raise it AFTER
         the above — the caller still sees the failure.

    The finally block must never raise. Wrap metrics accumulation in
    try/except so a logging bug can't break a real run.
    """
    timer = PhaseTimer(
        phase_name=phase_name,
        started_at=time.monotonic(),
        budget_ms=budget_ms,
    )
    error_class = None
    try:
        yield timer
    except Exception as e:
        error_class = type(e).__name__
        raise
    finally:
        timer.duration_ms = int((time.monotonic() - timer.started_at) * 1000)
        if budget_ms is not None and timer.duration_ms > budget_ms:
            timer.time_budget_exceeded = True
            log_event("phase_budget_exceeded", level="warning",
                      phase=phase_name,
                      duration_ms=timer.duration_ms,
                      budget_ms=budget_ms)
        log_event("phase_complete",
                  phase=phase_name,
                  duration_ms=timer.duration_ms,
                  error_class=error_class
                  )
        try:
            metrics = get_current_metrics()
            metrics.phase_timings[phase_name] = (
                metrics.phase_timings.get(phase_name, 0) + timer.duration_ms
            )
            if timer.time_budget_exceeded:
                metrics.time_budget_exceeded = True
        except Exception:
            pass
