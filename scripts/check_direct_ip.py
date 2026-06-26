from __future__ import annotations

import argparse
from datetime import datetime, timezone
import ipaddress
import json
import os
import platform
from pathlib import Path
import re
import socket
import sys
import urllib.error
import urllib.parse
import urllib.request

from evidence_common import is_optional_public_session_id, worker_identity_for_endpoint
from pi_agent.contracts.release import is_public_artifact_id
from pi_agent.network import allow_insecure_worker_http_from_env, is_allowed_worker_host, validate_worker_url


def _local_ipv4_candidates() -> list[str]:
    candidates: set[str] = set()

    try:
        hostname = socket.gethostname()
        for item in socket.getaddrinfo(hostname, None, socket.AF_INET):
            ip = item[4][0]
            if not ip.startswith("127."):
                candidates.add(ip)
    except OSError as exc:
        if os.environ.get("PI_AGENT_DEBUG_NET") == "1":
            print(f"local_ipv4_hostname_lookup=unavailable reason={exc.__class__.__name__}", file=sys.stderr)

    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
            probe.connect(("8.8.8.8", 80))
            ip = probe.getsockname()[0]
            if not ip.startswith("127."):
                candidates.add(ip)
    except OSError as exc:
        if os.environ.get("PI_AGENT_DEBUG_NET") == "1":
            print(f"local_ipv4_route_probe=unavailable reason={exc.__class__.__name__}", file=sys.stderr)

    return sorted(candidates)


def _health_url(worker_url: str) -> str:
    parsed = urllib.parse.urlparse(worker_url)
    if not parsed.scheme or not parsed.netloc:
        raise ValueError(f"worker_url must be an absolute URL, got: {worker_url}")

    if parsed.path.rstrip("/") == "/api/health":
        return worker_url

    base = worker_url.rstrip("/")
    return f"{base}/api/health"


def _is_loopback_worker_url(worker_url: str | None) -> bool:
    if not worker_url:
        return True
    parsed = urllib.parse.urlparse(worker_url)
    host = parsed.hostname or ""
    return host == "localhost" or host == "::1" or host.startswith("127.")


def _is_loopback_host(host: str) -> bool:
    if host.lower() == "localhost":
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def _target_is_loopback(worker_url: str | None, identity_host: str = "") -> bool:
    if identity_host:
        return _is_loopback_host(identity_host)
    return _is_loopback_worker_url(worker_url)


def _transport_kind(worker_url: str | None, identity_host: str = "") -> str:
    if not worker_url:
        return "not_checked"
    parsed = urllib.parse.urlparse(worker_url)
    host = parsed.hostname or ""
    if parsed.scheme == "https":
        return "https_loopback" if _is_loopback_host(host) else "https_private"
    if parsed.scheme == "http" and _is_loopback_host(host):
        if identity_host and not _is_loopback_host(identity_host):
            return "ssh_tunnel_loopback"
        return "loopback_http"
    if parsed.scheme == "http":
        return "plain_http_private"
    return "unknown"


def _worker_identity(worker_url: str | None, token: str | None, identity_host: str = "", identity_port: int = 0) -> str:
    if not worker_url:
        return ""
    if identity_host:
        host = identity_host
        port = identity_port
    else:
        parsed = urllib.parse.urlparse(worker_url)
        host = parsed.hostname or ""
        port = parsed.port or (443 if parsed.scheme == "https" else 80)
    return worker_identity_for_endpoint(host, port, token)


def _worker_base_url(worker_url: str) -> str:
    parsed = urllib.parse.urlparse(worker_url)
    if not parsed.scheme or not parsed.netloc:
        raise ValueError(f"worker_url must be an absolute URL, got: {worker_url}")
    path = parsed.path.rstrip("/")
    if path.endswith("/api/health"):
        path = path.removesuffix("/api/health")
    return urllib.parse.urlunparse((parsed.scheme, parsed.netloc, path, "", "", "")).rstrip("/")


def _join_worker_url(worker_url: str, path: str) -> str:
    return f"{_worker_base_url(worker_url)}{path}"


def _check_worker(url: str, token: str | None, timeout: float) -> tuple[bool, str]:
    request = urllib.request.Request(url)
    if token:
        request.add_header("Authorization", f"Bearer {token}")

    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            body = response.read(4096).decode("utf-8", errors="replace")
            return 200 <= response.status < 300, body.strip()
    except urllib.error.HTTPError as exc:
        body = exc.read(4096).decode("utf-8", errors="replace")
        return False, f"http_status={exc.code} body={body.strip()}"
    except OSError as exc:
        return False, str(exc)


