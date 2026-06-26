from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import subprocess
import sys

from evidence_common import is_optional_public_session_id, worker_identity_for_endpoint
from pi_agent.llm.base import LLMBackendError
from pi_agent.llm.llama_cpp_backend import LlamaCppBackend

from run_secure_worker import (
    DATASET_MANIFESTS_ENV,
    METRICS_FILES_ENV,
    PUBLIC_ARTIFACTS_ENV,
    _has_non_loopback_client,
    _is_broad_bind,
    _is_loopback_host,
    _mapping_values_from_args_or_env,
    _parse_mapping,
    _validate_public_artifacts,
    _validate_registered_paths,
)


def _print_registry_status(name: str, registry: dict[str, str]) -> None:
    if registry:
        print(f"{name}=ok")
        print(f"{name}_count={len(registry)}")
    else:
        print(f"{name}=not_configured")
        print(f"{name}_count=0")


def _resolve_allowed_clients(values: list[str] | None) -> set[str]:
    if values:
        return set(values)
    raw = os.environ.get("PI_ALLOWED_CLIENTS", "")
    return {item.strip() for item in raw.split(",") if item.strip()}


def _check_llama_cpp(base_url: str, model: str) -> bool:
    backend = LlamaCppBackend(base_url=base_url.rstrip("/"), model=model)
    try:
        backend.health_check()
    except LLMBackendError:
        return False
    return True


def _repo_root() -> Path:
    return Path(__file__).resolve().parents[1]


def _run_git(source_dir: Path, args: list[str]) -> tuple[int, str]:
    result = subprocess.run(
        ["git", "-C", str(source_dir), *args],
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        check=False,
    )
    return result.returncode, (result.stdout or "").strip()


def _source_provenance(source_dir: Path) -> dict[str, object]:
    """Return public-safe source revision details without local paths or remotes."""

    code, output = _run_git(source_dir, ["rev-parse", "--is-inside-work-tree"])
    if code != 0 or output.splitlines()[:1] != ["true"]:
        return {
            "git": "missing",
            "revision": "unknown",
            "dirty": "unknown",
            "changed_files_count": 0,
            "traceable": False,
        }

    revision_code, revision = _run_git(source_dir, ["rev-parse", "--short=12", "HEAD"])
    status_code, status_output = _run_git(source_dir, ["status", "--porcelain", "--untracked-files=all"])
    changed_count = len([line for line in status_output.splitlines() if line.strip()]) if status_code == 0 else 0
    dirty: bool | str = changed_count > 0 if status_code == 0 else "unknown"
    return {
        "git": "present",
        "revision": revision if revision_code == 0 and revision else "unknown",
        "dirty": dirty,
        "changed_files_count": changed_count,
        "traceable": revision_code == 0 and bool(revision) and dirty is False,
    }


def _write_evidence(path: str | None, evidence: dict[str, object]) -> None:
    if not path:
        return
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(evidence, ensure_ascii=False, indent=2, sort_keys=True), encoding="utf-8")
    print(f"evidence_out={target.name}")


