from __future__ import annotations

import json
import os
import socket
from dataclasses import dataclass
from http import HTTPStatus
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import urljoin
from urllib.request import Request, urlopen

from pi_agent.contracts.release import PublicReleaseError, is_public_artifact_id, validate_public_payload
from pi_agent.network import validate_worker_url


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
            with urlopen(request, timeout=self.timeout_seconds) as response:
                raw = response.read().decode("utf-8")
                status = response.status
        except HTTPError as exc:
            payload = self._parse_error_payload(exc)
            raise self._map_http_error(exc.code, payload) from exc
        except (URLError, TimeoutError, socket.timeout) as exc:
            raise RemoteWorkerError("worker_unavailable", goal_phase="blocked") from exc

        payload = self._parse_json(raw)
        if not 200 <= status < 300:
            raise self._map_http_error(status, payload)
        # Defense-in-depth: PC1 does not trust the worker blindly. Re-validate the
        # response against the same public-release contract before surfacing it.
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
            code = str(payload.get("error") or "worker_conflict")
        else:
            code = str(payload.get("error") or f"worker_http_{status}")
        goal_phase = "blocked" if status in {HTTPStatus.UNAUTHORIZED, HTTPStatus.FORBIDDEN} else None
        return RemoteWorkerError(code, http_status=int(status), goal_phase=goal_phase, payload=payload)

    def _validate_artifact_id(self, artifact_id: str) -> None:
        if not is_public_artifact_id(artifact_id):
            raise RemoteWorkerError("invalid_artifact_id", goal_phase="blocked")
