from __future__ import annotations

import argparse
import hashlib
import json
import re
from pathlib import Path
from typing import Any


FORBIDDEN_TEXT = re.compile(
    r"(PI_AGENT_WORKER_TOKEN=|Authorization:\s*Bearer|/(Users|home)/[A-Za-z0-9._-]+|patient_id:|MRN:)",
    re.IGNORECASE,
)
README_SCREENSHOTS = (
    "secure-pi-console-overview-short.png",
    "secure-pi-console-mobile-short.png",
    "secure-pi-pc2-readiness-short.png",
    "secure-pi-final-report-short.png",
)


def _read_status_log(path: Path) -> dict[str, str]:
    if not path:
        return {}
    values: dict[str, str] = {}
    if not path.exists():
        return values
    for raw_line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        line = raw_line.strip()
        if not line or "=" not in line:
            continue
        key, value = line.split("=", 1)
        values[key.strip()] = value.strip()
    return values


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _relative_ref(path: Path, root: Path) -> str:
    try:
        return path.resolve().relative_to(root.resolve()).as_posix()
    except ValueError:
        return path.name


def _screenshot_records(screenshot_dir: Path, root: Path) -> list[dict[str, Any]]:
    if not screenshot_dir.exists():
        return []
    records = []
    for filename in README_SCREENSHOTS:
        path = screenshot_dir / filename
        if not path.exists():
            continue
        records.append(
            {
                "artifact_ref": _relative_ref(path, root),
                "sha256": _sha256(path),
                "size_bytes": path.stat().st_size,
            }
        )
    return records


def _assert_manifest_safe(manifest: dict[str, Any]) -> None:
    serialized = json.dumps(manifest, ensure_ascii=False, sort_keys=True)
    if FORBIDDEN_TEXT.search(serialized):
        raise ValueError("manifest_contains_private_text")


def main() -> int:
    parser = argparse.ArgumentParser(description="Write a public-safe UI smoke/capture evidence manifest.")
    parser.add_argument("--smoke-log", default="", help="Optional npm run smoke:ui key=value log.")
    parser.add_argument("--capture-log", default="", help="Optional npm run capture:docs key=value log.")
    parser.add_argument("--screenshot-dir", default="docs/assets/screenshots")
    parser.add_argument("--out", default="runs/release/ui_evidence_manifest.json")
    args = parser.parse_args()

    root = Path.cwd()
    smoke_log = _read_status_log(Path(args.smoke_log)) if args.smoke_log else {}
    capture_log = _read_status_log(Path(args.capture_log)) if args.capture_log else {}
    manifest = {
        "schema_version": 1,
        "manifest_type": "ui_smoke_capture",
        "ui_smoke_status": smoke_log.get("ui_smoke", "not_run"),
        "doc_capture_status": capture_log.get("doc_captures", "not_run"),
        "final_report_status": capture_log.get("final_report", smoke_log.get("final_report", "not_observed")),
        "screenshots": _screenshot_records(Path(args.screenshot_dir), root),
        "public_payload_safe": True,
    }
    _assert_manifest_safe(manifest)
    out_path = Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print("ui_evidence_manifest=ok")
    print(f"manifest_out={out_path.name}")
    print(f"screenshot_count={len(manifest['screenshots'])}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
