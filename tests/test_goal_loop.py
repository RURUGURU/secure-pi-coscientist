from __future__ import annotations

import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from pi_agent.goals.approval import ProposalApprovalError, StepProposal
from pi_agent.goals.store import GoalStore


def _step_result_payload(public_card: dict[str, object], *, step_id: str = "step-abc123def456") -> dict[str, object]:
    return {
        "step_id": step_id,
        "worker_status": "ok",
        "command": "analyze_data",
        "public_output_type": "DataAnalysisCard",
        "public_card": public_card,
    }


class GoalStoreTests(unittest.TestCase):
    def test_create_goal_writes_goal_json(self) -> None:
        with TemporaryDirectory() as temp_dir:
            store = GoalStore(temp_dir)

            goal = store.create_goal(
                title="Fundus secure co-scientist demo",
                objective="Run data analysis and propose one approved step.",
            )

            goal_path = Path(temp_dir) / goal.goal_id / "goal.json"
            self.assertTrue(goal_path.exists())
            saved = json.loads(goal_path.read_text(encoding="utf-8"))
            self.assertEqual(goal.goal_id, saved["goal_id"])
            self.assertEqual("active", saved["status"])
            self.assertEqual("created", saved["phase"])
            self.assertEqual(0, saved["last_public_seq"])

    def test_list_goals_returns_recent_public_goal_states(self) -> None:
        with TemporaryDirectory() as temp_dir:
            store = GoalStore(temp_dir)
            first = store.create_goal("First", "Older objective")
            second = store.create_goal("Second", "Newer objective")
            store.update_goal(first.goal_id, last_private_seq=9)

            first_path = Path(temp_dir) / first.goal_id / "goal.json"
            second_path = Path(temp_dir) / second.goal_id / "goal.json"
            os.utime(first_path, (10, 10))
            os.utime(second_path, (20, 20))

            goals = store.list_goals(limit=10)
            limited = store.list_goals(limit=1)

            self.assertEqual([second.goal_id, first.goal_id], [goal["goal_id"] for goal in goals])
            self.assertEqual([second.goal_id], [goal["goal_id"] for goal in limited])
            self.assertNotIn("last_private_seq", goals[1])
            self.assertEqual(10, goals[1]["updated_at_unix"])

            with self.assertRaises(ValueError):
                store.list_goals(limit=0)

    def test_append_public_event_writes_jsonl_and_reads_by_cursor(self) -> None:
        with TemporaryDirectory() as temp_dir:
            store = GoalStore(temp_dir)
            goal = store.create_goal("Goal", "Objective")

            first = store.append_public_event(
                goal.goal_id,
                "goal_created",
                {"title": "Goal", "objective": "Objective"},
            )
            second = store.append_public_event(goal.goal_id, "step_started", {"step_id": "step-abc123def456"})

            event_path = Path(temp_dir) / goal.goal_id / "public_events.jsonl"
            self.assertTrue(event_path.exists())
            self.assertEqual(1, first.seq)
            self.assertEqual(2, second.seq)

            all_events = store.read_events(goal.goal_id, cursor=0)
            after_first = store.read_events(goal.goal_id, cursor=1)

            self.assertEqual(["goal_created", "step_started"], [event["event_type"] for event in all_events])
            self.assertEqual(["step_started"], [event["event_type"] for event in after_first])

    def test_append_public_event_rejects_unknown_event_type_without_writing_jsonl(self) -> None:
        with TemporaryDirectory() as temp_dir:
            store = GoalStore(temp_dir)
            goal = store.create_goal("Goal", "Objective")

            with self.assertRaises(ValueError):
                store.append_public_event(goal.goal_id, "data_analysis_card", {"summary": "old ad-hoc event"})

            self.assertEqual([], store.read_events(goal.goal_id, cursor=0))

    def test_read_events_rejects_stored_legacy_event_shape(self) -> None:
        with TemporaryDirectory() as temp_dir:
            store = GoalStore(temp_dir)
            goal = store.create_goal("Goal", "Objective")
            event_path = Path(temp_dir) / goal.goal_id / "public_events.jsonl"
            event_path.write_text(
                json.dumps(
                    {
                        "event_id": f"{goal.goal_id}-event-000001",
                        "goal_id": goal.goal_id,
                        "seq": 1,
                        "event_type": "data_analysis_card",
                        "public_payload": {"summary": "legacy ad-hoc event"},
                        "artifact_refs": [],
                    },
                    ensure_ascii=False,
                    sort_keys=True,
                )
                + "\n",
                encoding="utf-8",
            )

            with self.assertRaises(ValueError):
                store.read_events(goal.goal_id, cursor=0)

    def test_invalid_goal_id_cannot_escape_store_root(self) -> None:
        with TemporaryDirectory() as temp_dir:
            store = GoalStore(temp_dir)

            for action in (
                lambda: store.load_goal("../private"),
                lambda: store.append_public_event("../private", "x", {}),
                lambda: store.read_events("../private", cursor=0),
            ):
                with self.subTest(action=action):
                    with self.assertRaises(ValueError):
                        action()

    def test_sensitive_public_event_payload_is_rejected_and_not_written(self) -> None:
        with TemporaryDirectory() as temp_dir:
            store = GoalStore(temp_dir)
            goal = store.create_goal("Goal", "Objective")

            with self.assertRaises(ValueError):
                store.append_public_event(
                    goal.goal_id,
                    "goal_created",
                    {"title": "patient_id: P12345", "objective": "/data/fundus/P12345.png"},
                )

            self.assertEqual([], store.read_events(goal.goal_id, cursor=0))
            reloaded = store.load_goal(goal.goal_id)
            self.assertEqual(0, reloaded.last_public_seq)

    def test_reload_preserves_phase_pending_step_and_event_cursor(self) -> None:
        with TemporaryDirectory() as temp_dir:
            store = GoalStore(temp_dir)
            goal = store.create_goal("Goal", "Objective")
            first = store.append_public_event(
                goal.goal_id,
                "goal_created",
                {"title": "Goal", "objective": "Objective"},
            )
            updated = store.update_goal(
                goal.goal_id,
                phase="waiting_approval",
                pending_step_id="step-001",
                llm_status="available",
            )

            reloaded_store = GoalStore(temp_dir)
            reloaded = reloaded_store.load_goal(goal.goal_id)

            self.assertEqual(updated.goal_id, reloaded.goal_id)
            self.assertEqual("waiting_approval", reloaded.phase)
            self.assertEqual("step-001", reloaded.pending_step_id)
            self.assertEqual("available", reloaded.llm_status)
            self.assertEqual(first.seq, reloaded.last_public_seq)
            self.assertEqual([], reloaded_store.read_events(goal.goal_id, cursor=first.seq))

    def test_step_proposal_hash_is_stable_for_normalized_args(self) -> None:
        first = StepProposal.create(
            goal_id="goal-012345abcdef",
            step_id="step-001",
            command="analyze_data",
            command_args={"manifest_id": "synthetic-demo", "round": 1},
            evidence_refs=["data-inventory"],
            summary="Run a safe data inventory.",
        )
        second = StepProposal.create(
            goal_id="goal-012345abcdef",
            step_id="step-001",
            command="analyze_data",
            command_args={"round": 1, "manifest_id": "synthetic-demo"},
            evidence_refs=["data-inventory"],
            summary="Run a safe data inventory.",
        )

        self.assertEqual(first.normalized_args_hash, second.normalized_args_hash)
        self.assertEqual(first.proposal_hash, second.proposal_hash)

    def test_multi_step_command_args_are_rejected_before_approval(self) -> None:
        with self.assertRaises(ValueError) as caught:
            StepProposal.create(
                goal_id="goal-012345abcdef",
                step_id="step-001",
                command="analyze_data",
                command_args={
                    "steps": [
                        {"command": "analyze_data", "manifest_id": "synthetic-demo"},
                        {"command": "analyze_metrics", "metrics_id": "baseline-metrics"},
                    ]
                },
                evidence_refs=["data-inventory"],
                summary="Run several experiments at once.",
            )

        self.assertEqual("multi_step_proposal_not_allowed", str(caught.exception))

    def test_first_goal_step_must_be_data_preflight(self) -> None:
        with TemporaryDirectory() as temp_dir:
            store = GoalStore(temp_dir)
            goal = store.create_goal("Goal", "Objective")

            with self.assertRaises(ValueError) as caught:
                store.propose_step(
                    goal.goal_id,
                    command="propose_hypothesis",
                    command_args={"goal": "improve aggregate fundus model"},
                    evidence_refs=["manual-note"],
                    summary="Skip directly to hypothesis generation.",
                )

            self.assertEqual("data_preflight_required", str(caught.exception))
            reloaded = store.load_goal(goal.goal_id)
            self.assertEqual("created", reloaded.phase)
            self.assertEqual([], store.read_events(goal.goal_id, cursor=0))

    def test_unknown_command_is_rejected_before_proposal_state_change(self) -> None:
        with TemporaryDirectory() as temp_dir:
            store = GoalStore(temp_dir)
            goal = store.create_goal("Goal", "Objective")

            with self.assertRaises(ValueError) as caught:
                store.propose_step(
                    goal.goal_id,
                    command="train_everything",
                    command_args={"manifest_id": "synthetic-demo"},
                    evidence_refs=["operator-note"],
                    summary="Try an unregistered addon command.",
                )

            self.assertEqual("unknown_worker_command", str(caught.exception))
            reloaded = store.load_goal(goal.goal_id)
            self.assertEqual("created", reloaded.phase)
            self.assertIsNone(reloaded.pending_step_id)
            self.assertEqual([], store.read_events(goal.goal_id, cursor=0))

    def test_lifecycle_commands_are_rejected_before_proposal_state_change(self) -> None:
        for command in ("run_approved_step", "finalize_report"):
            with self.subTest(command=command), TemporaryDirectory() as temp_dir:
                store = GoalStore(temp_dir)
                goal = store.create_goal("Goal", "Objective")

                with self.assertRaises(ValueError) as caught:
                    store.propose_step(
                        goal.goal_id,
                        command=command,
                        command_args={"title": "unsafe direct lifecycle command"},
                        evidence_refs=["operator-note"],
                        summary="Try to propose a lifecycle command through /messages.",
                    )

                self.assertEqual("command_not_proposable", str(caught.exception))
                reloaded = store.load_goal(goal.goal_id)
                self.assertEqual("created", reloaded.phase)
                self.assertIsNone(reloaded.pending_step_id)
                self.assertEqual([], store.read_events(goal.goal_id, cursor=0))

    def test_llm_step_can_be_proposed_after_public_data_preflight_card(self) -> None:
        with TemporaryDirectory() as temp_dir:
            store = GoalStore(temp_dir)
            goal = store.create_goal("Goal", "Objective")
            public_card = {
                "card_id": "dataset-preflight",
                "title": "Dataset preflight",
                "analysis_type": "dataset_preflight",
                "status": "ok",
                "summary": "Dataset preflight passed aggregate checks.",
                "metrics": {"n_rows": 20},
                "tables": [],
                "caveats": [],
                "suppression_applied": False,
            }
            store.append_public_event(
                goal.goal_id,
                "step_result_card",
                _step_result_payload(public_card),
            )

            proposal = store.propose_step(
                goal.goal_id,
                command="propose_hypothesis",
                command_args={
                    "goal": "improve aggregate fundus model",
                    "evidence_bundle": {
                        "cards": [
                            {
                                "type": "DataAnalysisCard",
                                "card_id": "dataset-preflight",
                                "summary": "Dataset preflight passed aggregate checks.",
                                "metrics": {"n_rows": 20},
                            }
                        ]
                    },
                },
                evidence_refs=["dataset-preflight"],
                summary="Generate a hypothesis from the public preflight card.",
            )

            self.assertEqual("propose_hypothesis", proposal.command)
            evidence_bundle = proposal.command_args["evidence_bundle"]
            self.assertEqual("pi_agent_public_harness.v1", evidence_bundle["protocol"])
            self.assertEqual("pc1_pi_orchestrator", evidence_bundle["sender_role"])
            self.assertEqual("pc2_secure_worker_llm", evidence_bundle["receiver_role"])
            self.assertEqual("released_public_evidence_refs", evidence_bundle["exchange_type"])
            self.assertEqual("dataset-preflight", evidence_bundle["refs"][0]["id"])
            self.assertEqual(
                "Dataset preflight passed aggregate checks.",
                evidence_bundle["refs"][0]["summary"],
            )
            self.assertEqual("waiting_approval", store.load_goal(goal.goal_id).phase)

    def test_latest_data_preflight_card_controls_llm_proposals(self) -> None:
        with TemporaryDirectory() as temp_dir:
            store = GoalStore(temp_dir)
            goal = store.create_goal("Goal", "Objective")
            ok_card = {
                "card_id": "dataset-preflight",
                "title": "Dataset preflight",
                "analysis_type": "dataset_preflight",
                "status": "ok",
                "summary": "Dataset preflight passed aggregate checks.",
                "metrics": {"n_rows": 20},
                "tables": [],
                "caveats": [],
                "suppression_applied": False,
            }
            blocked_card = {
                "card_id": "dataset-preflight",
                "title": "Dataset preflight",
                "analysis_type": "dataset_preflight",
                "status": "blocked",
                "summary": "Blocked because later split leakage checks found overlap.",
                "metrics": {"n_rows": 20, "overlap_patient_count": "suppressed"},
                "tables": [],
                "caveats": [],
                "suppression_applied": False,
            }
            for card in (ok_card, blocked_card):
                store.append_public_event(
                    goal.goal_id,
                    "step_result_card",
                    _step_result_payload(card),
                )

            with self.assertRaises(ValueError) as caught:
                store.propose_step(
                    goal.goal_id,
                    command="propose_hypothesis",
                    command_args={
                        "goal": "improve aggregate fundus model",
                        "evidence_bundle": {
                            "cards": [
                                {
                                    "type": "DataAnalysisCard",
                                    "card_id": "dataset-preflight",
                                    "summary": "Use the stale earlier preflight card.",
                                    "metrics": {"n_rows": 20},
                                }
                            ]
                        },
                    },
                    evidence_refs=["dataset-preflight"],
                    summary="Generate a hypothesis from a stale public preflight card.",
                )

            self.assertEqual("data_preflight_required", str(caught.exception))
            self.assertEqual("created", store.load_goal(goal.goal_id).phase)

    def test_llm_evidence_uses_latest_card_when_card_id_is_reused(self) -> None:
        with TemporaryDirectory() as temp_dir:
            store = GoalStore(temp_dir)
            goal = store.create_goal("Goal", "Objective")
            old_card = {
                "card_id": "dataset-preflight",
                "title": "Dataset preflight",
                "analysis_type": "dataset_preflight",
                "status": "ok",
                "summary": "Old dataset preflight from the first aggregate run.",
                "metrics": {"n_rows": 20},
                "tables": [],
                "caveats": [],
                "suppression_applied": False,
            }
            latest_card = {
                "card_id": "dataset-preflight",
                "title": "Dataset preflight",
                "analysis_type": "dataset_preflight",
                "status": "ok",
                "summary": "Latest dataset preflight after the rerun.",
                "metrics": {"n_rows": 24},
                "tables": [],
                "caveats": [],
                "suppression_applied": False,
            }
            latest_event = None
            for card in (old_card, latest_card):
                latest_event = store.append_public_event(
                    goal.goal_id,
                    "step_result_card",
                    _step_result_payload(card),
                )
            self.assertIsNotNone(latest_event)

            proposal = store.propose_step(
                goal.goal_id,
                command="propose_hypothesis",
                command_args={
                    "goal": "improve aggregate fundus model",
                    "evidence_bundle": {
                        "refs": [
                            {
                                "id": "dataset-preflight",
                                "type": "DataAnalysisCard",
                                "summary": "Caller-authored stale evidence must be ignored.",
                            }
                        ]
                    },
                },
                evidence_refs=["dataset-preflight"],
                summary="Generate a hypothesis from the latest public preflight card.",
            )

            refs = proposal.command_args["evidence_bundle"]["refs"]
            self.assertEqual(1, len(refs))
            self.assertEqual("dataset-preflight", refs[0]["id"])
            self.assertEqual("DataAnalysisCard", refs[0]["type"])
            self.assertEqual("Latest dataset preflight after the rerun.", refs[0]["summary"])
            self.assertEqual(latest_event.event_id, refs[0]["source_event_id"])
            self.assertNotIn("Old dataset preflight", str(refs))
            self.assertNotIn("Caller-authored stale evidence", str(refs))

    def test_unresolved_llm_evidence_ref_is_rejected_before_proposal(self) -> None:
        with TemporaryDirectory() as temp_dir:
            store = GoalStore(temp_dir)
            goal = store.create_goal("Goal", "Objective")
            preflight_card = {
                "card_id": "dataset-preflight",
                "title": "Dataset preflight",
                "analysis_type": "dataset_preflight",
                "status": "ok",
                "summary": "Dataset preflight passed aggregate checks.",
                "metrics": {"n_rows": 20},
                "tables": [],
                "caveats": [],
                "suppression_applied": False,
            }
            store.append_public_event(
                goal.goal_id,
                "step_result_card",
                _step_result_payload(preflight_card),
            )

            with self.assertRaises(ValueError) as caught:
                store.propose_step(
                    goal.goal_id,
                    command="propose_hypothesis",
                    command_args={"goal": "improve aggregate fundus model"},
                    evidence_refs=["missing-public-card"],
                    summary="Generate a hypothesis from a missing public ref.",
                )

            self.assertEqual("insufficient_evidence", str(caught.exception))
            self.assertEqual("created", store.load_goal(goal.goal_id).phase)
            event_types = [event["event_type"] for event in store.read_events(goal.goal_id, cursor=0)]
            self.assertNotIn("step_proposed", event_types)
            self.assertNotIn("human_approval_required", event_types)

    def test_deterministic_followup_inherits_latest_preflight_analysis_scope(self) -> None:
        with TemporaryDirectory() as temp_dir:
            store = GoalStore(temp_dir)
            goal = store.create_goal("Goal", "Objective")
            store.append_public_event(
                goal.goal_id,
                "step_result_card",
                _step_result_payload(
                    {
                        "analysis_scope": "dataset:synthetic-demo",
                        "card_id": "dataset-preflight",
                        "title": "Dataset preflight",
                        "analysis_type": "dataset_preflight",
                        "status": "ok",
                        "summary": "Dataset preflight passed aggregate checks.",
                        "metrics": {"n_rows": 20},
                        "tables": [],
                        "caveats": [],
                        "suppression_applied": False,
                    }
                ),
            )

            proposal = store.propose_step(
                goal.goal_id,
                command="analyze_metrics",
                command_args={"metrics_id": "baseline-metrics"},
                evidence_refs=["dataset-preflight"],
                summary="Summarize metrics for the current preflight scope.",
            )

            self.assertEqual("dataset:synthetic-demo", proposal.command_args["analysis_scope"])

    def test_deterministic_followup_rejects_mismatched_analysis_scope(self) -> None:
        with TemporaryDirectory() as temp_dir:
            store = GoalStore(temp_dir)
            goal = store.create_goal("Goal", "Objective")
            store.append_public_event(
                goal.goal_id,
                "step_result_card",
                _step_result_payload(
                    {
                        "analysis_scope": "dataset:synthetic-demo",
                        "card_id": "dataset-preflight",
                        "title": "Dataset preflight",
                        "analysis_type": "dataset_preflight",
                        "status": "ok",
                        "summary": "Dataset preflight passed aggregate checks.",
                        "metrics": {"n_rows": 20},
                        "tables": [],
                        "caveats": [],
                        "suppression_applied": False,
                    }
                ),
            )

            with self.assertRaises(ValueError) as caught:
                store.propose_step(
                    goal.goal_id,
                    command="analyze_metrics",
                    command_args={"metrics_id": "baseline-metrics", "analysis_scope": "dataset:spoofed-v2"},
                    evidence_refs=["dataset-preflight"],
                    summary="Try to summarize metrics under a mismatched scope.",
                )

            self.assertEqual("analysis_scope_mismatch", str(caught.exception))
            reloaded = store.load_goal(goal.goal_id)
            event_types = [event["event_type"] for event in store.read_events(goal.goal_id, cursor=0)]
            self.assertEqual("created", reloaded.phase)
            self.assertNotIn("step_proposed", event_types)
            self.assertNotIn("human_approval_required", event_types)

    def test_partially_unresolved_llm_evidence_refs_are_rejected_before_proposal(self) -> None:
        with TemporaryDirectory() as temp_dir:
            store = GoalStore(temp_dir)
            goal = store.create_goal("Goal", "Objective")
            preflight_card = {
                "card_id": "dataset-preflight",
                "title": "Dataset preflight",
                "analysis_type": "dataset_preflight",
                "status": "ok",
                "summary": "Dataset preflight passed aggregate checks.",
                "metrics": {"n_rows": 20},
                "tables": [],
                "caveats": [],
                "suppression_applied": False,
            }
            store.append_public_event(
                goal.goal_id,
                "step_result_card",
                _step_result_payload(preflight_card),
            )

            with self.assertRaises(ValueError) as caught:
                store.propose_step(
                    goal.goal_id,
                    command="propose_hypothesis",
                    command_args={"goal": "improve aggregate fundus model"},
                    evidence_refs=["dataset-preflight", "missing-public-card"],
                    summary="Generate a hypothesis from one valid and one missing public ref.",
                )

            self.assertEqual("insufficient_evidence", str(caught.exception))
            self.assertEqual("created", store.load_goal(goal.goal_id).phase)
            event_types = [event["event_type"] for event in store.read_events(goal.goal_id, cursor=0)]
            self.assertNotIn("step_proposed", event_types)
            self.assertNotIn("human_approval_required", event_types)

    def test_needs_review_preflight_requires_acknowledgement_before_llm_proposal(self) -> None:
        with TemporaryDirectory() as temp_dir:
            store = GoalStore(temp_dir)
            goal = store.create_goal("Goal", "Objective")
            review_card = {
                "card_id": "dataset-preflight",
                "title": "Dataset preflight",
                "analysis_type": "dataset_preflight",
                "status": "needs_review",
                "summary": "Dataset preflight found duplicate hashes that need operator review.",
                "metrics": {"n_rows": 20, "cross_split_duplicate_hash_count": "suppressed"},
                "tables": [],
                "caveats": ["Duplicate hashes require review before hypothesis generation."],
                "suppression_applied": False,
            }
            store.append_public_event(
                goal.goal_id,
                "step_result_card",
                _step_result_payload(review_card),
            )

            with self.assertRaises(ValueError) as caught:
                store.propose_step(
                    goal.goal_id,
                    command="propose_hypothesis",
                    command_args={
                        "goal": "improve aggregate fundus model",
                        "evidence_bundle": {
                            "cards": [
                                {
                                    "type": "DataAnalysisCard",
                                    "card_id": "dataset-preflight",
                                    "summary": "Dataset preflight found duplicate hashes.",
                                    "metrics": {"n_rows": 20},
                                }
                            ]
                        },
                    },
                    evidence_refs=["dataset-preflight"],
                    summary="Generate a hypothesis after unresolved preflight review.",
                )

            self.assertEqual("data_preflight_review_required", str(caught.exception))
            self.assertEqual("created", store.load_goal(goal.goal_id).phase)

    def test_acknowledged_needs_review_preflight_allows_llm_proposal(self) -> None:
        with TemporaryDirectory() as temp_dir:
            store = GoalStore(temp_dir)
            goal = store.create_goal("Goal", "Objective")
            review_card = {
                "card_id": "dataset-preflight",
                "title": "Dataset preflight",
                "analysis_type": "dataset_preflight",
                "status": "needs_review",
                "summary": "Dataset preflight found duplicate hashes that need operator review.",
                "metrics": {"n_rows": 20, "cross_split_duplicate_hash_count": "suppressed"},
                "tables": [],
                "caveats": ["Duplicate hashes require review before hypothesis generation."],
                "suppression_applied": False,
            }
            preflight_event = store.append_public_event(
                goal.goal_id,
                "step_result_card",
                _step_result_payload(review_card),
            )
            review_event = store.acknowledge_data_preflight_review(
                goal.goal_id,
                reason="operator reviewed aggregate duplicate-hash caveat",
            )

            proposal = store.propose_step(
                goal.goal_id,
                command="propose_hypothesis",
                command_args={
                    "goal": "improve aggregate fundus model",
                    "evidence_bundle": {
                        "cards": [
                            {
                                "type": "DataAnalysisCard",
                                "card_id": "dataset-preflight",
                                "summary": "Dataset preflight duplicate hash caveat was acknowledged.",
                                "metrics": {"n_rows": 20},
                            }
                        ]
                    },
                },
                evidence_refs=["dataset-preflight", review_event.event_id],
                summary="Generate a hypothesis after preflight review acknowledgement.",
            )

            self.assertEqual("data_preflight_review_acknowledged", review_event.event_type)
            self.assertEqual(
                preflight_event.event_id,
                review_event.public_payload["preflight_event_id"],
            )
            self.assertEqual("propose_hypothesis", proposal.command)
            self.assertEqual("waiting_approval", store.load_goal(goal.goal_id).phase)

    def test_approve_proposal_succeeds_for_pending_proposal(self) -> None:
        with TemporaryDirectory() as temp_dir:
            store = GoalStore(temp_dir)
            goal = store.create_goal("Goal", "Objective")
            proposal = store.propose_step(
                goal.goal_id,
                command="analyze_data",
                command_args={"manifest_id": "synthetic-demo"},
                evidence_refs=["data-inventory"],
                summary="Run public-safe inventory.",
            )

            updated = store.approve_proposal(goal.goal_id, proposal.step_id, proposal.proposal_hash)
            events = store.read_events(goal.goal_id, cursor=0)

            self.assertEqual("running", updated.phase)
            self.assertEqual(proposal.step_id, updated.approved_step_id)
            self.assertEqual(["step_proposed", "human_approval_required", "proposal_approved"], [e["event_type"] for e in events])

    def test_wrong_proposal_hash_is_rejected_without_state_change(self) -> None:
        with TemporaryDirectory() as temp_dir:
            store = GoalStore(temp_dir)
            goal = store.create_goal("Goal", "Objective")
            proposal = store.propose_step(
                goal.goal_id,
                command="analyze_data",
                command_args={"manifest_id": "synthetic-demo"},
                evidence_refs=["data-inventory"],
                summary="Run public-safe inventory.",
            )

            with self.assertRaises(ProposalApprovalError) as caught:
                store.approve_proposal(goal.goal_id, proposal.step_id, "bad-hash")

            self.assertEqual("proposal_hash_mismatch", caught.exception.code)
            reloaded = store.load_goal(goal.goal_id)
            self.assertEqual("waiting_approval", reloaded.phase)
            self.assertIsNone(reloaded.approved_step_id)

    def test_expired_proposal_is_rejected(self) -> None:
        with TemporaryDirectory() as temp_dir:
            store = GoalStore(temp_dir)
            goal = store.create_goal("Goal", "Objective")
            proposal = store.propose_step(
                goal.goal_id,
                command="analyze_data",
                command_args={"manifest_id": "synthetic-demo"},
                evidence_refs=["data-inventory"],
                summary="Run public-safe inventory.",
                expires_in_seconds=0,
            )

            with self.assertRaises(ProposalApprovalError) as caught:
                store.approve_proposal(goal.goal_id, proposal.step_id, proposal.proposal_hash)

            self.assertEqual("proposal_expired", caught.exception.code)

    def test_consumed_proposal_replay_is_rejected(self) -> None:
        with TemporaryDirectory() as temp_dir:
            store = GoalStore(temp_dir)
            goal = store.create_goal("Goal", "Objective")
            proposal = store.propose_step(
                goal.goal_id,
                command="analyze_data",
                command_args={"manifest_id": "synthetic-demo"},
                evidence_refs=["data-inventory"],
                summary="Run public-safe inventory.",
            )
            store.approve_proposal(goal.goal_id, proposal.step_id, proposal.proposal_hash)
            consumed = store.consume_approved_step(goal.goal_id, proposal.step_id)

            with self.assertRaises(ProposalApprovalError) as caught:
                store.consume_approved_step(goal.goal_id, proposal.step_id)

            self.assertEqual(proposal.step_id, consumed.step_id)
            self.assertEqual("proposal_already_consumed", caught.exception.code)

            with self.assertRaises(ProposalApprovalError) as approve_replay:
                store.approve_proposal(goal.goal_id, proposal.step_id, proposal.proposal_hash)
            self.assertEqual("proposal_already_consumed", approve_replay.exception.code)

    def test_step_started_event_is_emitted_only_after_approval_is_consumed(self) -> None:
        with TemporaryDirectory() as temp_dir:
            store = GoalStore(temp_dir)
            goal = store.create_goal("Goal", "Objective")
            proposal = store.propose_step(
                goal.goal_id,
                command="analyze_data",
                command_args={"manifest_id": "synthetic-demo"},
                evidence_refs=["data-inventory"],
                summary="Run public-safe inventory.",
            )

            before_approval = store.read_events(goal.goal_id, cursor=0)
            self.assertNotIn("step_started", [event["event_type"] for event in before_approval])

            store.approve_proposal(goal.goal_id, proposal.step_id, proposal.proposal_hash)
            before_consume = store.read_events(goal.goal_id, cursor=0)
            self.assertNotIn("step_started", [event["event_type"] for event in before_consume])

            store.consume_approved_step(goal.goal_id, proposal.step_id)
            after_consume = store.read_events(goal.goal_id, cursor=0)
            self.assertEqual(
                ["step_proposed", "human_approval_required", "proposal_approved", "step_started"],
                [event["event_type"] for event in after_consume],
            )

    def test_run_approved_step_without_approval_is_rejected(self) -> None:
        with TemporaryDirectory() as temp_dir:
            store = GoalStore(temp_dir)
            goal = store.create_goal("Goal", "Objective")
            proposal = store.propose_step(
                goal.goal_id,
                command="analyze_data",
                command_args={"manifest_id": "synthetic-demo"},
                evidence_refs=["data-inventory"],
                summary="Run public-safe inventory.",
            )

            with self.assertRaises(ProposalApprovalError) as caught:
                store.consume_approved_step(goal.goal_id, proposal.step_id)

            self.assertEqual("approval_required", caught.exception.code)

    def test_unsafe_step_proposal_payload_is_rejected_without_state_change(self) -> None:
        with TemporaryDirectory() as temp_dir:
            store = GoalStore(temp_dir)
            goal = store.create_goal("Goal", "Objective")

            with self.assertRaises(ValueError):
                store.propose_step(
                    goal.goal_id,
                    command="analyze_data",
                    command_args={"manifest_path": "/data/fundus/private.csv"},
                    evidence_refs=["data-inventory"],
                    summary="This should not be public.",
                )

            reloaded = store.load_goal(goal.goal_id)
            self.assertEqual("created", reloaded.phase)
            self.assertIsNone(reloaded.pending_step_id)
            self.assertEqual([], store.read_events(goal.goal_id, cursor=0))

    def test_blocked_goal_rejects_new_proposal_until_explicit_resume(self) -> None:
        with TemporaryDirectory() as temp_dir:
            store = GoalStore(temp_dir)
            goal = store.create_goal("Goal", "Objective")
            store.update_goal(goal.goal_id, status="blocked", phase="blocked", blocked_reason="worker_step_blocked")

            with self.assertRaises(ValueError) as caught:
                store.propose_step(
                    goal.goal_id,
                    command="analyze_data",
                    command_args={"manifest_id": "synthetic-demo"},
                    evidence_refs=["operator-retry"],
                    summary="Try another analysis without resuming the goal.",
                )

            self.assertEqual("goal_blocked", str(caught.exception))
            reloaded = store.load_goal(goal.goal_id)
            self.assertEqual("blocked", reloaded.phase)
            self.assertIsNone(reloaded.pending_step_id)
            self.assertEqual([], store.read_events(goal.goal_id, cursor=0))

    def test_blocked_goal_rejects_pending_proposal_approval_until_resume(self) -> None:
        with TemporaryDirectory() as temp_dir:
            store = GoalStore(temp_dir)
            goal = store.create_goal("Goal", "Objective")
            proposal = store.propose_step(
                goal.goal_id,
                command="analyze_data",
                command_args={"manifest_id": "synthetic-demo"},
                evidence_refs=["data-inventory"],
                summary="Run public-safe inventory.",
            )
            store.update_goal(goal.goal_id, status="blocked", phase="blocked", blocked_reason="worker_unavailable")

            with self.assertRaises(ValueError) as caught:
                store.approve_proposal(goal.goal_id, proposal.step_id, proposal.proposal_hash)

            self.assertEqual("goal_blocked", str(caught.exception))
            reloaded = store.load_goal(goal.goal_id)
            events = store.read_events(goal.goal_id, cursor=0)
            self.assertEqual("blocked", reloaded.phase)
            self.assertIsNone(reloaded.approved_step_id)
            self.assertNotIn("proposal_approved", [event["event_type"] for event in events])

    def test_blocked_goal_rejects_approved_step_access_until_resume(self) -> None:
        with TemporaryDirectory() as temp_dir:
            store = GoalStore(temp_dir)
            goal = store.create_goal("Goal", "Objective")
            proposal = store.propose_step(
                goal.goal_id,
                command="analyze_data",
                command_args={"manifest_id": "synthetic-demo"},
                evidence_refs=["data-inventory"],
                summary="Run public-safe inventory.",
            )
            store.approve_proposal(goal.goal_id, proposal.step_id, proposal.proposal_hash)
            store.update_goal(goal.goal_id, status="blocked", phase="blocked", blocked_reason="worker_unavailable")

            with self.assertRaises(ValueError) as caught:
                store.get_approved_step(goal.goal_id, proposal.step_id, proposal.proposal_hash)

            self.assertEqual("goal_blocked", str(caught.exception))
            reloaded = store.load_goal(goal.goal_id)
            events = store.read_events(goal.goal_id, cursor=0)
            self.assertEqual("blocked", reloaded.phase)
            self.assertEqual(proposal.step_id, reloaded.approved_step_id)
            self.assertNotIn("step_started", [event["event_type"] for event in events])

    def test_completed_goal_rejects_new_proposal_and_data_review_acknowledgement(self) -> None:
        with TemporaryDirectory() as temp_dir:
            store = GoalStore(temp_dir)
            goal = store.create_goal("Goal", "Objective")
            store.append_public_event(
                goal.goal_id,
                "step_result_card",
                _step_result_payload(
                    {
                        "card_id": "dataset-preflight",
                        "title": "Dataset preflight",
                        "analysis_type": "dataset_preflight",
                        "status": "needs_review",
                        "summary": "Dataset preflight found duplicate hashes that need operator review.",
                        "metrics": {"n_rows": 20, "cross_split_duplicate_hash_count": "suppressed"},
                        "tables": [],
                        "caveats": ["Duplicate hashes require review before hypothesis generation."],
                        "suppression_applied": False,
                    }
                ),
            )
            completed = store.update_goal(goal.goal_id, status="completed", phase="completed")

            with self.assertRaises(ValueError) as proposal_error:
                store.propose_step(
                    completed.goal_id,
                    command="analyze_data",
                    command_args={"manifest_id": "synthetic-demo"},
                    evidence_refs=["operator-rerun"],
                    summary="Try to start a new step after completion.",
                )
            self.assertEqual("goal_completed", str(proposal_error.exception))

            with self.assertRaises(ValueError) as ack_error:
                store.acknowledge_data_preflight_review(
                    completed.goal_id,
                    reason="operator reviewed aggregate duplicate-hash caveat after completion",
                )
            self.assertEqual("goal_completed", str(ack_error.exception))

            reloaded = store.load_goal(goal.goal_id)
            events = store.read_events(goal.goal_id, cursor=0)
            self.assertEqual("completed", reloaded.phase)
            self.assertIsNone(reloaded.pending_step_id)
            self.assertNotIn("step_proposed", [event["event_type"] for event in events])
            self.assertNotIn("data_preflight_review_acknowledged", [event["event_type"] for event in events])

    def test_completed_goal_rejects_pending_approval_and_approved_step_access(self) -> None:
        with TemporaryDirectory() as temp_dir:
            store = GoalStore(temp_dir)
            goal = store.create_goal("Goal", "Objective")
            pending = store.propose_step(
                goal.goal_id,
                command="analyze_data",
                command_args={"manifest_id": "synthetic-demo"},
                evidence_refs=["data-inventory"],
                summary="Run public-safe inventory.",
            )
            store.update_goal(goal.goal_id, status="completed", phase="completed")

            with self.assertRaises(ValueError) as approve_error:
                store.approve_proposal(goal.goal_id, pending.step_id, pending.proposal_hash)
            self.assertEqual("goal_completed", str(approve_error.exception))

            reopened = store.update_goal(goal.goal_id, status="active", phase="waiting_approval")
            self.assertEqual("waiting_approval", reopened.phase)
            store.approve_proposal(goal.goal_id, pending.step_id, pending.proposal_hash)
            store.update_goal(goal.goal_id, status="completed", phase="completed")

            with self.assertRaises(ValueError) as run_error:
                store.get_approved_step(goal.goal_id, pending.step_id, pending.proposal_hash)
            self.assertEqual("goal_completed", str(run_error.exception))

            reloaded = store.load_goal(goal.goal_id)
            events = store.read_events(goal.goal_id, cursor=0)
            self.assertEqual("completed", reloaded.phase)
            self.assertNotIn("step_started", [event["event_type"] for event in events])

    def test_blocked_goal_can_resume_to_running_without_changing_approval(self) -> None:
        with TemporaryDirectory() as temp_dir:
            store = GoalStore(temp_dir)
            goal = store.create_goal("Goal", "Objective")
            proposal = store.propose_step(
                goal.goal_id,
                command="analyze_data",
                command_args={"manifest_id": "synthetic-demo"},
                evidence_refs=["data-inventory"],
                summary="Run public-safe inventory.",
            )
            store.approve_proposal(goal.goal_id, proposal.step_id, proposal.proposal_hash)
            store.update_goal(goal.goal_id, status="blocked", phase="blocked", blocked_reason="worker_unavailable")

            resumed = store.resume_goal(
                goal.goal_id,
                target_phase="running",
                reason="operator restored worker connectivity",
            )
            approved = store.get_approved_step(goal.goal_id, proposal.step_id, proposal.proposal_hash)
            events = store.read_events(goal.goal_id, cursor=0)

            self.assertEqual("active", resumed.status)
            self.assertEqual("running", resumed.phase)
            self.assertIsNone(resumed.blocked_reason)
            self.assertEqual(proposal.step_id, resumed.approved_step_id)
            self.assertEqual(proposal.proposal_hash, approved.proposal_hash)
            self.assertEqual("goal_resumed", events[-1]["event_type"])
            self.assertEqual("running", events[-1]["public_payload"]["target_phase"])

    def test_resume_rejects_non_blocked_goal_and_private_reason(self) -> None:
        with TemporaryDirectory() as temp_dir:
            store = GoalStore(temp_dir)
            goal = store.create_goal("Goal", "Objective")

            with self.assertRaises(ValueError) as active_error:
                store.resume_goal(goal.goal_id, target_phase="running", reason="not blocked")
            self.assertEqual("goal_not_blocked", str(active_error.exception))

            blocked = store.update_goal(goal.goal_id, status="blocked", phase="blocked", blocked_reason="worker_unavailable")
            with self.assertRaises(ValueError):
                store.resume_goal(
                    blocked.goal_id,
                    target_phase="running",
                    reason="fixed /data/fundus/P12345.png",
                )

            reloaded = store.load_goal(goal.goal_id)
            self.assertEqual("blocked", reloaded.phase)
            self.assertEqual("worker_unavailable", reloaded.blocked_reason)


if __name__ == "__main__":
    unittest.main()
