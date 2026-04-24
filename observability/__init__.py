"""
Module 02 — Observability package public API.

This is the only entry point other modules should import from. Everything
re-exported here is part of the stable contract; anything NOT here is
internal and may change.

Usage (spec § 12 integration pattern):
    from observability import (
        time_phase, log_event, get_run_id,
        record_api_call, AgentMetrics, log_agent_metrics,
    )

Spec: specs/modules/02_observability_primitives.md § 9
"""

from observability.context import (
    clear_run_context,
    get_client_id,
    get_current_metrics,
    get_run_id,
    set_current_metrics,
    set_run_context,
)
from observability.cost import calculate_cost, record_api_call
from observability.logger import log_event
from observability.metrics import (
    log_agent_metrics,
    log_chunk_metric,
    log_run_metrics,
)
from observability.sampling import should_log_chunk
from observability.timing import time_phase
from observability.types import (
    AgentMetrics,
    ApiCallRecord,
    ChunkMetric,
    PhaseTimer,
    RunMetrics,
)

__all__ = [
    # context
    "set_run_context",
    "set_current_metrics",
    "clear_run_context",
    "get_run_id",
    "get_client_id",
    "get_current_metrics",
    # logging
    "log_event",
    # metrics emitters
    "log_run_metrics",
    "log_agent_metrics",
    "log_chunk_metric",
    # timing
    "time_phase",
    # cost
    "record_api_call",
    "calculate_cost",
    # sampling
    "should_log_chunk",
    # types
    "RunMetrics",
    "AgentMetrics",
    "ChunkMetric",
    "ApiCallRecord",
    "PhaseTimer",
]
