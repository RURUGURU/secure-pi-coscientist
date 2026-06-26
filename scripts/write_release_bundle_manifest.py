from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from pathlib import Path
from typing import Any

from evidence_common import evidence_freshness_status
from pi_agent_go_no_go import _validate_reboot_recovery_evidence
from validate_direct_ip_evidence import _load_evidence as _load_direct_ip_evidence
from validate_direct_ip_evidence import _validate_evidence as _validate_direct_ip_evidence
from validate_pc2_readiness_evidence import _load_evidence as _load_pc2_evidence
from validate_pc2_readiness_evidence import _validate_evidence as _validate_pc2_evidence


FORBIDDEN_TEXT = re.compile(
    r"(PI_AGENT_WORKER_TOKEN=|Authorization:\s*Bearer|/(Users|home)/[A-Za-z0-9._-]+|patient_id:|MRN:)",
    re.IGNORECASE,
)
APPROVED_ARTIFACT_ROOTS = ("runs", "docs/assets/screenshots")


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


def _assert_approved_artifact_path(path: Path, root: Path) -> None:
    try:
        relative = path.resolve().relative_to(root.resolve()).as_posix()
    except ValueError as exc:
        raise ValueError("release_artifact_outside_workspace") from exc
    if not any(relative == approved or relative.startswith(f"{approved}/") for approved in APPROVED_ARTIFACT_ROOTS):
        raise ValueError("release_artifact_unapproved_location")


def _file_record(label: str, path_text: str, root: Path) -> dict[str, Any]:
    path = Path(path_text)
    if not path.exists() or not path.is_file():
        raise ValueError(f"missing_release_artifact:{label}")
    _assert_approved_artifact_path(path, root)
    return {
        "label": label,
        "artifact_ref": _relative_ref(path, root),
        "sha256": _sha256(path),
        "size_bytes": path.stat().st_size,
    }


def _assert_manifest_safe(manifest: dict[str, Any]) -> None:
    serialized = json.dumps(manifest, ensure_ascii=False, sort_keys=True)
    if FORBIDDEN_TEXT.search(serialized):
        raise ValueError("manifest_contains_private_text")


def _load_json(path_text: str, root: Path) -> dict[str, Any]:
    path = Path(path_text)
    _assert_approved_artifact_path(path, root)
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ValueError("release_artifact_invalid_json") from exc
    if not isinstance(payload, dict):
        raise ValueError("release_artifact_invalid_json")
    return payload


def _validate_ui_manifest(path_text: str, root: Path) -> None:
    payload = _load_json(path_text, root)
    if payload.get("schema_version") != 1 or payload.get("manifest_type") != "ui_smoke_capture":
        raise ValueError("ui_manifest_invalid_schema")
    if payload.get("public_payload_safe") is not True:
        raise ValueError("ui_manifest_unsafe")
    if payload.get("ui_smoke_status") != "ok":
        raise ValueError("ui_smoke_not_ok")
    if payload.get("doc_capture_status") != "ok":
        raise ValueError("ui_capture_not_ok")
    if payload.get("final_report_status") != "ok":
        raise ValueError("ui_final_report_not_ok")
    screenshots = payload.get("screenshots")
    if not isinstance(screenshots, list) or not screenshots:
        raise ValueError("ui_screenshots_missing")


def _load_validated_pc2(path_text: str, *, require_source_traceable: bool) -> dict[str, Any]:
    try:
        _assert_approved_artifact_path(Path(path_text), Path.cwd())
        payload = _load_pc2_evidence(Path(path_text))
    except (OSError, json.JSONDecodeError, ValueError) as exc:
        raise ValueError("pc2_readiness_invalid_json") from exc
    status, message = _validate_pc2_evidence(
        payload,
        require_direct_bind=True,
        require_llm_ready=True,
        require_source_traceable=require_source_traceable,
    )
    if status != 0:
        raise ValueError(f"pc2_readiness_invalid:{message.removeprefix('evidence_status=')}")
    return payload


def _load_validated_direct(path_text: str, *, label: str, allow_insecure_http: bool) -> dict[str, Any]:
    try:
        _assert_approved_artifact_path(Path(path_text), Path.cwd())
        payload = _load_direct_ip_evidence(Path(path_text))
    except (OSError, json.JSONDecodeError, ValueError) as exc:
        raise ValueError(f"{label}_invalid_json") from exc
    status, message = _validate_direct_ip_evidence(
        payload,
        require_non_loopback=True,
        require_llm_ready=True,
        allow_insecure_http=False,
        require_secure_transport=True,
    )
    if status != 0:
        raise ValueError(f"{label}_invalid:{message.removeprefix('evidence_status=')}")
    return payload


