"""Tests for the production-readiness hardening: atomic persistence, the
opt-in audit log, and optional TLS/mTLS context construction."""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import ssl
import subprocess
import sys
import time
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from pi_agent.audit import audit
from pi_agent.goals.approval import ProposalApprovalError
from pi_agent.goals.store import GoalStore
from pi_agent.tls import TLSConfigError, server_ssl_context

ROOT = Path(__file__).resolve().parents[1]


class AtomicPersistenceTests(unittest.TestCase):
    def test_goal_write_is_atomic_and_leaves_no_temp(self) -> None:
        with TemporaryDirectory() as tmp:
            store = GoalStore(Path(tmp))
            goal = store.create_goal("Durable goal", "Persist atomically.")
            store.update_goal(goal.goal_id, phase="proposing")

            goal_dir = Path(tmp) / goal.goal_id
            data = json.loads((goal_dir / "goal.json").read_text(encoding="utf-8"))
            self.assertEqual("proposing", data["phase"])
            leftovers = [p.name for p in goal_dir.iterdir() if ".tmp-" in p.name]
            self.assertEqual([], leftovers)


class AuditLogTests(unittest.TestCase):
    def setUp(self) -> None:
        self._old = os.environ.pop("PI_AGENT_AUDIT_LOG", None)

    def tearDown(self) -> None:
        if self._old is not None:
            os.environ["PI_AGENT_AUDIT_LOG"] = self._old
        else:
            os.environ.pop("PI_AGENT_AUDIT_LOG", None)

    def test_noop_when_unset(self) -> None:
        # Must not raise and must not create any file.
        audit("goal_created", goal_id="goal-abc")

    def test_writes_safe_truncated_record(self) -> None:
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "nested" / "audit.jsonl"
            os.environ["PI_AGENT_AUDIT_LOG"] = str(path)
            audit("goal_created", goal_id="goal-abc", client="127.0.0.1", count=3, big="x" * 1000)
            record = json.loads(path.read_text(encoding="utf-8").splitlines()[-1])
            self.assertEqual("goal_created", record["event"])
            self.assertEqual("goal-abc", record["goal_id"])
            self.assertEqual(3, record["count"])
            self.assertLessEqual(len(record["big"]), 256)
            self.assertIn("ts_unix", record)


class TLSContextTests(unittest.TestCase):
    def _clear(self) -> None:
        for suffix in ("TLS_CERT", "TLS_KEY", "TLS_CLIENT_CA"):
            os.environ.pop(f"PI_AGENT_WORKER_{suffix}", None)
            os.environ.pop(f"PI_AGENT_WEB_{suffix}", None)

    def setUp(self) -> None:
        self._clear()

    def tearDown(self) -> None:
        self._clear()

    def test_none_when_unset(self) -> None:
        self.assertIsNone(server_ssl_context("PI_AGENT_WEB"))

    def test_partial_config_raises(self) -> None:
        os.environ["PI_AGENT_WEB_TLS_CERT"] = "/nonexistent/cert.pem"
        with self.assertRaises(TLSConfigError):
            server_ssl_context("PI_AGENT_WEB")

    def test_client_ca_without_cert_raises(self) -> None:
        os.environ["PI_AGENT_WEB_TLS_CLIENT_CA"] = "/nonexistent/ca.pem"
        with self.assertRaises(TLSConfigError):
            server_ssl_context("PI_AGENT_WEB")

    def test_context_built_from_cert_with_mtls(self) -> None:
        openssl = shutil.which("openssl")
        if not openssl:
            self.skipTest("openssl not available to generate a test certificate")
        with TemporaryDirectory() as tmp:
            cert = Path(tmp) / "cert.pem"
            key = Path(tmp) / "key.pem"
            result = subprocess.run(
                [
                    openssl, "req", "-x509", "-newkey", "rsa:2048", "-nodes",
                    "-keyout", str(key), "-out", str(cert), "-days", "1",
                    "-subj", "/CN=localhost",
                ],
                capture_output=True,
                text=True,
                check=False,
            )
            if result.returncode != 0:
                self.skipTest(f"openssl could not generate a cert: {result.stderr[:120]}")
            os.environ["PI_AGENT_WORKER_TLS_CERT"] = str(cert)
            os.environ["PI_AGENT_WORKER_TLS_KEY"] = str(key)
            os.environ["PI_AGENT_WORKER_TLS_CLIENT_CA"] = str(cert)
            context = server_ssl_context("PI_AGENT_WORKER")
            self.assertIsNotNone(context)
            self.assertEqual(ssl.TLSVersion.TLSv1_2, context.minimum_version)
            self.assertEqual(ssl.CERT_REQUIRED, context.verify_mode)  # mTLS engaged