def _json_request(
    method: str,
    url: str,
    token: str | None,
    timeout: float,
    payload: dict[str, object] | None = None,
) -> tuple[int, dict[str, object]]:
    headers: dict[str, str] = {}
    body = None
    if token:
        headers["Authorization"] = f"Bearer {token}"
    if payload is not None:
        headers["Content-Type"] = "application/json"
        body = json.dumps(payload, ensure_ascii=False, sort_keys=True).encode("utf-8")
    request = urllib.request.Request(url, data=body, headers=headers, method=method)

    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            raw = response.read().decode("utf-8", errors="replace")
            parsed = json.loads(raw or "{}")
            return response.status, parsed if isinstance(parsed, dict) else {"error": "non_object_response"}
    except urllib.error.HTTPError as exc:
        raw = exc.read(4096).decode("utf-8", errors="replace")
        try:
            parsed = json.loads(raw or "{}")
        except json.JSONDecodeError:
            parsed = {"error": f"http_status={exc.code}"}
        return exc.code, parsed if isinstance(parsed, dict) else {"error": f"http_status={exc.code}"}
    except (OSError, json.JSONDecodeError) as exc:
        return 0, {"error": str(exc)}


def _worker_step(
    worker_url: str,
    token: str | None,
    timeout: float,
    command: str,
    payload: dict[str, object],
) -> tuple[int, dict[str, object]]:
    return _json_request(
        "POST",
        _join_worker_url(worker_url, "/api/worker/step"),
        token,
        timeout,
        {"command": command, "payload": payload},
    )


def _payload_is_public_safe(payloads: list[dict[str, object]]) -> bool:
    text = json.dumps(payloads, ensure_ascii=False, sort_keys=True)
    lowered = text.lower()
    forbidden_terms = (
        "patient_id",
        "/data/",
        "\\data\\",
        "p12345",
        "manifest_path",
        "metrics_path",
        "authorization",
        "bearer",
        "x-api-key",
        "api_key",
        "secret_key",
        "/users/",
        "/home/",
        "/mnt/",
    )
    if any(term in lowered for term in forbidden_terms):
        return False
    return re.search(r"[A-Za-z]:\\", text) is None


def _public_error_code(payload: dict[str, object], default: str) -> str:
    raw = str(payload.get("error", default)).split(":", 1)[0].strip()
    if re.fullmatch(r"[a-z][a-z0-9_]{0,63}", raw):
        return raw
    if re.fullmatch(r"[a-z][a-z0-9_]{0,63}", default):
        return default
    return "failed"


def _write_evidence(path: str | None, evidence: dict[str, object]) -> None:
    if not path:
        return
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(evidence, ensure_ascii=False, indent=2, sort_keys=True), encoding="utf-8")
    print(f"evidence_out={target.name}")


def _base_evidence(
    worker_url: str | None,
    manifest_id: str,
    metrics_id: str,
    artifact_id: str | None,
    *,
    check_llm: bool = False,
    full_analysis: bool = False,
    session_id: str = "",
    identity_host: str = "",
    identity_port: int = 0,
) -> dict[str, object]:
    return {
        "schema_version": 1,
        "session_id": session_id,
        "generated_at_utc": datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z"),
        "overall_status": "not_run",
        "worker_identity": _worker_identity(worker_url, os.environ.get("PI_AGENT_WORKER_TOKEN"), identity_host, identity_port),
        "network": {"is_loopback": _target_is_loopback(worker_url, identity_host), "transport": _transport_kind(worker_url, identity_host)},
        "inputs": {
            "manifest_id": manifest_id,
            "metrics_id": metrics_id if full_analysis else "",
            "artifact_id": artifact_id or "",
        },
        "checks": {
            "health": "not_run",
            "analyze_data": "not_run",
            "analyze_class_balance": "not_run" if full_analysis else "skipped",
            "analyze_metrics": "not_run" if full_analysis else "skipped",
            "draft_model_card": "not_run" if full_analysis else "skipped",
            "finalize_report": "not_run",
            "artifact": "skipped" if not artifact_id else "not_run",
            "llm_propose": "not_run" if check_llm else "skipped",
        },
        "public_payload_safe": False,
    }


