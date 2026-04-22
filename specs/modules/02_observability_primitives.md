# Module 02 — Observability Primitives (`observability/`)

**Skills applied:** Evaluation & Observability (6), Reliability Engineering (4), System Design (1)
**Dependencies:** Module 01 (contracts) — uses `AgentName`, `run_id` field
**Build effort:** ~3 hours
**Built BEFORE agents** — so every module wires logging from line one, not as an afterthought.

---

## 1. Problem

"Vibes don't scale. Metrics do."

When a memo comes back wrong in production, the question is never "what did the prompt say?" It's "what happened in this specific run?" Without structured logging, tracing a bad memo means re-running the whole pipeline manually and hoping the bug reproduces. With structured logging, you query one run_id and see every decision the system made.

This module provides:
- A `run_id` generator and propagator
- A structured logger that emits JSON lines
- Three log emitters: run-level, agent-level, chunk-level (sampled)
- A timing context manager for budget enforcement
- A cost tracker for API calls
- A simple metrics aggregator

This is NOT a full observability stack (no Datadog, no Prometheus). It's the primitives — designed so you can pipe logs to any destination later (stdout for Railway, file for local, ELK/Datadog for production) without changing the call sites.

---

## 2. Inputs

- `run_id` propagated through every async call (via Python `contextvars`)
- Log events from every module
- API call metadata (provider, tokens, duration)

---

## 3. Outputs

- Structured JSON logs to stdout (Railway picks these up automatically)
- A `RunMetrics` object accumulated per-run, attached to `MemoOutput.scope` debug field
- Timing reports per phase

---

## 4. State

**Per-process state** (lives in `contextvars`):
- Current `run_id`
- Current `client_id` (set by API auth layer)
- Accumulating `RunMetrics` for the active run

**Why contextvars and not threading.local:** asyncio context, multiple concurrent runs in flight, each needs its own context.

---

## 5. Invariants

1. Every log line has `run_id` (or `run_id: "unscoped"` for boot/shutdown)
2. Every log line has `timestamp` in ISO8601 UTC
3. Every log line has `level` and `event_name`
4. Run-level metrics are emitted exactly once per `/analyze` call
5. Agent-level metrics are emitted exactly once per agent run
6. No PII in logs (company_name is fine; no client API keys, no raw document content)
7. Log lines are valid JSON — never break on serialization
8. Cost tracking is deterministic: same input → same recorded cost

---

## 6. Causality

```
API layer
  → set_run_context(run_id=uuid4(), client_id=...)
  → log_event("run_started")
  → ... pipeline runs, every module logs ...
  → log_run_metrics(RunMetrics)
  → clear_run_context()
```

The context is set once at the API entry, propagates through every async call automatically, cleared in a `finally` block.

---

## 7. Failure modes

| Failure | Handling |
|---|---|
| `run_id` not set when log called | Use `"unscoped"` — never raise |
| Log destination unreachable (stdout closed) | Silently drop — never break the pipeline |
| Non-serializable object in log payload | `str()` it — never raise |
| Cost data unavailable from API response | Log `cost_usd: null` |
| Timer context manager exits via exception | Still emit timing event with `error: true` |

**Rule:** Observability code never raises. A logging bug must never break a real run.

---

## 8. Trust boundaries

- All log output is **trusted internally** — written by our code only
- Client-supplied data (`company_name`, `url`) is logged as-is — already validated by Pydantic at API layer
- API keys, tokens, and credentials NEVER logged — explicit denylist in serializer

---

## 9. Observability hooks (this module IS the hook)

This module is the foundation other modules call. It exposes:

```python
# Context management
set_run_context(run_id: str, client_id: str | None) -> None
clear_run_context() -> None
get_run_id() -> str  # returns "unscoped" if not set
get_client_id() -> str | None

# Event logging
log_event(event_name: str, level: str = "info", **fields) -> None

# Structured metrics emission
log_run_metrics(metrics: RunMetrics) -> None
log_agent_metrics(metrics: AgentMetrics) -> None
log_chunk_metric(metrics: ChunkMetric) -> None  # sampled internally

# Timing
@contextmanager
def time_phase(phase_name: str, budget_ms: int | None = None) -> PhaseTimer
# Yields a PhaseTimer; on exit, emits timing event.
# If budget_ms exceeded, sets time_budget_exceeded=True on PhaseTimer
# and logs warning (does NOT raise)

# Cost tracking
record_api_call(
    provider: str,        # "anthropic" | "tavily" | "openai"
    model: str | None,
    input_tokens: int | None,
    output_tokens: int | None,
    cost_usd: float | None,
    duration_ms: int,
) -> None

# Run accumulator (thread-safe via contextvars)
get_current_metrics() -> RunMetrics
```

---

## 10. The type definitions

These extend the contracts from Module 01 — define them in `observability/types.py`:

```python
class RunMetrics(BaseModel):
    """Aggregated per-run metrics. Emitted at run end."""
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
    api_calls: list[ApiCallRecord] = []
    phase_timings: dict[str, int] = {}  # phase_name → ms
    error_class: str | None = None

class AgentMetrics(BaseModel):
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
    """Sampled — not every chunk gets logged."""
    run_id: str
    chunk_id: str
    source_type: SourceType
    confidence: float
    injection_flagged: bool
    used_by_agents: list[AgentName] = []
    referenced_in_memo: bool = False

class ApiCallRecord(BaseModel):
    provider: str
    model: str | None
    input_tokens: int | None
    output_tokens: int | None
    cost_usd: float | None
    duration_ms: int
    timestamp: datetime

class PhaseTimer:
    """Yielded by time_phase context manager."""
    phase_name: str
    started_at: float
    duration_ms: int = 0
    budget_ms: int | None = None
    time_budget_exceeded: bool = False
```

---

## 11. The implementation outline

Folder structure:

```
observability/
  __init__.py        # re-exports public API
  types.py           # RunMetrics, AgentMetrics, ChunkMetric, etc.
  context.py         # contextvars + set/get/clear functions
  logger.py          # log_event, JSON serializer, denylist
  metrics.py         # log_run_metrics, log_agent_metrics, accumulator
  timing.py          # time_phase context manager
  cost.py            # record_api_call, cost calculation per model
  sampling.py        # decides which chunk metrics to emit
```

### Key implementation details

**Context propagation** (`context.py`):
```python
import contextvars

_run_id: contextvars.ContextVar[str] = contextvars.ContextVar("run_id", default="unscoped")
_client_id: contextvars.ContextVar[str | None] = contextvars.ContextVar("client_id", default=None)
_current_metrics: contextvars.ContextVar[RunMetrics | None] = contextvars.ContextVar("metrics", default=None)
```

asyncio automatically propagates contextvars across `await`, `gather`, and `create_task`. No threading needed.

**JSON serializer with denylist** (`logger.py`):
```python
DENYLIST_KEYS = {"api_key", "authorization", "token", "secret", "password",
                 "anthropic_api_key", "tavily_api_key"}

def safe_serialize(obj):
    if isinstance(obj, dict):
        return {k: ("[REDACTED]" if k.lower() in DENYLIST_KEYS else safe_serialize(v))
                for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [safe_serialize(x) for x in obj]
    if isinstance(obj, (datetime, UUID, Enum)):
        return str(obj)
    if isinstance(obj, BaseModel):
        return safe_serialize(obj.model_dump())
    try:
        json.dumps(obj)
        return obj
    except (TypeError, ValueError):
        return str(obj)
```

**Timer with budget** (`timing.py`):
```python
@contextmanager
def time_phase(phase_name: str, budget_ms: int | None = None):
    timer = PhaseTimer(phase_name=phase_name, started_at=time.monotonic(), budget_ms=budget_ms)
    error_class = None
    try:
        yield timer
    except Exception as e:
        error_class = type(e).__name__
        raise
    finally:
        timer.duration_ms = int((time.monotonic() - timer.started_at) * 1000)
        if budget_ms and timer.duration_ms > budget_ms:
            timer.time_budget_exceeded = True
            log_event("phase_budget_exceeded", level="warning",
                      phase=phase_name, duration_ms=timer.duration_ms, budget_ms=budget_ms)
        log_event("phase_complete", phase=phase_name,
                  duration_ms=timer.duration_ms, error_class=error_class)
        # Accumulate into RunMetrics
        metrics = get_current_metrics()
        if metrics:
            metrics.phase_timings[phase_name] = timer.duration_ms
            if timer.time_budget_exceeded:
                metrics.time_budget_exceeded = True
```

**Cost calculator** (`cost.py`):
```python
# Costs per 1M tokens (USD) — keep updated
COSTS = {
    "anthropic": {
        "claude-sonnet-4-20250514": {"input": 3.00, "output": 15.00},
        "claude-haiku-4-5":         {"input": 1.00, "output": 5.00},
    },
    "tavily": {"per_search": 0.005},  # flat per call
}

def calculate_cost(provider, model, input_tokens, output_tokens) -> float | None:
    if provider == "tavily":
        return COSTS["tavily"]["per_search"]
    pricing = COSTS.get(provider, {}).get(model)
    if not pricing or input_tokens is None or output_tokens is None:
        return None
    return (input_tokens / 1_000_000) * pricing["input"] + \
           (output_tokens / 1_000_000) * pricing["output"]
```

**Chunk sampling** (`sampling.py`):
```python
# Don't emit every chunk — could be 50+ per run
# Emit:
#   - All chunks with injection_flagged=True
#   - All chunks with confidence < 0.5
#   - Random 10% of remaining chunks
def should_log_chunk(chunk: ChunkMetric) -> bool:
    if chunk.injection_flagged or chunk.confidence < 0.5:
        return True
    return random.random() < 0.10
```

---

## 12. The integration pattern (what every module looks like)

This is what an agent looks like once observability is wired in:

```python
from observability import (
    time_phase, log_event, get_run_id,
    record_api_call, AgentMetrics, log_agent_metrics,
)

async def web_agent(ingestion: IngestionResult) -> WebResult:
    run_id = get_run_id()
    log_event("agent_started", agent="web_agent", chunk_count=len(ingestion.chunks))

    with time_phase("web_agent", budget_ms=15_000) as timer:
        try:
            # ... actual work ...
            response = await client.messages.create(...)
            record_api_call(
                provider="anthropic",
                model=settings.claude_model,
                input_tokens=response.usage.input_tokens,
                output_tokens=response.usage.output_tokens,
                cost_usd=calculate_cost(...),
                duration_ms=timer.duration_ms,
            )
            result = parse_response(response)

            log_agent_metrics(AgentMetrics(
                run_id=run_id,
                agent=AgentName.WEB,
                duration_ms=timer.duration_ms,
                findings_count=len(result.findings),
                adjusted_confidence=result.confidence,
                token_usage=response.usage.input_tokens + response.usage.output_tokens,
            ))
            return result

        except Exception as e:
            log_event("agent_failed", level="error",
                      agent="web_agent", error_class=type(e).__name__, error=str(e))
            raise
```

Every module follows this exact shape: `time_phase` wraps the work, `record_api_call` after each external call, `log_event` for state changes, structured metrics emission at the end.

---

## 13. The API layer integration

```python
@app.post("/analyze")
async def analyze(request: AnalyzeRequest, client: AuthedClient = Depends(auth)):
    run_id = str(uuid4())
    set_run_context(run_id=run_id, client_id=client.id)

    metrics = RunMetrics(
        run_id=run_id, client_id=client.id,
        company_name=request.company_name,
        started_at=datetime.now(UTC),
        duration_ms=0,  # filled in finally
    )
    set_current_metrics(metrics)

    log_event("run_started", company=request.company_name, depth=request.analysis_depth)

    try:
        with time_phase("total_run", budget_ms=60_000):
            # ... full pipeline ...
            memo = await pipeline.run(request)
        metrics.verdict = memo.verdict
        metrics.score = memo.score
        metrics.overall_confidence = memo.confidence
        metrics.total_citations = len(memo.citations)
        return memo

    except Exception as e:
        metrics.error_class = type(e).__name__
        log_event("run_failed", level="error", error=str(e))
        raise

    finally:
        metrics.duration_ms = int((time.monotonic() - start) * 1000)
        log_run_metrics(metrics)
        clear_run_context()
```

---

## 14. Sample log output

What you'll actually see in Railway logs:

```json
{"timestamp": "2026-04-21T14:32:01.123Z", "level": "info", "event": "run_started",
 "run_id": "a3f8c2b1", "client_id": "vc_acme", "company": "Stripe", "depth": "standard"}

{"timestamp": "2026-04-21T14:32:01.456Z", "level": "info", "event": "phase_complete",
 "run_id": "a3f8c2b1", "phase": "ingestion", "duration_ms": 8234, "error_class": null}

{"timestamp": "2026-04-21T14:32:23.789Z", "level": "warning", "event": "phase_budget_exceeded",
 "run_id": "a3f8c2b1", "phase": "web_agent", "duration_ms": 16100, "budget_ms": 15000}

{"timestamp": "2026-04-21T14:32:45.012Z", "level": "info", "event": "agent_metrics",
 "run_id": "a3f8c2b1", "agent": "risk_agent", "duration_ms": 11200,
 "findings_count": 7, "adjusted_confidence": 0.78, "token_usage": 4521}

{"timestamp": "2026-04-21T14:32:55.345Z", "level": "info", "event": "run_metrics",
 "run_id": "a3f8c2b1", "duration_ms": 54222, "verdict": "watch", "score": 47,
 "overall_confidence": 0.71, "total_findings": 18, "total_citations": 18,
 "validation_passed": true, "redacted_chunks_count": 1, "cost_usd": 0.073}
```

That last line is what you query when a client emails "memo for Stripe looks weird." `grep run_id=a3f8c2b1` and you see the entire decision tree.

---

## 15. Test targets

Write before moving to Module 03:

- `test_run_id_propagates_across_async_gather()`
- `test_log_event_serializes_pydantic_models()`
- `test_log_event_redacts_api_keys()`
- `test_log_event_handles_non_serializable_gracefully()`
- `test_time_phase_emits_warning_on_budget_exceed()`
- `test_time_phase_records_duration_on_exception()`
- `test_cost_calculator_known_models()`
- `test_cost_calculator_unknown_model_returns_none()`
- `test_chunk_sampling_always_logs_flagged()`
- `test_run_metrics_accumulates_phase_timings()`
- `test_observability_never_raises_on_logging_failure()`

**Gate to Module 03:** all tests green, sample log output matches the format above when running a stub pipeline.

---

## 16. What this enables for later modules

- Module 03 (ingestion) can wrap each phase with `time_phase` and the budget enforcement is automatic
- Module 04 (validator) emits validation metrics that flow into `RunMetrics`
- Modules 05-07 (agents) use the integration pattern from section 12 — copy-paste shape
- Module 09 (synthesizer) records Claude API costs automatically
- Module 11 (API layer) wraps everything in `set_run_context` / `clear_run_context`
- Module 12 (state log) consumes `RunMetrics` for diff detection — already structured

The observability spec is also the **contract for future debugging**. When you onboard a teammate or come back to this code in 3 months, the log format is the documentation.