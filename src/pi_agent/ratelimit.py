"""Per-client-IP failed-auth throttle / lockout.

Opt-in via environment so the demo and tests are unchanged by default; a
production deployment can bound brute-force attempts against the bearer token:

  PI_AGENT_AUTH_MAX_FAILURES          int > 0 enables it (failures before lockout)
  PI_AGENT_AUTH_LOCKOUT_SECONDS       lockout duration once tripped (default 300)
  PI_AGENT_AUTH_FAILURE_WINDOW_SECONDS sliding window for counting (default 60)

When disabled (``PI_AGENT_AUTH_MAX_FAILURES`` unset or <= 0) every call is a
cheap no-op and ``is_locked`` is always False.
"""

from __future__ import annotations

import os
import threading
import time


# Cap on distinct tracked IPs; beyond this, expired entries are pruned so a
# spray of unique source IPs cannot grow the maps without bound.
_MAX_TRACKED = 4096


class AuthThrottle:
    def __init__(
        self,
        *,
        max_failures_env: str = "PI_AGENT_AUTH_MAX_FAILURES",
        lockout_env: str = "PI_AGENT_AUTH_LOCKOUT_SECONDS",
        window_env: str = "PI_AGENT_AUTH_FAILURE_WINDOW_SECONDS",
    ) -> None:
        self._lock = threading.Lock()
        self._failures: dict[str, list[float]] = {}
        self._locked_until: dict[str, float] = {}
        self._max_failures_env = max_failures_env
        self._lockout_env = lockout_env
        self._window_env = window_env

    def _config(self) -> tuple[int, float, float]:
        def _float(name: str, default: float) -> float:
            raw = os.environ.get(name, "").strip()
            if not raw:
                return default
            try:
                return float(raw)
            except ValueError:
                return default

        # Failures must be a whole number; a non-integer (e.g. "0.9") is treated
        # as misconfigured -> disabled, never silently truncated to enable/weaken.
        raw_max = os.environ.get(self._max_failures_env, "").strip()
        try:
            max_failures = int(raw_max) if raw_max else 0
        except ValueError:
            max_failures = 0
        lockout = _float(self._lockout_env, 300.0)
        window = _float(self._window_env, 60.0)
        return max_failures, lockout, window

    def enabled(self) -> bool:
        return self._config()[0] > 0

    def _prune_locked(self) -> None:
        now = time.time()
        for ip in [ip for ip, until in self._locked_until.items() if now >= until]:
            del self._locked_until[ip]

    def is_locked(self, client_ip: str) -> bool:
        max_failures, _, _ = self._config()
        if max_failures <= 0:
            return False
        with self._lock:
            until = self._locked_until.get(client_ip)
            if until is None:
                return False
            if time.time() >= until:
                del self._locked_until[client_ip]  # evict elapsed lockout
                return False
            return True

    def register_failure(self, client_ip: str) -> None:
        max_failures, lockout, window = self._config()
        if max_failures <= 0:
            return
        now = time.time()
        with self._lock:
            if len(self._failures) > _MAX_TRACKED or len(self._locked_until) > _MAX_TRACKED:
                self._prune_locked()
                for ip in [ip for ip, stamps in self._failures.items() if all(now - s >= window for s in stamps)]:
                    del self._failures[ip]
            recent = [stamp for stamp in self._failures.get(client_ip, []) if now - stamp < window]
            recent.append(now)
            if len(recent) >= max_failures:
                self._locked_until[client_ip] = now + lockout
                self._failures.pop(client_ip, None)  # no empty-list residue
            else:
                self._failures[client_ip] = recent

    def register_success(self, client_ip: str) -> None:
        with self._lock:
            self._failures.pop(client_ip, None)
            self._locked_until.pop(client_ip, None)