def _run_llm_smoke(
    worker_url: str,
    token: str | None,
    timeout: float,
    smoke_payloads: list[dict[str, object]],
    checks: dict[str, object],
) -> int:
    llm_status, llm_payload = _worker_step(
        worker_url,
        token,
        timeout,
        "propose_hypothesis",
        {
            "goal": "Direct-IP check: propose one safe aggregate-only hypothesis.",
            "evidence_bundle": {
                "refs": [
                    {
                        "id": "data-inventory",
                        "type": "DataAnalysisCard",
                        "summary": "Synthetic aggregate evidence with no row-level records.",
                    }
                ]
            },
        },
    )
    smoke_payloads.append(llm_payload)
    payload_status = str(llm_payload.get("status", "unknown"))
    if 200 <= llm_status < 300 and payload_status == "ok":
        checks["llm_propose"] = "ok"
        print("worker_llm_propose=ok")
        return 0
    if 200 <= llm_status < 300 and payload_status == "waiting_for_llm":
        checks["llm_propose"] = "waiting_for_llm"
        print("worker_llm_propose=waiting_for_llm")
        return 0

    checks["llm_propose"] = "failed"
    print("worker_llm_propose=failed")
    print(f"worker_llm_propose_error={_public_error_code(llm_payload, payload_status)}")
    return 4


def _run_smoke(
    worker_url: str,
    token: str | None,
    timeout: float,
    manifest_id: str,
    metrics_id: str,
    artifact_id: str | None,
    check_llm: bool = False,
    full_analysis: bool = False,
    evidence: dict[str, object] | None = None,
) -> int:
    smoke_payloads: list[dict[str, object]] = []
    checks = evidence.get("checks") if isinstance(evidence, dict) else None
    if not isinstance(checks, dict):
        checks = {}

    analyze_status, analyze_payload = _worker_step(worker_url, token, timeout, "analyze_data", {"manifest_id": manifest_id})
    smoke_payloads.append(analyze_payload)
    public_card = analyze_payload.get("public_card")
    if not (200 <= analyze_status < 300) or analyze_payload.get("status") != "ok" or not isinstance(public_card, dict):
        checks["analyze_data"] = "failed"
        print("worker_analyze_data=failed")
        print(f"worker_analyze_data_error={_public_error_code(analyze_payload, 'failed')}")
        return 4
    checks["analyze_data"] = "ok"
    print("worker_analyze_data=ok")

    public_cards = [public_card]
    analysis_scope = str(public_card.get("analysis_scope", ""))
    if full_analysis:
        class_status, class_payload = _worker_step(
            worker_url,
            token,
            timeout,
            "analyze_class_balance",
            {"manifest_id": manifest_id},
        )
        smoke_payloads.append(class_payload)
        class_card = class_payload.get("public_card")
        if not (200 <= class_status < 300) or class_payload.get("status") != "ok" or not isinstance(class_card, dict):
            checks["analyze_class_balance"] = "failed"
            print("worker_analyze_class_balance=failed")
            print(f"worker_analyze_class_balance_error={_public_error_code(class_payload, 'failed')}")
            return 4
        checks["analyze_class_balance"] = "ok"
        public_cards.append(class_card)
        print("worker_analyze_class_balance=ok")

        metrics_status, metrics_payload = _worker_step(
            worker_url,
            token,
            timeout,
            "analyze_metrics",
            {"metrics_id": metrics_id, "analysis_scope": analysis_scope},
        )
        smoke_payloads.append(metrics_payload)
        metrics_card = metrics_payload.get("public_card")
        if not (
            200 <= metrics_status < 300
            and metrics_payload.get("status") in {"ok", "needs_review"}
            and isinstance(metrics_card, dict)
        ):
            checks["analyze_metrics"] = "failed"
            print("worker_analyze_metrics=failed")
            print(f"worker_analyze_metrics_error={_public_error_code(metrics_payload, 'failed')}")
            return 4
        checks["analyze_metrics"] = str(metrics_payload.get("status", "ok"))
        public_cards.append(metrics_card)
        print(f"worker_analyze_metrics={checks['analyze_metrics']}")

        model_status, model_payload = _worker_step(
            worker_url,
            token,
            timeout,
            "draft_model_card",
            {"manifest_id": manifest_id, "metrics_id": metrics_id},
        )
        smoke_payloads.append(model_payload)
        model_card = model_payload.get("public_card")
        if not (
            200 <= model_status < 300
            and model_payload.get("status") in {"ok", "needs_review"}
            and isinstance(model_card, dict)
        ):
            checks["draft_model_card"] = "failed"
            print("worker_draft_model_card=failed")
            print(f"worker_draft_model_card_error={_public_error_code(model_payload, 'failed')}")
            return 4
        checks["draft_model_card"] = str(model_payload.get("status", "ok"))
        public_cards.append(model_card)
        print(f"worker_draft_model_card={checks['draft_model_card']}")

    report_status, report_payload = _worker_step(
        worker_url,
        token,
        timeout,
        "finalize_report",
        {"title": "Direct-IP check report", "cards": public_cards},
    )
    smoke_payloads.append(report_payload)
    if not (200 <= report_status < 300) or report_payload.get("status") != "ok":
        checks["finalize_report"] = "failed"
        print("worker_finalize_report=failed")
        print(f"worker_finalize_report_error={_public_error_code(report_payload, 'failed')}")
        return 4
    checks["finalize_report"] = "ok"
    print("worker_finalize_report=ok")

    if artifact_id:
        artifact_status, artifact_payload = _json_request(
            "GET",
            _join_worker_url(worker_url, f"/api/artifacts/{urllib.parse.quote(artifact_id, safe='')}"),
            token,
            timeout,
        )
        smoke_payloads.append(artifact_payload)
        if not (200 <= artifact_status < 300) or artifact_payload.get("status") != "ok":
            checks["artifact"] = "failed"
            print("worker_artifact=failed")
            print(f"worker_artifact_error={_public_error_code(artifact_payload, 'failed')}")
            return 4
        checks["artifact"] = "ok"
        print("worker_artifact=ok")
    else:
        checks["artifact"] = "skipped"
        print("worker_artifact=skipped")

    if check_llm:
        llm_exit_code = _run_llm_smoke(worker_url, token, timeout, smoke_payloads, checks)
        if llm_exit_code != 0:
            if evidence is not None:
                evidence["public_payload_safe"] = _payload_is_public_safe(smoke_payloads)
            return llm_exit_code
    else:
        checks["llm_propose"] = "skipped"

    is_safe = _payload_is_public_safe(smoke_payloads)
    if evidence is not None:
        evidence["public_payload_safe"] = is_safe
    print(f"public_payload_safe={is_safe}")
    return 0 if is_safe else 5


