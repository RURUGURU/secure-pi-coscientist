from __future__ import annotations

import ipaddress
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


def is_allowed_worker_host(host: str) -> bool:
    if host.lower() == "localhost":
        return True
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        return False
    return any(address in network for network in _ALLOWED_WORKER_NETWORKS)


def is_allowed_worker_url(base_url: str) -> bool:
    parsed = urlparse(base_url)
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        return False
    if parsed.username or parsed.password:
        return False
    if parsed.path not in {"", "/"} or parsed.params or parsed.query or parsed.fragment:
        return False
    return is_allowed_worker_host(parsed.hostname)


def validate_worker_url(base_url: str) -> None:
    if not is_allowed_worker_url(base_url):
        raise ValueError("worker_url_not_private")