class ApprovalExecutionTTLTests(unittest.TestCase):
    def _approved(self, store: GoalStore):
        goal = store.create_goal("TTL goal", "Bound execution window.")
        proposal = store.propose_step(
            goal.goal_id,
            command="analyze_data",
            command_args={"manifest_id": "synthetic-demo"},
            evidence_refs=["operator-question"],
            summary="preflight",
        )
        store.approve_proposal(goal.goal_id, proposal.step_id, proposal.proposal_hash)
        return goal, proposal

    def tearDown(self) -> None:
        os.environ.pop("PI_AGENT_APPROVAL_EXEC_TTL_SECONDS", None)

    def test_no_ttl_by_default(self) -> None:
        with TemporaryDirectory() as tmp:
            store = GoalStore(Path(tmp))
            goal, proposal = self._approved(store)
            # No env -> approved step stays executable (retry-after-resume intact).
            self.assertEqual(proposal.step_id, store.get_approved_step(goal.goal_id, proposal.step_id).step_id)

    def test_approved_step_expires_after_exec_ttl(self) -> None:
        with TemporaryDirectory() as tmp:
            store = GoalStore(Path(tmp))
            goal, proposal = self._approved(store)
            os.environ["PI_AGENT_APPROVAL_EXEC_TTL_SECONDS"] = "0.0001"
            time.sleep(0.02)
            with self.assertRaises(ProposalApprovalError) as caught:
                store.get_approved_step(goal.goal_id, proposal.step_id)
            self.assertEqual("approval_execution_expired", caught.exception.code)

    def test_exec_ttl_is_skipped_while_waiting_for_llm(self) -> None:
        # A step paused for the local LLM is a system-not-ready pause; the TTL must
        # not expire it (that would deadlock the retry). Regression for HIGH-2.
        with TemporaryDirectory() as tmp:
            store = GoalStore(Path(tmp))
            goal, proposal = self._approved(store)
            store.update_goal(goal.goal_id, phase="waiting_for_llm")
            os.environ["PI_AGENT_APPROVAL_EXEC_TTL_SECONDS"] = "0.0001"
            time.sleep(0.02)
            self.assertEqual(
                proposal.step_id,
                store.get_approved_step(goal.goal_id, proposal.step_id).step_id,
            )


class AuthThrottleTests(unittest.TestCase):
    def setUp(self) -> None:
        self._keys = (
            "PI_AGENT_AUTH_MAX_FAILURES",
            "PI_AGENT_AUTH_LOCKOUT_SECONDS",
            "PI_AGENT_AUTH_FAILURE_WINDOW_SECONDS",
        )
        self._old = {k: os.environ.get(k) for k in self._keys}
        for k in self._keys:
            os.environ.pop(k, None)

    def tearDown(self) -> None:
        for k, v in self._old.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v

    def test_disabled_by_default(self) -> None:
        from pi_agent.ratelimit import AuthThrottle

        throttle = AuthThrottle()
        self.assertFalse(throttle.enabled())
        for _ in range(50):
            throttle.register_failure("1.2.3.4")
        self.assertFalse(throttle.is_locked("1.2.3.4"))

    def test_locks_after_threshold_per_ip(self) -> None:
        from pi_agent.ratelimit import AuthThrottle

        os.environ["PI_AGENT_AUTH_MAX_FAILURES"] = "3"
        os.environ["PI_AGENT_AUTH_LOCKOUT_SECONDS"] = "60"
        throttle = AuthThrottle()
        for _ in range(3):
            throttle.register_failure("10.0.0.1")
        self.assertTrue(throttle.is_locked("10.0.0.1"))
        self.assertFalse(throttle.is_locked("10.0.0.2"))  # per-IP
        throttle.register_success("10.0.0.1")
        self.assertFalse(throttle.is_locked("10.0.0.1"))  # success clears

    def test_lockout_expires_and_is_evicted(self) -> None:
        from pi_agent.ratelimit import AuthThrottle

        os.environ["PI_AGENT_AUTH_MAX_FAILURES"] = "2"
        os.environ["PI_AGENT_AUTH_LOCKOUT_SECONDS"] = "0.05"
        throttle = AuthThrottle()
        throttle.register_failure("10.0.0.9")
        throttle.register_failure("10.0.0.9")
        self.assertTrue(throttle.is_locked("10.0.0.9"))
        # lockout left no empty-list residue in the failures map
        self.assertNotIn("10.0.0.9", throttle._failures)
        time.sleep(0.08)
        self.assertFalse(throttle.is_locked("10.0.0.9"))
        # elapsed lockout entry is evicted, not retained
        self.assertNotIn("10.0.0.9", throttle._locked_until)

    def test_non_integer_max_failures_disables(self) -> None:
        from pi_agent.ratelimit import AuthThrottle

        os.environ["PI_AGENT_AUTH_MAX_FAILURES"] = "0.9"
        throttle = AuthThrottle()
        self.assertFalse(throttle.enabled())
        for _ in range(20):
            throttle.register_failure("10.0.0.5")
        self.assertFalse(throttle.is_locked("10.0.0.5"))


