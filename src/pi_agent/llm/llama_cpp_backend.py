from __future__ import annotations

import json
import os
from ipaddress import ip_address
from dataclasses import dataclass
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import urlparse
from urllib.request import Request, urlopen

from pi_agent.llm.base import LLMBackendError, LLMRequest


@dataclass(frozen=True)
class LlamaCppBackend:
    """OpenAI-compatible llama.cpp chat-completions backend."""

    base_url: str
    model: str
    timeout_seconds: float = 30.0
    max_tokens: int = 512
    name: str = "llama_cpp"

    @classmethod
    def from_env(cls) -> "LlamaCppBackend":
        return cls(
            base_url=os.environ.get("LLAMA_CPP_BASE_URL", "http://127.0.0.1:8080").rstrip("/"),
            model=os.environ.get("LLAMA_CPP_MODEL", "qwen3.5-4b"),
            timeout_seconds=_timeout_from_env(),
            max_tokens=_max_tokens_from_env(),
        )

    def generate(self, request: LLMRequest) -> str:
        self._ensure_loopback_or_explicit_remote()
        payload = {
            "model": self.model,
            "messages": [
                {
                    "role": "system",
                    "content": (
                        "You are a concise local co-scientist demo agent. "
                        "Do not include patient identifiers, raw paths, or image filenames."
                    ),
                },
                {"role": "user", "content": request.prompt},
            ],
            "temperature": 0.2,
            "max_tokens": self.max_tokens,
            "stream": False,
        }
        response = self._post_json("/v1/chat/completions", payload)
        try:
            content = response["choices"][0]["message"]["content"]
        except (KeyError, IndexError, TypeError) as exc:
            raise LLMBackendError("llama_cpp_invalid_response: missing choices[0].message.content") from exc
        if not isinstance(content, str) or not content.strip():
            raise LLMBackendError("llama_cpp_invalid_response: empty content")
        return content.strip()

    def health_check(self) -> dict[str, Any]:
        self._ensure_loopback_or_explicit_remote()
        try:
            return self._get_json("/v1/models")
        except LLMBackendError:
            return self._get_json("/health")

    def _ensure_loopback_or_explicit_remote(self) -> None:
        parsed = urlparse(self.base_url)
        host = parsed.hostname
        if not host:
            raise LLMBackendError("non_loopback_llama_cpp_blocked: base_url is missing a host")
        if host.lower() == "localhost":
            return
        try:
            if ip_address(host).is_loopback:
                return
        except ValueError as exc:
            # [SECURITY][Risk:High][Scope:llm_egress]
            # Hostnames other than localhost are rejected in this demo so the
            # worker cannot silently send public evidence bundles to a remote
            # LLM endpoint through DNS.
            raise LLMBackendError(
                "non_loopback_llama_cpp_blocked: LLAMA_CPP_BASE_URL must be loopback for this demo"
            ) from exc
        # [SECURITY][Risk:High][Scope:llm_egress]
        # Direct numeric IPs are allowed only when they are loopback. This keeps
        # the default llama.cpp path local to PC2 and prevents accidental
        # exfiltration to another host.
        raise LLMBackendError("non_loopback_llama_cpp_blocked: LLAMA_CPP_BASE_URL must be loopback for this demo")

    def _get_json(self, path: str) -> dict[str, Any]:
        url = f"{self.base_url}{path}"
        req = Request(url, method="GET")
        return self._open_json(req)

    def _post_json(self, path: str, payload: dict[str, Any]) -> dict[str, Any]:
        url = f"{self.base_url}{path}"
        body = json.dumps(payload).encode("utf-8")
        req = Request(
            url,
            data=body,
            method="POST",
            headers={"Content-Type": "application/json"},
        )
        return self._open_json(req)

    def _open_json(self, req: Request) -> dict[str, Any]:
        try:
            with urlopen(req, timeout=self.timeout_seconds) as resp:
                raw = resp.read().decode("utf-8")
        except HTTPError as exc:
            raise LLMBackendError(f"llama_cpp_http_error: {exc.code}") from exc
        except URLError as exc:
            raise LLMBackendError(f"llama_cpp_unavailable: {exc.reason}") from exc
        except TimeoutError as exc:
            raise LLMBackendError("llama_cpp_unavailable: request timed out") from exc

        try:
            parsed = json.loads(raw)
        except json.JSONDecodeError as exc:
            raise LLMBackendError("llama_cpp_invalid_response: response was not JSON") from exc
        if not isinstance(parsed, dict):
            raise LLMBackendError("llama_cpp_invalid_response: response root was not an object")
        return parsed


def _timeout_from_env() -> float:
    raw = os.environ.get("LLAMA_CPP_TIMEOUT_SECONDS")
    if raw is None or raw.strip() == "":
        return 30.0
    try:
        value = float(raw)
    except ValueError as exc:
        raise ValueError("LLAMA_CPP_TIMEOUT_SECONDS must be a positive number") from exc
    if value <= 0:
        raise ValueError("LLAMA_CPP_TIMEOUT_SECONDS must be a positive number")
    return value


def _max_tokens_from_env() -> int:
    raw = os.environ.get("LLAMA_CPP_MAX_TOKENS")
    if raw is None or raw.strip() == "":
        return 512
    try:
        value = int(raw)
    except ValueError as exc:
        raise ValueError("LLAMA_CPP_MAX_TOKENS must be a positive integer") from exc
    if value <= 0:
        raise ValueError("LLAMA_CPP_MAX_TOKENS must be a positive integer")
    return value
