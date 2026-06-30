from __future__ import annotations

from contextlib import contextmanager
from dataclasses import asdict, dataclass, replace
import json
import math
import os
from pathlib import Path
import re
import secrets
import threading
import time
from typing import Any, Iterator

try:  # POSIX advisory locking; absent on Windows.
    import fcntl
except ImportError:  # pragma: no cover - non-POSIX fallback
    fcntl = None  # type: ignore[assignment]

from pi_agent.contracts.events import validate_public_event_dict
from pi_agent.contracts.cards import (
    PublicEventEnvelope,
    validate_public_release,
    COUNT_SUPPRESSION_THRESHOLD,
    _TOTAL_METRIC_NAMES,
)
from pi_agent.contracts.harness import make_public_harness_evidence_bundle
from pi_agent.contracts.release import PublicReleaseError, validate_public_payload

# [SECURITY] Ledger-level disclosure guards enabled by the append-only ledger.
# These extend the per-card contract to channels a STATELESS single-card
# validator cannot see, narrowing the gap to an actively-malicious worker:
#   - mantissa quantization: a public numeric metric may not carry an
#     attacker-controlled high-precision payload (max 6 decimals);
#   - cross-release differencing: within one explicit analysis scope, two
#     released totals must not differ by a protected small cell.
_MAX_PUBLIC_METRIC_DECIMALS = 6
from pi_agent.goals.approval import ProposalApprovalError, StepProposal
from pi_agent.worker.commands import get_command_spec


GOAL_ID_RE = re.compile(r"^goal-[0-9a-f]{12}$")
RESUME_TARGET_PHASES = {
    "analyzing",
    "proposing",
    "waiting_approval",
    "running",
    "reviewing",
    "reporting",
}
NON_PROPOSABLE_COMMANDS = {"run_approved_step", "finalize_report"}


def _approval_exec_ttl_seconds() -> float | None:
    """Optional TTL (seconds) between approval and execution. None = disabled."""

    raw = os.environ.get("PI_AGENT_APPROVAL_EXEC_TTL_SECONDS", "").strip()
    if not raw:
        return None
    try:
        value = float(raw)
    except ValueError:
        return None
    return value if value > 0 else None


@dataclass(frozen=True)
class GoalState:
    """Durable public goal state shared with PC1.

    Private worker traces and local paths are intentionally not part of this
    state. PC2-only details must stay in private artifacts or worker logs.
    """

    goal_id: str
    title: str
    objective: str
    status: str = "active"
    phase: str = "created"
    current_round: int = 0
    pending_step_id: str | None = None
    approved_step_id: str | None = None
    blocked_reason: str | None = None
    last_private_seq: int = 0
    last_public_seq: int = 0
    llm_status: str = "unknown"
    last_public_event_id: str | None = None

    @classmethod
    def create(cls, title: str, objective: str) -> "GoalState":
        return cls(goal_id=f"goal-{secrets.token_hex(6)}", title=title, objective=objective)

    def to_storage_dict(self) -> dict[str, Any]:
        return asdict(self)

    def to_public_dict(self) -> dict[str, Any]:
        payload = self.to_storage_dict()
        payload.pop("last_private_seq", None)
        validate_public_payload(payload)
        return payload