class ModelIntegrityScriptTests(unittest.TestCase):
    def _run(self, args: list[str]) -> subprocess.CompletedProcess[str]:
        env = {k: v for k, v in os.environ.items() if k not in ("HF_CACHE_DIR", "LLAMA_CPP_GGUF_SHA256")}
        return subprocess.run(
            [sys.executable, str(ROOT / "scripts" / "verify_model_integrity.py"), *args],
            capture_output=True,
            text=True,
            env=env,
            check=False,
        )

    def test_matching_checksum_passes(self) -> None:
        with TemporaryDirectory() as tmp:
            gguf = Path(tmp) / "model.gguf"
            gguf.write_bytes(b"weights")
            sha = hashlib.sha256(b"weights").hexdigest()
            result = self._run(["--gguf", str(gguf), "--expected-sha256", sha])
            self.assertEqual(0, result.returncode, result.stderr)
            self.assertIn("model_integrity=ok", result.stdout)

    def test_mismatched_checksum_fails(self) -> None:
        with TemporaryDirectory() as tmp:
            gguf = Path(tmp) / "model.gguf"
            gguf.write_bytes(b"weights")
            result = self._run(["--gguf", str(gguf), "--expected-sha256", "0" * 64])
            self.assertEqual(3, result.returncode)
            self.assertIn("model_integrity=mismatch", result.stdout)

    def test_unpinned_warns_but_passes(self) -> None:
        with TemporaryDirectory() as tmp:
            gguf = Path(tmp) / "model.gguf"
            gguf.write_bytes(b"weights")
            result = self._run(["--cache-dir", tmp])
            self.assertEqual(0, result.returncode)
            self.assertIn("model_integrity=not_pinned", result.stdout)

    def test_missing_gguf_errors(self) -> None:
        with TemporaryDirectory() as tmp:
            result = self._run(["--cache-dir", tmp])
            self.assertEqual(2, result.returncode)
            self.assertIn("no_gguf_found", result.stdout)


class ImagePinTests(unittest.TestCase):
    def _module(self):
        import importlib.util

        spec = importlib.util.spec_from_file_location(
            "pin_image_digest", ROOT / "scripts" / "pin_image_digest.py"
        )
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)  # type: ignore[union-attr]
        return module

    def test_is_digest_pinned(self) -> None:
        m = self._module()
        self.assertFalse(m.is_digest_pinned("ghcr.io/ggml-org/llama.cpp:server-cuda"))
        self.assertTrue(m.is_digest_pinned("ghcr.io/ggml-org/llama.cpp@sha256:abc"))

    def test_image_repo_strips_tag_and_digest(self) -> None:
        m = self._module()
        self.assertEqual("ghcr.io/ggml-org/llama.cpp", m.image_repo("ghcr.io/ggml-org/llama.cpp:server-cuda"))
        self.assertEqual("host:5000/x/y", m.image_repo("host:5000/x/y@sha256:abc"))
        self.assertEqual("repo", m.image_repo("repo"))

    def test_pinned_reference(self) -> None:
        m = self._module()
        self.assertEqual(
            "ghcr.io/o/r@sha256:abc",
            m.pinned_reference("ghcr.io/o/r:tag", "sha256:abc"),
        )
        self.assertEqual("ghcr.io/o/r@sha256:def", m.pinned_reference("ghcr.io/o/r", "def"))

    def test_select_repo_digest(self) -> None:
        m = self._module()
        digests = ["ghcr.io/ggml-org/llama.cpp@sha256:aaa", "other/x@sha256:bbb"]
        self.assertEqual("sha256:aaa", m.select_repo_digest(digests, "ghcr.io/ggml-org/llama.cpp"))
        self.assertEqual("sha256:aaa", m.select_repo_digest(digests, "unmatched/repo"))  # fallback
        self.assertIsNone(m.select_repo_digest([], "x"))

    def test_rewrite_env_image(self) -> None:
        m = self._module()
        env = "A=1\nLLAMA_CPP_IMAGE=ghcr.io/o/r:tag\nB=2\n"
        out = m.rewrite_env_image(env, "ghcr.io/o/r@sha256:abc")
        self.assertIn("LLAMA_CPP_IMAGE=ghcr.io/o/r@sha256:abc", out)
        self.assertNotIn(":tag", out)
        self.assertIn("A=1", out)
        self.assertIn("B=2", out)
        # appended when absent
        self.assertIn("LLAMA_CPP_IMAGE=ghcr.io/o/r@sha256:abc", m.rewrite_env_image("A=1\n", "ghcr.io/o/r@sha256:abc"))

    def test_script_errors_without_image(self) -> None:
        env = {k: v for k, v in os.environ.items() if k != "LLAMA_CPP_IMAGE"}
        result = subprocess.run(
            [sys.executable, str(ROOT / "scripts" / "pin_image_digest.py")],
            capture_output=True,
            text=True,
            env=env,
            check=False,
        )
        self.assertEqual(2, result.returncode)
        self.assertIn("no_image", result.stdout)


if __name__ == "__main__":
    unittest.main()