def _load_validated_reboot(path_text: str) -> dict[str, Any]:
    try:
        _assert_approved_artifact_path(Path(path_text), Path.cwd())
        payload = json.loads(Path(path_text).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ValueError("reboot_recovery_invalid_json") from exc
    if not isinstance(payload, dict):
        raise ValueError("reboot_recovery_invalid_json")
    status, message = _validate_reboot_recovery_evidence(payload)
    if status != 0:
        raise ValueError(f"reboot_recovery_invalid:{message}")
    return payload


def _session_ids_match(*payloads: dict[str, Any]) -> bool:
    session_ids = [str(payload.get("session_id", "")) for payload in payloads]
    return bool(session_ids and all(session_id == session_ids[0] and session_id for session_id in session_ids))


def _worker_identities_match(pc2_payload: dict[str, Any], *direct_payloads: dict[str, Any]) -> bool:
    worker = pc2_payload.get("worker") if isinstance(pc2_payload.get("worker"), dict) else {}
    pc2_identity = str(worker.get("worker_identity", ""))
    direct_identities = [str(payload.get("worker_identity", "")) for payload in direct_payloads]
    if not pc2_identity or any(not identity for identity in direct_identities):
        return False
    return all(identity == pc2_identity for identity in direct_identities)


def _validate_release_evidence(args: argparse.Namespace, root: Path) -> None:
    for label in ("ui_manifest", "pc2_readiness", "direct_ip", "reboot_recovery", "post_reboot_direct_ip"):
        if not getattr(args, label):
            raise ValueError(f"missing_release_artifact:{label}")
    if args.source_tests != "unittest:ok":
        raise ValueError("unit_tests_not_ok")
    if args.plan_consistency != "ok":
        raise ValueError("plan_consistency_not_ok")
    if args.frontend_build != "ok":
        raise ValueError("frontend_build_not_ok")

    _validate_ui_manifest(args.ui_manifest, root)
    pc2_payload = _load_validated_pc2(args.pc2_readiness, require_source_traceable=args.require_source_traceable)
    direct_payload = _load_validated_direct(
        args.direct_ip,
        label="direct_ip",
        allow_insecure_http=args.allow_insecure_http,
    )
    reboot_payload = _load_validated_reboot(args.reboot_recovery)
    post_reboot_payload = _load_validated_direct(
        args.post_reboot_direct_ip,
        label="post_reboot_direct_ip",
        allow_insecure_http=args.allow_insecure_http,
    )
    if not _session_ids_match(pc2_payload, direct_payload, reboot_payload, post_reboot_payload):
        raise ValueError("release_evidence_session_mismatch")
    if not _worker_identities_match(pc2_payload, direct_payload, post_reboot_payload):
        raise ValueError("release_evidence_worker_mismatch")
    if evidence_freshness_status(pc2_payload, direct_payload, reboot_payload, post_reboot_payload) != "ok":
        raise ValueError("release_evidence_stale")


def main() -> int:
    parser = argparse.ArgumentParser(description="Write a release bundle manifest from public-safe evidence artifacts.")
    parser.add_argument("--ui-manifest", required=True)
    parser.add_argument("--pc2-readiness", default="")
    parser.add_argument("--direct-ip", default="")
    parser.add_argument("--reboot-recovery", default="")
    parser.add_argument("--post-reboot-direct-ip", default="")
    parser.add_argument("--source-tests", default="unittest:not_recorded")
    parser.add_argument("--plan-consistency", default="not_recorded")
    parser.add_argument("--frontend-build", default="not_recorded")
    parser.add_argument("--require-source-traceable", action="store_true")
    parser.add_argument(
        "--allow-insecure-http",
        action="store_true",
        help="Deprecated diagnostic flag. Release bundles still require SSH tunnel loopback or HTTPS/TLS evidence.",
    )
    parser.add_argument("--out", default="runs/release/release_bundle_manifest.json")
    args = parser.parse_args()

    root = Path.cwd()
    try:
        _validate_release_evidence(args, root)
    except ValueError as exc:
        print("release_bundle_manifest=failed")
        print(f"error={exc}")
        return 2

    artifacts = [_file_record("ui_manifest", args.ui_manifest, root)]
    required_artifacts = {
        "pc2_readiness": args.pc2_readiness,
        "direct_ip": args.direct_ip,
        "reboot_recovery": args.reboot_recovery,
        "post_reboot_direct_ip": args.post_reboot_direct_ip,
    }
    for label, path_text in required_artifacts.items():
        artifacts.append(_file_record(label, path_text, root))

    manifest = {
        "schema_version": 1,
        "manifest_type": "release_bundle",
        "source_checks": {
            "unit_tests": args.source_tests,
            "plan_consistency": args.plan_consistency,
            "frontend_build": args.frontend_build,
        },
        "release_gate": {
            "requires_reboot_recovery": True,
            "requires_browser_ui_smoke": True,
            "transport_policy": "ssh_tunnel_loopback_or_https_required_raw_http_diagnostic_only",
        },
        "artifacts": artifacts,
        "public_payload_safe": True,
    }
    try:
        _assert_manifest_safe(manifest)
        out_path = Path(args.out)
        _assert_approved_artifact_path(out_path.parent, root)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    except (OSError, ValueError) as exc:
        print("release_bundle_manifest=failed")
        print(f"error={exc}")
        return 2
    print("release_bundle_manifest=ok")
    print(f"manifest_out={out_path.name}")
    print(f"artifact_count={len(artifacts)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
