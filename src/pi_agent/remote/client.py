from __future__ import annotations

import json
import os
import re
import socket
from dataclasses import dataclass
from http import HTTPStatus
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import urljoin
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener

from pi_agent.contracts.release import PublicReleaseError, is_public_artifact_id, validate_public_payload
from pi_agent.network import validate_worker_url


# Worker error codes are short machine identifiers (snake_case). Anything that
# does not match this shape is treated as untrusted text from the worker and
# replaced with a generic code, so a compromised PC2 cannot smuggle PHI or paths
# into PC1 state through an error string.
_SAFE_WORKER_ERROR_CODE_RE = re.compile(r"^[a-z][a-z0-9_]{0,63}$")

# Upper bound on a worker response body. PC2 returns small public JSON; a larger
# response is rejected instead of being read into PC1 memory.
MAX_RESPONSE_BYTES = 5_000_000


def _safe_worker_error_code(raw: Any, fallback: str) -> str:
    code = str(raw or "").strip()
    return code if _SAFE_WORKER_ERROR_CODE_RE.fullmatch(code) else fallback


class _NoRedirectHandler(HTTPRedirectHandler):
    """Never follow redirects: the Authorization bearer token must not be
    replayed to a location chosen by the worker (open-redirect token theft)."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):  # type: ignore[override]
        return None


@dataclass(frozen=True)
class RemoteWorkerError(RuntimeError):
    code: str
    http_status: int | None = None
    goal_phase: str | None = None
    payload: dict[str, Any] | None = None

    def __str__(self) -> str:
        return self.code


def _timeout_from_env() -> float:
    raw = os.environ.get("PI_WORKER_TIMEOUT_SECONDS", "").strip()
    if not raw:
        return 10.0
    try:
        value = float(raw)
    except ValueError as exc:
        raise ValueError("PI_WORKER_TIMEOUT_SECONDS must be a positive number") from exc
    if value <= 0:
        raise ValueError("PI_WORKER_TIMEOUT_SECONDS must be a positive number")
    return value


class RemoteWorkerClient:
    """Small PC1 client for calling the PC2 secure worker over direct IP."""

    def __init__(
        self,
        base_url: str,
        *,
        token: str,
        timeout_seconds: float | None = None,
        allow_insecure_http: bool | None = None,
    ) -> None:
        if not base_url.startswith(("http://", "https://")):
            raise ValueError(f"worker base_url must be absolute HTTP(S), got: {base_url}")
        validate_worker_url(base_url, allow_insecure_http=allow_insecure_http)
        if not token:
            raise ValueError("worker token is required")
        self.base_url = base_url.rstrip("/")
        self.token = token
        self.timeout_seconds = _timeout_from_env() if timeout_seconds is None else timeout_seconds
        # Explicit opener: no environment proxies (token/payload must not be
        # routed through an attacker-controlled proxy) and no redirect following.
        self._opener = build_opener(ProxyHandler({}), _NoRedirectHandler())

    def health(self) -> dict[str, Any]:
        return self.get_json("/api/health")

    def run_step(self, command: str, payload: dict[str, Any]) -> dict[str, Any]:
        return self.post_json("/api/worker/step", {"command": command, "payload": payload})

    def fetch_artifact(self, artifact_id: str) -> dict[str, Any]:
        self._validate_artifact_id(artifact_id)
        return self.get_json(f"/api/artifacts/{artifact_id}")

    def get_json(self, path: str) -> dict[str, Any]:
        return self._open_json(Request(self._url(path), method="GET", headers=self._headers()))

    def post_json(self, path: str, payload: dict[str, Any]) -> dict[str, Any]:
        try:
            validate_public_payload(payload)
        except PublicReleaseError as exc:
            raise RemoteWorkerError("unsafe_request_payload", goal_phase="blocked") from exc
        body = json.dumps(payload, ensure_ascii=False, sort_keys=True).encode("utf-8")
        return self._open_json(
            Request(
                self._url(path),
                data=body,
                method="POST",
                headers={**self._headers(), "Content-Type": "application/json"},
            )
        )

    def _url(self, path: str) -> str:
        if not path.startswith("/"):
            raise ValueError(f"remote path must start with '/', got: {path}")
        return urljoin(f"{self.base_url}/", path.lstrip("/"))

    def _headers(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {self.token}"}

    def _open_json(self, request: Request) -> dict[str, Any]:
        try:
            with self._opener.open(request, timeout=self.timeout_seconds) as response:
                raw = response.read(MAX_RESPONSE_BYTES + 1).decode("utf-8")
                status = response.status
        except HTTPError as exc:
            payload = self._parse_error_payload(exc)
            raise self._map_http_error(exc.code, payload) from exc
        except (URLError, TimeoutError, socket.timeout) as exc:
            raise RemoteWorkerError("worker_unavailable", goal_phase="blocked") from exc

        if len(raw.encode("utf-8")) > MAX_RESPONSE_BYTES:
            raise RemoteWorkerError("worker_invalid_response", goal_phase="blocked")
        payload = self._parse_json(raw)
        if not 200 <= status < 300:
            raise self._map_http_error(status, payload)
        # [SECURITY][Risk:High][Scope:pc2_to_pc1_ingress]
        # The single PC1 inbound chokepoint: every successful worker response is
        # release-validated as a whole before PC1 stores or forwards it. PC1
        # validates what it sends (post_json); it must equally validate what it
        # receives so a compromised/buggy PC2 cannot leak raw paths, ids, tokens,
        # or model text through unexpected top-level fields.
        try:
            validate_public_payload(payload)
        except PublicReleaseError as exc:
            raise RemoteWorkerError("worker_unsafe_response", goal_phase="blocked") from exc
        return payload

    def _parse_json(self, raw: str) -> dict[str, Any]:
        try:
            payload = json.loads(raw or "{}")
        except json.JSONDecodeError as exc:
            raise RemoteWorkerError("worker_invalid_response", goal_phase="blocked") from exc
        if not isinstance(payload, dict):
            raise RemoteWorkerError("worker_invalid_response", goal_phase="blocked")
        return payload

    def _parse_error_payload(self, exc: HTTPError) -> dict[str, Any]:
        raw = exc.read(4096).decode("utf-8", errors="replace")
        try:
            payload = json.loads(raw or "{}")
        except json.JSONDecodeError:
            return {}
        return payload if isinstance(payload, dict) else {}

    def _map_http_error(self, status: int, payload: dict[str, Any]) -> RemoteWorkerError:
        if status == HTTPStatus.UNAUTHORIZED:
            code = "worker_unauthorized"
        elif status == HTTPStatus.FORBIDDEN:
            code = "client_not_allowed"
        elif status == HTTPStatus.CONFLICT:
            # Sanitize: only a snake_case machine code passes through; arbitrary
            # worker text is replaced so it cannot be persisted into goal state.
            code = _safe_worker_error_code(payload.get("error"), "worker_conflict")
        else:
            code = _safe_worker_error_code(payload.get("error"), f"worker_http_{status}")
        goal_phase = "blocked" if status in {HTTPStatus.UNAUTHORIZED, HTTPStatus.FORBIDDEN} else None
        return RemoteWorkerError(code, http_status=int(status), goal_phase=goal_phase, payload=payload)

    def _validate_artifact_id(self, artifact_id: str) -> None:
        if not is_public_artifact_id(artifact_id):
            raise RemoteWorkerError("invalid_artifact_id", goal_phase="blocked")