def main() -> int:
    parser = argparse.ArgumentParser(description="Check PC2 readiness before starting the PI Agent secure worker.")
    parser.add_argument("--host", default="127.0.0.1", help="Planned worker bind IP.")
    parser.add_argument("--port", type=int, default=9000, help="Planned worker port.")
    parser.add_argument("--token", default=os.environ.get("PI_AGENT_WORKER_TOKEN"))
    parser.add_argument("--allow-client", action="append", default=None)
    parser.add_argument("--allow-broad-bind", action="store_true")
    parser.add_argument("--dataset-manifest", action="append", default=None, help=f"Defaults to {DATASET_MANIFESTS_ENV}.")
    parser.add_argument("--metrics-file", action="append", default=None, help=f"Defaults to {METRICS_FILES_ENV}.")
    parser.add_argument("--public-artifact", action="append", default=None, help=f"Defaults to {PUBLIC_ARTIFACTS_ENV}.")
    parser.add_argument("--check-llm", action="store_true", help="Check local llama.cpp readiness without failing if unavailable.")
    parser.add_argument("--require-llm", action="store_true", help="Fail unless local llama.cpp is reachable.")
    parser.add_argument("--llama-base-url", default=os.environ.get("LLAMA_CPP_BASE_URL", "http://127.0.0.1:8080"))
    parser.add_argument("--llama-model", default=os.environ.get("LLAMA_CPP_MODEL", "qwen3.5-4b"))
    parser.add_argument("--source-dir", default=str(_repo_root()), help="Source checkout directory to summarize without printing paths.")
    parser.add_argument(
        "--require-git-source",
        action="store_true",
        help="Fail unless --source-dir is a clean git checkout with a readable commit revision.",
    )
    parser.add_argument("--session-id", default=os.environ.get("PI_AGENT_SESSION_ID", ""), help="Public run session id recorded in evidence only.")
    parser.add_argument("--evidence-out", help="Write a public PC2 readiness evidence JSON file.")
    args = parser.parse_args()

    if not is_optional_public_session_id(args.session_id):
        print("pc2_readiness=failed")
        print("error=invalid_session_id")
        return 2
    if not (1 <= args.port <= 65535):
        print("pc2_readiness=failed")
        print("error=invalid_port")
        return 2

    token_status = "present" if args.token else "missing"
    bind_status = "loopback"
    evidence: dict[str, object] = {
        "schema_version": 1,
        "session_id": args.session_id,
        "generated_at_utc": datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z"),
        "overall_status": "not_run",
        "worker": {
            "bind": bind_status,
            "worker_identity": "",
            "allow_clients": "not_configured",
            "auth": token_status,
        },
        "inputs": {
            "dataset_manifests_count": 0,
            "metrics_files_count": 0,
            "public_artifacts_count": 0,
        },
        "checks": {
            "source": "not_run",
            "dataset_manifests": "not_run",
            "metrics_files": "not_run",
            "public_artifacts": "not_run",
            "llama_cpp": "not_run",
        },
        "source": {
            "git": "unknown",
            "revision": "unknown",
            "dirty": "unknown",
            "changed_files_count": 0,
            "traceable": False,
        },
        "public_payload_safe": True,
    }

    source = _source_provenance(Path(args.source_dir).expanduser())
    evidence["source"] = source
    evidence["checks"]["source"] = "ok" if source.get("traceable") is True else "not_traceable"  # type: ignore[index]
    print(f"source_git={source['git']}")
    print(f"source_revision={source['revision']}")
    print(f"source_dirty={str(source['dirty']).lower()}")
    print(f"source_changed_files_count={source['changed_files_count']}")
    if args.require_git_source and source.get("traceable") is not True:
        evidence["overall_status"] = "failed"
        print("pc2_readiness=failed")
        print("error=source_not_traceable")
        _write_evidence(args.evidence_out, evidence)
        return 2

    print(f"worker_token={token_status}")
    if not args.token:
        evidence["overall_status"] = "failed"
        print("pc2_readiness=failed")
        print("error=missing_worker_token")
        _write_evidence(args.evidence_out, evidence)
        return 2

    if _is_broad_bind(args.host):
        bind_status = "broad"
        print("bind=broad")
        if not args.allow_broad_bind:
            evidence["worker"]["bind"] = bind_status  # type: ignore[index]
            evidence["worker"]["worker_identity"] = worker_identity_for_endpoint(args.host, args.port, args.token)  # type: ignore[index]
            evidence["overall_status"] = "failed"
            print("pc2_readiness=failed")
            print("error=broad_bind_requires_explicit_override")
            _write_evidence(args.evidence_out, evidence)
            return 2
    elif _is_loopback_host(args.host):
        bind_status = "loopback"
        print("bind=loopback")
    else:
        bind_status = "direct_ip"
        print("bind=direct_ip")
    evidence["worker"]["bind"] = bind_status  # type: ignore[index]
    evidence["worker"]["worker_identity"] = worker_identity_for_endpoint(args.host, args.port, args.token)  # type: ignore[index]

    allowed_clients = _resolve_allowed_clients(args.allow_client)
    if allowed_clients:
        evidence["worker"]["allow_clients"] = "present"  # type: ignore[index]
        print("allow_clients=present")
    else:
        print("allow_clients=not_configured")

    if not _is_loopback_host(args.host) and not _has_non_loopback_client(allowed_clients):
        evidence["overall_status"] = "failed"
        print("pc2_readiness=failed")
        print("error=missing_allow_client_for_direct_ip")
        _write_evidence(args.evidence_out, evidence)
        return 2

    try:
        dataset_manifests = _parse_mapping(
            _mapping_values_from_args_or_env(args.dataset_manifest, env_name=DATASET_MANIFESTS_ENV),
            option_name="--dataset-manifest",
        )
        metrics_files = _parse_mapping(
            _mapping_values_from_args_or_env(args.metrics_file, env_name=METRICS_FILES_ENV),
            option_name="--metrics-file",
        )
        public_artifacts = _parse_mapping(
            _mapping_values_from_args_or_env(args.public_artifact, env_name=PUBLIC_ARTIFACTS_ENV),
            option_name="--public-artifact",
        )
        _validate_registered_paths(dataset_manifests, metrics_files, public_artifacts)
        _validate_public_artifacts(public_artifacts)
    except ValueError as exc:
        evidence["overall_status"] = "failed"
        print("pc2_readiness=failed")
        print(f"error={exc}")
        _write_evidence(args.evidence_out, evidence)
        return 2

    evidence["inputs"] = {
        "dataset_manifests_count": len(dataset_manifests),
        "metrics_files_count": len(metrics_files),
        "public_artifacts_count": len(public_artifacts),
    }
    evidence["checks"] = {
        "source": "ok" if source.get("traceable") is True else "not_traceable",
        "dataset_manifests": "ok" if dataset_manifests else "not_configured",
        "metrics_files": "ok" if metrics_files else "not_configured",
        "public_artifacts": "ok" if public_artifacts else "not_configured",
        "llama_cpp": "not_run",
    }

    _print_registry_status("dataset_manifests", dataset_manifests)
    _print_registry_status("metrics_files", metrics_files)
    _print_registry_status("public_artifacts", public_artifacts)

    should_check_llm = args.check_llm or args.require_llm
    if should_check_llm:
        if _check_llama_cpp(args.llama_base_url, args.llama_model):
            evidence["checks"]["llama_cpp"] = "ok"  # type: ignore[index]
            print("llama_cpp=ok")
        else:
            evidence["checks"]["llama_cpp"] = "waiting_for_llm"  # type: ignore[index]
            print("llama_cpp=waiting_for_llm")
            if args.require_llm:
                evidence["overall_status"] = "failed"
                print("pc2_readiness=failed")
                print("error=llm_not_ready")
                _write_evidence(args.evidence_out, evidence)
                return 3
    else:
        evidence["checks"]["llama_cpp"] = "skipped"  # type: ignore[index]
        print("llama_cpp=skipped")

    evidence["overall_status"] = "ok"
    print("pc2_readiness=ok")
    _write_evidence(args.evidence_out, evidence)
    return 0


if __name__ == "__main__":
    sys.exit(main())
