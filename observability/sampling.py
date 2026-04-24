"""
Module 02 — Chunk-metric sampling.

Chunk metrics are high-volume (50+ chunks per run). Logging every one floods
Grafana and costs money. This module decides which chunks get emitted as
"chunk_metric" events.

Policy (spec § 11):
  - injection_flagged=True      → always log (security signal)
  - confidence < 0.5            → always log (low-quality signal)
  - otherwise                   → 10% random sample

Pure function. No I/O, no logging, no state. `log_chunk_metric` calls this
before emitting — see metrics.py.

Spec: specs/modules/02_observability_primitives.md § 11
"""

import random

from observability.types import ChunkMetric

# Fraction of "ordinary" (non-flagged, non-low-confidence) chunks to log.
# If you change this, update the spec § 11 policy note — it's the contract
# operators expect when reading Grafana volume.
SAMPLE_RATE: float = 0.10


def should_log_chunk(chunk: ChunkMetric) -> bool:
    """Return True if this chunk's metric event should be emitted.

    Rules (spec § 11):
      1. chunk.injection_flagged            → True
      2. chunk.confidence < 0.5             → True
      3. otherwise                          → random.random() < SAMPLE_RATE

    Pure function. Uses `random.random()` — callers who need deterministic
    behavior (tests) should seed or monkeypatch.
    """
    return chunk.injection_flagged or chunk.confidence < 0.5 or random.random() < SAMPLE_RATE
