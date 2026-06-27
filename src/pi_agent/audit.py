"""Private, PHI-safe operational audit log.

Records WHO / WHAT / WHEN / RESULT for governance review (HIPAA-style
§164.312(b)) at the PC1/PC2 security decision points: goal lifecycle, approvals,
worker dispatch outcomes, and auth/release denials.

Design constraints:
- **Opt-in**: writes only when ``PI_AGENT_AUDIT_LOG`` points at a file path.
  When unset (default, demo/tests) every call is a no-op, so behavior is
  unchanged until an operator enables auditing in production.
- **Private**: this log never crosses to PC1 public output. It is an operational
  record on the machine that made the decision.
- **PHI-safe by construction**: only operational fields (ids, command names,
  decisions, status codes, client IP) should be passed. Values are coerced to
  ``str``/``int``/``bool`` and truncated; payloads/tokens/paths/PHI must not be
  passed by callers.
- **Never breaks the request path**: any logging error is swallowed.
"""

from __future__ import annotations

import json
import os
import threading
import time
from pathlib import Path
from typing import Any

_AUDIT_LOCK = threading.Lock()

_MAX_FIELDS = 24
_MAX_KEY_LEN = 48
_MAX_VALUE_LEN = 256


def audit_log_path() -> Path | None:
    raw = os.environ.get("PI_AGENT_AUDIT_LOG", "").strip()
    return Path(raw) if raw else None


def _coerce(value: Any) -> Any:
    if value is None or isinstance(value, bool) or isinstance(value, int):
        return value
    if isinstance(value, float):
        return value
    return str(value)[:_MAX_VALUE_LEN]


def audit(event: str, **fields: Any) -> None:
    """Append one audit record. No-op unless ``PI_AGENT_AUDIT_LOG`` is set."""

    path = audit_log_path()
    if path is None:
        return
    record: dict[str, Any] = {"ts_unix": time.time(), "event": str(event)[:_MAX_KEY_LEN]}
    for index, (key, value) in enumerate(fields.items()):
        if index >= _MAX_FIELDS:
            break
        record[str(key)[:_MAX_KEY_LEN]] = _coerce(value)
    line = json.dumps(record, ensure_ascii=False, sort_keys=True)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with _AUDIT_LOCK, path.open("a", encoding="utf-8") as handle:
            handle.write(line + "\n")
            handle.flush()
            os.fsync(handle.fileno())
    except OSError:
        # Auditing must never break the request path.
        return