def _python_command(platform_name: str) -> str:
    normalized = platform_name.lower()
    if normalized.startswith("win"):
        return "py -3"
    return "python3"


def main() -> int:
    parser = argparse.ArgumentParser(description="Check direct-IP access for a PI Agent secure worker.")
    parser.add_argument("--worker-url", help="PC2 worker base URL, for example SSH tunnel http://127.0.0.1:19000")
    parser.add_argument(
        "--worker-identity-host",
        default="",
        help="Private PC2 target host used only for public-safe worker identity matching when --worker-url is an SSH tunnel.",
    )
    parser.add_argument(
        "--worker-identity-port",
        type=int,
        default=0,
        help="Private PC2 target port used with --worker-identity-host.",
    )
    parser.add_argument(
        "--allow-insecure-http",
        action="store_true",
        help="Permit non-loopback plain HTTP worker URLs. Prefer SSH tunnel loopback or HTTPS/TLS.",
    )
    parser.add_argument("--port", type=int, default=9000, help="Expected PC2 worker port for printed examples.")
    parser.add_argument("--token", default=os.environ.get("PI_AGENT_WORKER_TOKEN"), help="Optional worker API token.")
    parser.add_argument("--timeout", type=float, default=2.0)
    parser.add_argument("--platform", default=platform.system(), help="Override platform name for command guidance tests.")
    parser.add_argument(
        "--run-check",
        action="store_true",
        dest="run_smoke",
        help="Run analyze_data, finalize_report, and optional artifact contract checks.",
    )
    parser.add_argument(
        "--run-smoke",
        action="store_true",
        dest="run_smoke",
        help=argparse.SUPPRESS,
    )
    parser.add_argument("--check-llm", action="store_true", help="Also check local LLM readiness with a safe propose_hypothesis worker call.")
    parser.add_argument("--manifest-id", default="synthetic-demo", help="Manifest ID to use with --run-check.")
    parser.add_argument("--metrics-id", default="baseline-metrics", help="Metrics ID to use with --full-analysis.")
    parser.add_argument(
        "--full-analysis",
        action="store_true",
        help="Also run class balance, metric analysis, and model-card summary checks.",
    )
    parser.add_argument("--artifact-id", help="Optional public artifact ID to fetch with --run-check.")
    parser.add_argument("--session-id", default=os.environ.get("PI_AGENT_SESSION_ID", ""), help="Public run session id recorded in evidence only.")
    parser.add_argument("--evidence-out", help="Write a public JSON evidence file for audit/review.")
    args = parser.parse_args()
    if not is_optional_public_session_id(args.session_id):
        print("error=invalid_session_id")
        return 2
    if args.artifact_id and not is_public_artifact_id(args.artifact_id):
        print("error=invalid_artifact_id")
        return 2
    if args.worker_url:
        try:
            validate_worker_url(
                args.worker_url,
                allow_insecure_http=args.allow_insecure_http or allow_insecure_worker_http_from_env(),
            )
        except ValueError as exc:
            print(f"error={exc}")
            return 2
    identity_host = args.worker_identity_host.strip()
    identity_port = int(args.worker_identity_port or 0)
    if identity_host:
        if not is_allowed_worker_host(identity_host):
            print("error=worker_identity_host_not_private")
            return 2
        if not (1 <= identity_port <= 65535):
            print("error=invalid_worker_identity_port")
            return 2
    evidence = _base_evidence(
        args.worker_url,
        args.manifest_id,
        args.metrics_id,
        args.artifact_id,
        check_llm=args.check_llm,
        full_analysis=args.full_analysis,
        session_id=args.session_id,
        identity_host=identity_host,
        identity_port=identity_port,
    )
    evidence["worker_identity"] = _worker_identity(args.worker_url, args.token, identity_host, identity_port)

    print("direct_ip_mode=enabled")

    if not args.worker_url:
        candidates = _local_ipv4_candidates()
        if candidates:
            print(f"local_ipv4_candidates={','.join(candidates)}")
            print(f"ssh_tunnel_example=ssh -N -L 127.0.0.1:19000:{candidates[0]}:{args.port} <pc2-user>@{candidates[0]}")
        else:
            print("local_ipv4_candidates=unavailable")
            print(f"ssh_tunnel_example=ssh -N -L 127.0.0.1:19000:<pc2-ip>:{args.port} <pc2-user>@<pc2-ip>")
        print("worker_health=not_checked")
        python_cmd = _python_command(args.platform)
        print(f"check_command={python_cmd} scripts/check_direct_ip.py --worker-url http://127.0.0.1:19000")
        print(
            f"raw_http_opt_in_command={python_cmd} scripts/check_direct_ip.py "
            f"--worker-url http://<pc2-ip>:{args.port} --allow-insecure-http"
        )
        evidence["overall_status"] = "not_checked"
        _write_evidence(args.evidence_out, evidence)
        return 0

    try:
        url = _health_url(args.worker_url)
    except ValueError as exc:
        print(f"worker_url_error={exc}")
        evidence["overall_status"] = "failed"
        evidence["checks"]["health"] = "failed"  # type: ignore[index]
        _write_evidence(args.evidence_out, evidence)
        return 2

    ok, detail = _check_worker(url, args.token, args.timeout)
    if ok:
        print("worker_health=ok")
        evidence["checks"]["health"] = "ok"  # type: ignore[index]
        if args.run_smoke:
            exit_code = _run_smoke(
                args.worker_url,
                args.token,
                args.timeout,
                args.manifest_id,
                args.metrics_id,
                args.artifact_id,
                args.check_llm,
                args.full_analysis,
                evidence,
            )
            evidence["overall_status"] = "ok" if exit_code == 0 else "failed"
            _write_evidence(args.evidence_out, evidence)
            return exit_code
        evidence["overall_status"] = "ok"
        _write_evidence(args.evidence_out, evidence)
        return 0

    print("worker_health=unavailable")
    print(f"error={_public_error_code({'error': detail}, 'worker_unavailable')}")
    evidence["overall_status"] = "failed"
    evidence["checks"]["health"] = "failed"  # type: ignore[index]
    _write_evidence(args.evidence_out, evidence)
    return 3


if __name__ == "__main__":
    sys.exit(main())
