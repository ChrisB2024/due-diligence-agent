"""
Module 02 — Structured JSON logger.

One line of JSON per event to stdout. Railway / Grafana ingest this.

Golden rule (spec § 4, § 7): **this module must never raise.**
A bug in logging must not break a real run. Every log call is wrapped in
try/except; on failure, fall back to a minimal record or drop silently.

Spec: specs/modules/02_observability_primitives.md § 9, § 11, § 14
"""

import json
import sys
from datetime import UTC, datetime
from enum import Enum
from typing import Any
from uuid import UUID

from pydantic import BaseModel

from observability.context import get_client_id, get_run_id

# Any dict key matching (case-insensitive) is redacted before logging.
# Spec § 6: client-supplied data is trusted (already validated), but
# credentials must never leak — even if accidentally passed as a kwarg.
DENYLIST_KEYS: set[str] = {
    "api_key",
    "authorization",
    "token",
    "secret",
    "password",
    "anthropic_api_key",
    "tavily_api_key",
}


def safe_serialize(obj: Any) -> Any:
    """Recursively convert obj into something json.dumps can handle.

    Rules (spec § 11):
      - dict: recurse into values. If key.lower() is in DENYLIST_KEYS, replace
        the value with "[REDACTED]" (do NOT recurse into redacted values).
      - list / tuple: recurse element-wise, return a list.
      - datetime, UUID, Enum: str(obj).
      - pydantic BaseModel: recurse on obj.model_dump().
      - anything else: try json.dumps(obj); if that fails, fall back to str(obj).

    Must not raise. If something truly un-serializable slips through, return
    "<unserializable>" rather than propagating.
    """
    try:
        # Pydantic models -> dump to dict, then recurse
        if isinstance(obj, BaseModel):
            return safe_serialize(obj.model_dump())
        # Dict: recurse values, redact denylisted keys (case-insensitive)
        if isinstance(obj, dict):
            result = {}
            for k, v in obj.items():
                key_str = str(k)
                if key_str.lower() in DENYLIST_KEYS:
                    result[key_str] = "[REDACTED]"
                else:
                    result[key_str] = safe_serialize(v)
            return result
        
        # List/tuple: recurse element-wise, always return a list
        if isinstance(obj, (list, tuple)):
            return [safe_serialize(item) for item in obj]
        
        # Unwrap Enum to its value
        if isinstance(obj, Enum):
            return safe_serialize(obj.value)
        
        # Primitives json already handles
        if obj is None or isinstance(obj, (str, int, float, bool)):
            return obj
        
        # Unknown type: probe with json.dumps, fall back to str()
        try:
            json.dumps(obj)
            return obj
        except (TypeError, ValueError):
            return str(obj)
    except Exception:
        # Absolute last-resort guard
        return "<unserializable>"


def log_event(event: str, level: str = "info", **fields: Any) -> None:
    """Emit one structured JSON log line to stdout.

    Envelope (spec § 14):
      {
        "timestamp": ISO-8601 UTC with 'Z' suffix,
        "level":     level,
        "event":     event,
        "run_id":    from context (get_run_id() — "unscoped" if unset),
        "client_id": from context (may be None),
        ...fields (after safe_serialize)
      }

    Never raises. If serialization or stdout write fails, swallow the error
    so observability bugs don't break a real pipeline run.
    """
    try:
        serialized_fields = safe_serialize(fields)
        envelope = {
            "timestamp": datetime.now(UTC).isoformat().replace("+00:00", "Z"),
            "level": level,
            "event": event,
            "run_id": serialized_fields.get("run_id", get_run_id()),
            "client_id": serialized_fields.get("client_id", get_client_id()),
            **serialized_fields,
        }
        sys.stdout.write(json.dumps(envelope) + "\n")
        sys.stdout.flush()
    except Exception:
        pass
