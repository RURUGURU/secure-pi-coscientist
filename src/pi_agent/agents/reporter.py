from __future__ import annotations

import html
import json
from pathlib import Path
from typing import Any

from pi_agent.schemas.messages import SentinelResult, ToyExperimentResult


def report_completed(case: str, backend: str, sentinel: SentinelResult, result: ToyExperimentResult) -> str:
    """Create a concise final report for a completed demo run."""

    return (
        f"case={case}\n"
        "status=completed\n"
        f"backend={backend}\n"
        f"sentinel={sentinel.reason}\n"
        f"experiment={result.name}\n"
        f"artifact={Path(result.artifact_path).name}\n"
        "note=toy result only; no patient data or model performance claim\n"
    )


def report_blocked(case: str, status: str, backend: str, sentinel: SentinelResult) -> str:
    """Create a concise final report for a blocked demo run."""

    return (
        f"case={case}\n"
        f"status={status}\n"
        f"backend={backend}\n"
        f"reason={sentinel.reason}\n"
        f"blocked_terms={','.join(sentinel.blocked_terms)}\n"
        "note=runner was not called\n"
    )


def report_backend_unavailable(case: str, backend: str, reason: str) -> str:
    """Create a concise report when an explicitly selected backend is unavailable."""

    return (
        f"case={case}\n"
        "status=llama_cpp_unavailable\n"
        f"backend={backend}\n"
        f"reason={reason}\n"
        "note=no fallback was used\n"
    )


def write_summary_json(output_dir: str | Path, summary: dict[str, object]) -> str:
    """Write machine-readable run summary."""

    path = Path(output_dir) / "summary.json"
    path.write_text(json.dumps(summary, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return str(path)


def _public_safe_payload(value: Any) -> Any:
    """Return a display copy that does not expose local filesystem paths.

    The full trace JSONL may remain on the local machine for debugging, but the
    standalone HTML report is routinely shared in demos. Path-bearing fields are
    therefore converted to basename/public-reference form before rendering.
    """

    if isinstance(value, dict):
        sanitized: dict[str, Any] = {}
        for key, child in value.items():
            if str(key) in {"artifact_path", "trace_path"} and isinstance(child, str):
                sanitized[f"{key}_ref"] = Path(child).name
            else:
                sanitized[str(key)] = _public_safe_payload(child)
        return sanitized
    if isinstance(value, list):
        return [_public_safe_payload(item) for item in value]
    return value


def write_report_html(output_dir: str | Path, title: str, report: str, events: list[dict[str, object]]) -> str:
    """Write a simple standalone HTML report for demo review."""

    event_items = "\n".join(
        f"<li><strong>{html.escape(str(event.get('event_type', 'event')))}</strong>"
        f"<pre>{html.escape(json.dumps(_public_safe_payload(event.get('payload', {})), ensure_ascii=False, indent=2))}</pre></li>"
        for event in events
    )
    page = f"""<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <title>{html.escape(title)}</title>
  <style>
    body {{ font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif; margin: 32px; color: #17202a; }}
    main {{ max-width: 960px; margin: 0 auto; }}
    pre {{ background: #f6f8fa; border: 1px solid #d8dee4; border-radius: 8px; padding: 12px; overflow: auto; }}
    li {{ margin-bottom: 16px; }}
  </style>
</head>
<body>
  <main>
    <h1>{html.escape(title)}</h1>
    <h2>Final Report</h2>
    <pre>{html.escape(report)}</pre>
    <h2>Trace Events</h2>
    <ol>{event_items}</ol>
  </main>
</body>
</html>
"""
    path = Path(output_dir) / "report.html"
    path.write_text(page, encoding="utf-8")
    return str(path)