class GoalStore:
    """Filesystem-backed goal store for the PC1/PC2 goal loop."""

    def __init__(self, root: str | Path, cross_scope_budget: "object | None" = None) -> None:
        self.root = Path(root).resolve()
        self.root.mkdir(parents=True, exist_ok=True)
        # Optional cross-scope disclosure budget (scope_lattice.CrossScopeBudget):
        # when supplied, the constitutive gate also enforces the refinement-lattice
        # guard across goals (Proposition 2). Default None preserves existing behavior.
        self._cross_scope_budget = cross_scope_budget
        # [SECURITY][Risk:High][Scope:goal_store_concurrency]
        # The store is read-modify-write over JSON/JSONL files and is driven by a
        # threaded HTTP server (and possibly several processes sharing the dir).
        # A reentrant in-process lock serializes threads; an advisory flock on a
        # single lock file serializes processes. Together they prevent seq
        # duplication and approve/consume TOCTOU races.
        self._mutation_rlock = threading.RLock()
        self._lock_file = self.root / ".store.lock"
        self._flock_depth = threading.local()

    @contextmanager
    def _mutation_lock(self) -> Iterator[None]:
        self._mutation_rlock.acquire()
        depth = getattr(self._flock_depth, "value", 0)
        self._flock_depth.value = depth + 1
        handle = None
        try:
            # Acquire the cross-process advisory lock only on the outermost entry
            # for this thread; nested locked calls reuse it via the RLock.
            if depth == 0 and fcntl is not None:
                try:
                    handle = self._lock_file.open("w")
                    fcntl.flock(handle.fileno(), fcntl.LOCK_EX)
                except OSError:
                    if handle is not None:
                        handle.close()
                    handle = None
            yield
        finally:
            self._flock_depth.value = depth
            if handle is not None:
                try:
                    fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
                finally:
                    handle.close()
            self._mutation_rlock.release()

    def create_goal(self, title: str, objective: str) -> GoalState:
        with self._mutation_lock():
            goal = GoalState.create(title=title, objective=objective)
            goal.to_public_dict()
            self._write_goal(goal)
            return goal

    def load_goal(self, goal_id: str) -> GoalState:
        goal_path = self._goal_dir(goal_id) / "goal.json"
        try:
            payload = json.loads(goal_path.read_text(encoding="utf-8"))
        except FileNotFoundError as exc:
            raise ValueError(f"goal_not_found:{goal_id}") from exc
        if not isinstance(payload, dict):
            raise ValueError(f"invalid_goal_state:{goal_id}")
        return GoalState(**payload)

    def list_goals(self, *, limit: int = 20) -> list[dict[str, Any]]:
        """Return recent public goal states for UI resume.

        Raises:
            ValueError: If limit is outside the bounded UI/API range.
        """
        if limit < 1 or limit > 100:
            raise ValueError("invalid_goal_limit")
        rows: list[dict[str, Any]] = []
        for goal_dir in self.root.iterdir():
            if not goal_dir.is_dir() or not GOAL_ID_RE.fullmatch(goal_dir.name):
                continue
            goal_path = goal_dir / "goal.json"
            if not goal_path.exists():
                continue
            try:
                goal = self.load_goal(goal_dir.name)
            except (TypeError, ValueError, json.JSONDecodeError):
                continue
            public_goal = goal.to_public_dict()
            try:
                public_goal["updated_at_unix"] = goal_path.stat().st_mtime
            except OSError:
                public_goal["updated_at_unix"] = 0.0
            validate_public_payload(public_goal)
            rows.append(public_goal)
        rows.sort(key=lambda item: float(item.get("updated_at_unix", 0)), reverse=True)
        return rows[:limit]

    def update_goal(self, goal_id: str, *args: Any, **kwargs: Any) -> GoalState:
        with self._mutation_lock():
            return self._update_goal_locked(goal_id, *args, **kwargs)

    def _update_goal_locked(self, goal_id: str, **updates: Any) -> GoalState:
        allowed = {
            "status",
            "phase",
            "current_round",
            "pending_step_id",
            "approved_step_id",
            "blocked_reason",
            "last_private_seq",
            "last_public_seq",
            "llm_status",
            "last_public_event_id",
        }
        unknown = set(updates).difference(allowed)
        if unknown:
            raise ValueError(f"unknown_goal_update_fields:{','.join(sorted(unknown))}")
        goal = replace(self.load_goal(goal_id), **updates)
        self._write_goal(goal)
        return goal

    def append_public_event(self, goal_id: str, *args: Any, **kwargs: Any) -> PublicEventEnvelope:
        with self._mutation_lock():
            return self._append_public_event_locked(goal_id, *args, **kwargs)

    def _append_public_event_locked(
        self,
        goal_id: str,
        event_type: str,
        public_payload: dict[str, Any] | None = None,
    ) -> PublicEventEnvelope:
        goal = self.load_goal(goal_id)
        seq = goal.last_public_seq + 1
        event = PublicEventEnvelope(
            event_id=f"{goal.goal_id}-event-{seq:06d}",
            goal_id=goal.goal_id,
            seq=seq,
            event_type=event_type,
            public_payload=public_payload or {},
        )

        public_event = event.to_public_dict()
        # [SECURITY][Risk:High][Scope:constitutive_release_gate]
        # Disclosure-control is constitutive of event existence: the FULL release
        # contract (small-cell suppression, positive table-column allowlist,
        # complement-differencing guard, PHI key/text denylist) must hold for any
        # card/report to enter the append-only ledger -- not only the envelope's
        # PHI/text scan. A failing payload raises before the write, so no
        # disclosure-unsafe public event can exist in the ledger.
        validate_public_release(public_event)
        # Ledger-level guards (cross-card / temporal) that the per-card contract
        # cannot see; close the mantissa + cross-release covert channels (E6).
        self._ledger_disclosure_guards(goal.goal_id, public_event)
        path = self._events_path(goal.goal_id)
        with path.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(public_event, ensure_ascii=False, sort_keys=True) + "\n")
            handle.flush()
            os.fsync(handle.fileno())
        self._write_goal(replace(goal, last_public_seq=seq, last_public_event_id=event.event_id))
        return event

    def _ledger_disclosure_guards(self, goal_id: str, public_event: dict[str, Any]) -> None:
        """Cross-card / temporal disclosure guards the per-card contract cannot see.

        Enabled by the append-only ledger: closes the metric-mantissa and
        cross-release-differencing covert channels (E6), extending the guarantee
        toward an actively-malicious worker. Raises PublicReleaseError on a
        violation so the event never enters the ledger.
        """
        payload = public_event.get("public_payload")
        if not isinstance(payload, dict):
            return

        # (b) mantissa quantization over the WHOLE public payload (DataAnalysisCard
        # metrics/tables AND PublicReportCard sections/charts): no public numeric
        # value may carry an attacker-controlled high-precision payload.
        def _scan_precision(value: Any, where: str) -> None:
            if isinstance(value, dict):
                for key, child in value.items():
                    _scan_precision(child, f"{where}.{key}")
            elif isinstance(value, (list, tuple)):
                for index, child in enumerate(value):
                    _scan_precision(child, f"{where}[{index}]")
            elif isinstance(value, float) and not isinstance(value, bool):
                if math.isfinite(value) and round(value, _MAX_PUBLIC_METRIC_DECIMALS) != value:
                    raise PublicReleaseError(f"public_release_blocked:over_precise_metric:{where}")

        # Scope the scan to the released aggregate artifacts (card AND report),
        # not the envelope (whose timestamps are legitimately high-precision).
        for _k in ("public_card", "public_report"):
            _sub = payload.get(_k)
            if isinstance(_sub, dict):
                _scan_precision(_sub, f"$.{_k}")

        # (c) cross-release differencing: within one EXPLICIT analysis scope, a
        # newly released total (int OR float) must not differ from a prior released
        # total of the same name by a protected small cell. Scope-relabel/omission
        # and cross-name evasion are bounded by the A1 single-egress + server-bound
        # scope assumption (see paper limitations).
        card = payload.get("public_card")
        if not isinstance(card, dict):
            return
        scope = str(card.get("analysis_scope", "")).strip()
        metrics = card.get("metrics")
        if not scope or not isinstance(metrics, dict):
            return

        def _numeric_total(v: Any) -> float | None:
            if isinstance(v, bool) or not isinstance(v, (int, float)):
                return None
            return float(v) if math.isfinite(v) else None

        totals = {k: _numeric_total(v) for k, v in metrics.items() if k in _TOTAL_METRIC_NAMES}
        totals = {k: v for k, v in totals.items() if v is not None}
        if not totals:
            return

        # Cross-scope refinement-lattice budget (optional; Proposition 2). Closes the
        # cross-scope nested-predicate differencing channel across goals.
        if self._cross_scope_budget is not None:
            from pi_agent.contracts.scope_lattice import parse_scope
            atoms = parse_scope(card.get("analysis_scope"))
            if atoms is not None:
                for name, value in totals.items():
                    if not self._cross_scope_budget.check_and_record(atoms, value):
                        raise PublicReleaseError(
                            f"public_release_blocked:cross_scope_differencing:{name}"
                        )

        for prior in self.read_events(goal_id):
            prior_payload = prior.get("public_payload", {})
            prior_card = prior_payload.get("public_card") if isinstance(prior_payload, dict) else None
            if not isinstance(prior_card, dict):
                continue
            if str(prior_card.get("analysis_scope", "")).strip() != scope:
                continue
            prior_metrics = prior_card.get("metrics", {})
            if not isinstance(prior_metrics, dict):
                continue
            for name, new_value in totals.items():
                prior_value = _numeric_total(prior_metrics.get(name))
                if prior_value is not None and 0 < abs(new_value - prior_value) < COUNT_SUPPRESSION_THRESHOLD:
                    raise PublicReleaseError(
                        f"public_release_blocked:cross_release_differencing:{scope}.{name}"
                    )

    def propose_step(self, goal_id: str, *args: Any, **kwargs: Any) -> StepProposal:
        with self._mutation_lock():
            return self._propose_step_locked(goal_id, *args, **kwargs)

    def _propose_step_locked(
        self,
        goal_id: str,
        *,
        command: str,
        command_args: dict[str, Any],
        evidence_refs: list[str],
        summary: str,
        expires_in_seconds: int = 3600,
    ) -> StepProposal:
        goal = self.load_goal(goal_id)
        if goal.status == "completed" or goal.phase == "completed":
            raise ValueError("goal_completed")
        # [QC][Invariant:blocked_goal_recovery]
        # Blocked goals require an explicit resume event before any new work is
        # proposed. Otherwise an operator or client can bypass the recovery
        # audit trail by posting a fresh message after a worker/data failure.
        if goal.status == "blocked" or goal.phase == "blocked":
            raise ValueError("goal_blocked")
        try:
            spec = get_command_spec(command)
        except KeyError as exc:
            raise ValueError("unknown_worker_command") from exc
        if command in NON_PROPOSABLE_COMMANDS:
            raise ValueError("command_not_proposable")
        # [AUDIT][Risk:Major][Scope:goal_orchestration]
        # The PI loop must start from a PC2-local dataset preflight. This keeps
        # LLM ideation and experiment steps anchored to a released aggregate
        # `DataAnalysisCard`, not to user-provided raw descriptions or paths.
        if command != "analyze_data":
            preflight_error = self._data_preflight_gate_error(goal.goal_id)
            if preflight_error is not None:
                raise ValueError(preflight_error)
            if not spec.uses_llm:
                command_args = self._with_latest_preflight_analysis_scope(goal.goal_id, command_args)
        if spec.uses_llm:
            command_args = self._with_released_evidence_bundle(goal.goal_id, command_args, evidence_refs)
        step_id = f"step-{secrets.token_hex(6)}"
        proposal = StepProposal.create(
            goal_id=goal.goal_id,
            step_id=step_id,
            command=command,
            command_args=command_args,
            evidence_refs=evidence_refs,
            summary=summary,
            expires_in_seconds=expires_in_seconds,
        )
        self._write_proposal(proposal)
        self._write_goal(replace(goal, phase="waiting_approval", pending_step_id=proposal.step_id, approved_step_id=None))
        self.append_public_event(
            goal.goal_id,
            "step_proposed",
            {
                "step_id": proposal.step_id,
                "command": proposal.command,
                "command_args": proposal.command_args,
                "evidence_refs": proposal.evidence_refs,
                "normalized_args_hash": proposal.normalized_args_hash,
                "proposal_hash": proposal.proposal_hash,
                "summary": proposal.summary,
                "expires_at_unix": proposal.expires_at_unix,
            },
        )
        self.append_public_event(
            goal.goal_id,
            "human_approval_required",
            {"step_id": proposal.step_id, "proposal_hash": proposal.proposal_hash},
        )
        return proposal

    def approve_proposal(self, goal_id: str, *args: Any, **kwargs: Any) -> GoalState:
        with self._mutation_lock():
            return self._approve_proposal_locked(goal_id, *args, **kwargs)

    def _approve_proposal_locked(self, goal_id: str, step_id: str, proposal_hash: str) -> GoalState:
        goal = self.load_goal(goal_id)
        if goal.status == "completed" or goal.phase == "completed":
            raise ValueError("goal_completed")
        if goal.status == "blocked" or goal.phase == "blocked":
            raise ValueError("goal_blocked")
        proposal = self._load_proposal(goal.goal_id)
        if proposal.step_id != step_id:
            raise ProposalApprovalError("proposal_hash_mismatch")
        if proposal.consumed_at_unix is not None or proposal.approved_at_unix is not None:
            raise ProposalApprovalError("proposal_already_consumed")
        if goal.pending_step_id != step_id:
            raise ProposalApprovalError("proposal_hash_mismatch")
        if time.time() >= proposal.expires_at_unix:
            raise ProposalApprovalError("proposal_expired")
        if proposal.proposal_hash != proposal_hash:
            raise ProposalApprovalError("proposal_hash_mismatch")

        self._write_proposal(proposal.mark_approved())
        updated = replace(goal, phase="running", approved_step_id=step_id)
        self._write_goal(updated)
        self.append_public_event(goal.goal_id, "proposal_approved", {"step_id": step_id, "proposal_hash": proposal_hash})
        return self.load_goal(goal.goal_id)

    def acknowledge_data_preflight_review(self, goal_id: str, *args: Any, **kwargs: Any) -> PublicEventEnvelope:
        with self._mutation_lock():
            return self._acknowledge_data_preflight_review_locked(goal_id, *args, **kwargs)

    def _acknowledge_data_preflight_review_locked(self, goal_id: str, *, reason: str) -> PublicEventEnvelope:
        goal = self.load_goal(goal_id)
        if goal.status == "completed" or goal.phase == "completed":
            raise ValueError("goal_completed")
        if goal.status == "blocked" or goal.phase == "blocked":
            raise ValueError("goal_blocked")
        latest_preflight = self._latest_public_data_preflight_event(goal_id)
        if latest_preflight is None:
            raise ValueError("data_preflight_required")
        public_card = latest_preflight["public_payload"]["public_card"]
        if str(public_card.get("status", "")) != "needs_review":
            raise ValueError("data_preflight_review_not_required")
        cleaned_reason = reason.strip()
        if not cleaned_reason:
            raise ValueError("review_reason_required")
        return self.append_public_event(
            goal_id,
            "data_preflight_review_acknowledged",
            {
                "preflight_event_id": str(latest_preflight["event_id"]),
                "preflight_status": "needs_review",
                "reason": cleaned_reason,
            },
        )

    def consume_approved_step(self, goal_id: str, *args: Any, **kwargs: Any) -> StepProposal:
        with self._mutation_lock():
            return self._consume_approved_step_locked(goal_id, *args, **kwargs)

    def _consume_approved_step_locked(self, goal_id: str, step_id: str) -> StepProposal:
        goal = self.load_goal(goal_id)
        proposal = self.get_approved_step(goal_id, step_id)
        consumed = proposal.mark_consumed()
        self._write_proposal(consumed)
        self._write_goal(replace(goal, phase="running", pending_step_id=None, approved_step_id=None))
        self.append_public_event(goal.goal_id, "step_started", {"step_id": step_id})
        return consumed

    def get_approved_step(
        self,
        goal_id: str,
        step_id: str,
        proposal_hash: str | None = None,
    ) -> StepProposal:
        goal = self.load_goal(goal_id)
        if goal.status == "completed" or goal.phase == "completed":
            raise ValueError("goal_completed")
        if goal.status == "blocked" or goal.phase == "blocked":
            raise ValueError("goal_blocked")
        proposal = self._load_proposal(goal.goal_id)
        if proposal.step_id != step_id:
            raise ProposalApprovalError("proposal_hash_mismatch")
        if proposal_hash is not None and proposal.proposal_hash != proposal_hash:
            raise ProposalApprovalError("proposal_hash_mismatch")
        if proposal.consumed_at_unix is not None:
            raise ProposalApprovalError("proposal_already_consumed")
        if goal.approved_step_id != step_id or proposal.approved_at_unix is None:
            raise ProposalApprovalError("approval_required")
        # [SECURITY][Risk:High][Scope:approval_execution_ttl]
        # Optional execution-time TTL (M-13): an approved step that was never run
        # should not stay executable forever. Opt-in via env so the default (and
        # the retry-after-resume flow) is unchanged; production can bound the
        # window between approval and execution.
        exec_ttl = _approval_exec_ttl_seconds()
        # Skip the TTL while the step is paused waiting for the local LLM: that is
        # a system-not-ready pause, not operator delay, and the run handler retries
        # it. Counting it would expire a legitimately-approved step and deadlock
        # (re-approval is rejected as already-approved). The TTL still bounds the
        # approval -> first execution window (phase is "running" then).
        if (
            exec_ttl is not None
            and goal.phase != "waiting_for_llm"
            and time.time() > proposal.approved_at_unix + exec_ttl
        ):
            raise ProposalApprovalError("approval_execution_expired")
        return proposal

    def resume_goal(self, goal_id: str, *args: Any, **kwargs: Any) -> GoalState:
        with self._mutation_lock():
            return self._resume_goal_locked(goal_id, *args, **kwargs)

    def _resume_goal_locked(self, goal_id: str, *, target_phase: str, reason: str) -> GoalState:
        goal = self.load_goal(goal_id)
        if goal.phase != "blocked" or goal.status != "blocked":
            raise ValueError("goal_not_blocked")
        if target_phase not in RESUME_TARGET_PHASES:
            raise ValueError("invalid_resume_target")
        if target_phase == "waiting_approval" and not goal.pending_step_id:
            raise ValueError("approval_required")
        if target_phase == "running" and not goal.approved_step_id:
            raise ValueError("approval_required")

        event_payload = {
            "target_phase": target_phase,
            "reason": reason,
            "previous_blocked_reason": goal.blocked_reason or "unknown",
        }
        validate_public_payload(event_payload)
        resumed = replace(goal, status="active", phase=target_phase, blocked_reason=None)
        self._write_goal(resumed)
        self.append_public_event(goal.goal_id, "goal_resumed", event_payload)
        return self.load_goal(goal.goal_id)

    def read_events(self, goal_id: str, *, cursor: int = 0) -> list[dict[str, Any]]:
        if cursor < 0:
            raise ValueError("cursor_must_be_non_negative")
        path = self._events_path(goal_id)
        if not path.exists():
            return []
        events: list[dict[str, Any]] = []
        with path.open("r", encoding="utf-8") as handle:
            for line in handle:
                if not line.strip():
                    continue
                event = json.loads(line)
                if not isinstance(event, dict):
                    raise ValueError(f"invalid_public_event:{goal_id}")
                # [SECURITY][Risk:High][Scope:public_event_stream]
                # The Web UI treats this JSONL stream as its source of truth.
                # Re-validate stored events on read so stale/manual legacy
                # records cannot bypass the release and event-shape contract.
                validate_public_event_dict(event)
                if int(event.get("seq", 0)) > cursor:
                    events.append(event)
        return events

    @staticmethod
    def _atomic_write_text(path: Path, text: str) -> None:
        # [SECURITY][Risk:High][Scope:persistence_durability]
        # Write to a sibling temp file, fsync, then os.replace() — an atomic
        # rename on POSIX — so a crash never leaves a half-written goal/proposal
        # that would desync approval state. Callers hold the goal-store lock.
        tmp = path.with_name(f".{path.name}.tmp-{os.getpid()}")
        try:
            with tmp.open("w", encoding="utf-8") as handle:
                handle.write(text)
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(tmp, path)
        except BaseException:
            tmp.unlink(missing_ok=True)
            raise

    def _write_goal(self, goal: GoalState) -> None:
        payload = goal.to_storage_dict()
        goal_dir = self._goal_dir(goal.goal_id)
        goal_dir.mkdir(parents=True, exist_ok=True)
        self._atomic_write_text(
            goal_dir / "goal.json",
            json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True),
        )

    def _events_path(self, goal_id: str) -> Path:
        return self._goal_dir(goal_id) / "public_events.jsonl"

    def _proposal_path(self, goal_id: str) -> Path:
        return self._goal_dir(goal_id) / "pending_proposal.json"

    def _write_proposal(self, proposal: StepProposal) -> None:
        self._atomic_write_text(
            self._proposal_path(proposal.goal_id),
            json.dumps(proposal.to_public_dict(), ensure_ascii=False, indent=2, sort_keys=True),
        )

    def _load_proposal(self, goal_id: str) -> StepProposal:
        try:
            payload = json.loads(self._proposal_path(goal_id).read_text(encoding="utf-8"))
        except FileNotFoundError as exc:
            raise ProposalApprovalError("approval_required") from exc
        if not isinstance(payload, dict):
            raise ProposalApprovalError("approval_required")
        return StepProposal.from_dict(payload)

    def _latest_public_data_preflight_event(self, goal_id: str) -> dict[str, Any] | None:
        latest: dict[str, Any] | None = None
        for event in self.read_events(goal_id, cursor=0):
            public_payload = event.get("public_payload", {})
            if not isinstance(public_payload, dict):
                continue
            public_card = public_payload.get("public_card")
            if not isinstance(public_card, dict):
                continue
            if public_payload.get("command") != "analyze_data":
                continue
            if public_payload.get("public_output_type") != "DataAnalysisCard":
                continue
            if public_card.get("analysis_type") != "dataset_preflight":
                continue
            latest = event
        return latest

    def _data_preflight_gate_error(self, goal_id: str) -> str | None:
        latest = self._latest_public_data_preflight_event(goal_id)
        if latest is None:
            return "data_preflight_required"
        public_payload = latest.get("public_payload", {})
        public_card = public_payload.get("public_card") if isinstance(public_payload, dict) else {}
        latest_status = str(public_card.get("status", "")) if isinstance(public_card, dict) else ""
        # [AUDIT][Risk:Major][Scope:goal_orchestration]
        # A stale ok preflight must not unlock LLM proposals after a later
        # blocked/failed preflight; the latest released data check is authoritative.
        if latest_status == "ok":
            return None
        if latest_status == "needs_review":
            latest_event_id = str(latest.get("event_id", ""))
            for event in self.read_events(goal_id, cursor=int(latest.get("seq", 0))):
                if event.get("event_type") != "data_preflight_review_acknowledged":
                    continue
                payload = event.get("public_payload", {})
                if isinstance(payload, dict) and payload.get("preflight_event_id") == latest_event_id:
                    return None
            return "data_preflight_review_required"
        return "data_preflight_required"

    def _has_public_data_preflight_card(self, goal_id: str) -> bool:
        return self._data_preflight_gate_error(goal_id) is None

    def _with_latest_preflight_analysis_scope(self, goal_id: str, command_args: dict[str, Any]) -> dict[str, Any]:
        explicit_scope = str(command_args.get("analysis_scope", "")).strip()
        latest = self._latest_public_data_preflight_event(goal_id)
        if latest is None:
            return command_args
        public_payload = latest.get("public_payload", {})
        public_card = public_payload.get("public_card") if isinstance(public_payload, dict) else {}
        if not isinstance(public_card, dict):
            return command_args
        analysis_scope = str(public_card.get("analysis_scope", "")).strip()
        if not analysis_scope:
            return command_args
        if explicit_scope and explicit_scope != analysis_scope:
            # [AUDIT][Risk:Major][Scope:analysis_provenance]
            # Caller-supplied scopes must not override the latest released
            # preflight scope. Otherwise a consistent spoofed scope can make a
            # later report appear internally coherent while referring to a
            # different dataset/run than the authoritative preflight.
            raise ValueError("analysis_scope_mismatch")
        if explicit_scope:
            return command_args
        scoped_args = dict(command_args)
        # [AUDIT][Risk:Major][Scope:analysis_provenance]
        # Deterministic follow-up analyses should stay tied to the current
        # dataset preflight. Without this public scope, final reports can mix
        # metrics or error summaries from another run with the current preflight.
        scoped_args["analysis_scope"] = analysis_scope
        return scoped_args

    def _with_released_evidence_bundle(
        self,
        goal_id: str,
        command_args: dict[str, Any],
        evidence_refs: list[str],
    ) -> dict[str, Any]:
        canonical_args = dict(command_args)
        # [AUDIT][Risk:High][Scope:llm_prompt_provenance]
        # LLM prompts must be grounded in public events already released by PC2.
        # PC1 may request refs, but it must not author the evidence text that is
        # sent to the local LLM.
        refs = self._released_evidence_refs(goal_id, evidence_refs)
        if not refs:
            raise ValueError("insufficient_evidence")
        canonical_args["evidence_bundle"] = make_public_harness_evidence_bundle(refs)
        return canonical_args

    def _released_evidence_refs(self, goal_id: str, evidence_refs: list[str]) -> list[dict[str, str]]:
        requested = {str(ref).strip() for ref in evidence_refs if str(ref).strip()}
        resolved_requested: set[str] = set()
        released_refs: list[dict[str, str]] = []
        seen: set[tuple[str, str]] = set()

        def add_ref(
            ref_id: str,
            ref_type: str,
            summary: str,
            *,
            matched_refs: set[str],
            source_event_id: str,
        ) -> None:
            clean_id = ref_id.strip()
            clean_type = ref_type.strip()
            clean_summary = summary.strip()
            clean_source_event_id = source_event_id.strip()
            if not clean_id or not clean_type or not clean_summary:
                return
            key = (clean_id, clean_type)
            if key in seen:
                return
            seen.add(key)
            ref = {"id": clean_id, "type": clean_type, "summary": clean_summary}
            if clean_source_event_id:
                # [AUDIT][Risk:Major][Scope:llm_prompt_provenance]
                # Final report assembly needs the immutable public event that
                # produced each evidence ref. `card_id` is intentionally reused
                # across reruns, so it cannot prove which analysis revision an
                # LLM event was grounded in.
                ref["source_event_id"] = clean_source_event_id
            released_refs.append(ref)
            resolved_requested.update(ref for ref in matched_refs if ref in requested)

        # [AUDIT][Risk:Major][Scope:llm_prompt_provenance]
        # Reused public card IDs such as `dataset-preflight` are expected in a
        # rerun loop. Scan newest first so the LLM prompt is grounded in the
        # latest released aggregate analysis, not a stale earlier card.
        for event in reversed(self.read_events(goal_id, cursor=0)):
            event_id = str(event.get("event_id", ""))
            public_payload = event.get("public_payload", {})
            if not isinstance(public_payload, dict):
                continue

            public_card = public_payload.get("public_card")
            if isinstance(public_card, dict):
                card_id = str(public_card.get("card_id", ""))
                matched_refs = {ref for ref in (card_id, event_id) if ref in requested}
                if matched_refs:
                    add_ref(
                        card_id or event_id,
                        "DataAnalysisCard",
                        str(public_card.get("summary", "")),
                        matched_refs=matched_refs,
                        source_event_id=event_id,
                    )

            if event.get("event_type") == "data_preflight_review_acknowledged" and event_id in requested:
                reason = str(public_payload.get("reason", ""))
                add_ref(
                    event_id,
                    "PublicEventEnvelope",
                    f"Data preflight review acknowledged: {reason}",
                    matched_refs={event_id},
                    source_event_id=event_id,
                )

            if event.get("event_type") == "llm_public_event" and event_id in requested:
                public_event = public_payload.get("public_event")
                if isinstance(public_event, dict):
                    add_ref(
                        event_id,
                        "PublicEventEnvelope",
                        str(public_event.get("text", "")),
                        matched_refs={event_id},
                        source_event_id=event_id,
                    )
        if requested.difference(resolved_requested):
            raise ValueError("insufficient_evidence")
        return released_refs

    def _goal_dir(self, goal_id: str) -> Path:
        if not GOAL_ID_RE.fullmatch(goal_id):
            raise ValueError(f"invalid_goal_id:{goal_id}")
        path = (self.root / goal_id).resolve()
        # [SECURITY][Risk:High][Scope:goal_storage]
        # Goal IDs are externally supplied by PC1 reads. Keep the regex and
        # resolved-path check together so encoded traversal cannot reach
        # private PC2 files.
        try:
            path.relative_to(self.root)
        except ValueError as exc:
            raise ValueError(f"invalid_goal_id:{goal_id}") from exc
        return path
