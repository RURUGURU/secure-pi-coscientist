from __future__ import annotations

import json
from dataclasses import asdict, is_dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


def _jsonable(value: Any) -> Any:
    if is_dataclass(value):
        return asdict(value)
    if isinstance(value, Path):
        return str(value)
    return value


def append_trace(trace_path: str | Path, event_type: str, payload: Any) -> None:
    """Append one auditable JSONL event.

    Raises:
        OSError: If the trace file cannot be written.
    """

    path = Path(trace_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    event = {
        "time_utc": datetime.now(timezone.utc).isoformat(),
        "event_type": event_type,
        "payload": _jsonable(payload),
    }
    with path.open("a", encoding="utf-8") as f:
        f.write(json.dumps(event, ensure_ascii=False, sort_keys=True) + "\n")


def read_trace(trace_path: str | Path) -> list[dict[str, Any]]:
    """Read JSONL trace events."""

    path = Path(trace_path)
    if not path.exists():
        return []
    events: list[dict[str, Any]] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.strip():
            parsed = json.loads(line)
            if isinstance(parsed, dict):
                events.append(parsed)
    return events
