from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import re

from pi_agent.contracts.release import PublicReleaseError, is_public_artifact_id, validate_public_payload
from pi_agent.worker.auth import parse_allowed_clients
from pi_agent.worker.server import run_worker_server


REGISTRY_ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,80}$")
LOOPBACK_CLIENTS = {"127.0.0.1", "::1", "localhost"}
DATASET_MANIFESTS_ENV = "PI_DATASET_MANIFESTS"
METRICS_FILES_ENV = "PI_METRICS_FILES"
PUBLIC_ARTIFACTS_ENV = "PI_PUBLIC_ARTIFACTS"


def _parse_mapping(values: list[str] | None, *, option_name: str) -> dict[str, str]:
    mappings: dict[str, str] = {}
    for value in values or []:
        if "=" not in value:
            raise ValueError(f"{option_name} must use ID=PATH, got: {value}")
        key, path = value.split("=", 1)
        key = key.strip()
        path = path.strip()
        if not key or not path:
            raise ValueError(f"{option_name} must use non-empty ID=PATH, got: {value}")
        if not REGISTRY_ID_RE.fullmatch(key):
            raise ValueError("invalid_registry_id")
        mappings[key] = path
    return mappings


def _mapping_values_from_args_or_env(values: list[str] | None, *, env_name: str) -> list[str]:
    if values:
        return values
    raw = os.environ.get(env_name, "")
    if not raw.strip():
        return []
    return [part.strip() for part in re.split(r"[;\n]+", raw) if part.strip()]


def _is_loopback_host(host: str) -> bool:
    return host in {"localhost", "::1"} or host.startswith("127.")


def _is_broad_bind(host: str) -> bool:
    return host in {"0.0.0.0", "::"}


def _has_non_loopback_client(allowed_clients: set[str]) -> bool:
    return any(client not in LOOPBACK_CLIENTS and not client.startswith("127.") for client in allowed_clients)


def _validate_registered_paths(*registries: dict[str, str]) -> None:
    for registry in registries:
        for path in registry.values():
            if not Path(path).is_file():
                raise ValueError("registered_path_not_found")


def _validate_public_artifacts(public_artifacts: dict[str, str]) -> None:
    for artifact_id, path in public_artifacts.items():
        if not is_public_artifact_id(artifact_id):
            raise ValueError("invalid_public_artifact_id")
        try:
            payload = json.loads(Path(path).read_text(encoding="utf-8"))
            if not isinstance(payload, dict):
                raise ValueError("public artifact must be a JSON object")
            validate_public_payload(payload)
        except PublicReleaseError as exc:
            raise ValueError("public_artifact_failed_release_validation") from exc
        except (OSError, json.JSONDecodeError, ValueError) as exc:
            if str(exc) == "public_artifact_failed_release_validation":
                raise
            raise ValueError("public_artifact_unavailable") from exc


def main() -> int:
    parser = argparse.ArgumentParser(description="Run the PC2 PI Agent secure worker.")
    parser.add_argument("--host", default="127.0.0.1", help="Bind IP. Use the selected PC2 private IP for direct-IP runs.")
    parser.add_argument("--port", type=int, default=9000)
    parser.add_argument("--token", default=os.environ.get("PI_AGENT_WORKER_TOKEN"))
    parser.add_argument(
        "--allow-broad-bind",
        action="store_true",
        help="Permit 0.0.0.0/:: binding after explicit review. Prefer a specific private IP.",
    )
    parser.add_argument(
        "--allow-client",
        action="append",
        default=None,
        help="Allowed PC1 client IP. Can be repeated. Defaults to PI_ALLOWED_CLIENTS or loopback.",
    )
    parser.add_argument(
        "--dataset-manifest",
        action="append",
        default=None,
        help=f"PC2-local dataset manifest mapping as ID=PATH. Defaults to {DATASET_MANIFESTS_ENV}.",
    )
    parser.add_argument(
        "--metrics-file",
        action="append",
        default=None,
        help=f"PC2-local metrics file mapping as ID=PATH. Defaults to {METRICS_FILES_ENV}.",
    )
    parser.add_argument(
        "--public-artifact",
        action="append",
        default=None,
        help=f"Public artifact mapping as opaque ID=PATH. Defaults to {PUBLIC_ARTIFACTS_ENV}.",
    )
    args = parser.parse_args()

    if not args.token:
        print("error=missing_worker_token")
        print("Set PI_AGENT_WORKER_TOKEN or pass --token.")
        return 2

    if args.allow_client:
        allowed_clients = set(args.allow_client)
    else:
        allowed_clients = parse_allowed_clients(os.environ.get("PI_ALLOWED_CLIENTS"))

    if _is_broad_bind(args.host) and not args.allow_broad_bind:
        print("error=broad_bind_requires_explicit_override")
        print("Use a specific PC2 private IP, or pass --allow-broad-bind after firewall review.")
        return 2

    if not _is_loopback_host(args.host) and not _has_non_loopback_client(allowed_clients):
        print("error=missing_allow_client_for_direct_ip")
        print("Set --allow-client <pc1-ip> or PI_ALLOWED_CLIENTS=<pc1-ip> before binding to a non-loopback host.")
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
        print(f"error={exc}")
        return 2

    run_worker_server(
        host=args.host,
        port=args.port,
        token=args.token,
        allowed_clients=allowed_clients,
        dataset_manifests=dataset_manifests,
        metrics_files=metrics_files,
        public_artifacts=public_artifacts,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
