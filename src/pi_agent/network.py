from __future__ import annotations

import ipaddress
import os
from urllib.parse import urlparse


# [SECURITY][Risk:High][Scope:worker_egress]
# PC1 sends bearer tokens and approved step payloads to this URL. Keep the
# default contract to local smoke, RFC1918/ULA, or RFC6598 private overlay
# overlay worker addresses only.
_ALLOWED_WORKER_NETWORKS = tuple(
    ipaddress.ip_network(value)
    for value in (
        "10.0.0.0/8",
        "127.0.0.0/8",
        "100.64.0.0/10",
        "172.16.0.0/12",
        "192.168.0.0/16",
        "::1/128",
        "fc00::/7",
    )
)


def _is_truthy_env(value: str) -> bool:
    return value.strip().lower() in {"1", "true", "yes", "on"}


def is_allowed_worker_host(host: str) -> bool:
    if host.lower() == "localhost":
        return True
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        return False
    return any(address in network for network in _ALLOWED_WORKER_NETWORKS)


def is_loopback_worker_url(base_url: str) -> bool:
    parsed = urlparse(base_url)
    host = parsed.hostname or ""
    if host.lower() == "localhost":
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def worker_url_policy_error(base_url: str, *, allow_insecure_http: bool = False) -> str | None:
    parsed = urlparse(base_url)
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        return "worker_url_not_private"
    if parsed.username or parsed.password:
        return "worker_url_not_private"
    if parsed.path not in {"", "/"} or parsed.params or parsed.query or parsed.fragment:
        return "worker_url_not_private"
    if not is_allowed_worker_host(parsed.hostname):
        return "worker_url_not_private"
    if parsed.scheme == "http" and not is_loopback_worker_url(base_url) and not allow_insecure_http:
        return "worker_url_insecure_http"
    return None


def is_allowed_worker_url(base_url: str, *, allow_insecure_http: bool = False) -> bool:
    return worker_url_policy_error(base_url, allow_insecure_http=allow_insecure_http) is None


def allow_insecure_worker_http_from_env() -> bool:
    return _is_truthy_env(os.environ.get("PI_AGENT_ALLOW_INSECURE_HTTP", ""))


def validate_worker_url(base_url: str, *, allow_insecure_http: bool | None = None) -> None:
    if allow_insecure_http is None:
        allow_insecure_http = allow_insecure_worker_http_from_env()
    error = worker_url_policy_error(base_url, allow_insecure_http=allow_insecure_http)
    if error is not None:
        raise ValueError(error)
