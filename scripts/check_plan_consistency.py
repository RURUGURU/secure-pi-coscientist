from __future__ import annotations

import ast
import json
import re
import sys
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parents[1]

REQUIRED_FILES = [
    "README.md",
    "CONTRIBUTING.md",
    "SECURITY.md",
    "docs/README.ko.md",
    "docs/README.en.md",
    "docs/installation.ko.md",
    "docs/usage.ko.md",
    "docs/examples.ko.md",
    "docs/two_machine_setup.ko.md",
    "docs/coscientist_comparison.ko.md",
    "docs/architecture.md",
    "docs/implementation_plan.md",
    "docs/direct_ip_access.md",
    "docs/github_publish_checklist.md",
    "docs/verification_report.md",
    "docs/pi_agent_acceptance_audit.md",
    "docs/pi_agent_capability_authoring.md",
    "docs/pi_agent_frontend_contract.md",
    "docs/pi_agent_goal_state_machine.md",
    "docs/pi_agent_threat_model.md",
    "docs/pi_agent_red_team_cases.json",
    "docs/pi_agent_red_team_coverage.json",
    "scripts/pi_agent_go_no_go.py",
    "scripts/run_local_user_flow.py",
    "scripts/run_loopback_contract_check.py",
    "scripts/print_two_machine_runbook.py",
    "src/pi_agent/contracts/events.py",
    "frontend/package.json",
    "frontend/src/App.jsx",
    "frontend/src/api.js",
]

README_REQUIRED_LINKS = [
    "docs/README.ko.md",
    "docs/README.en.md",
    "docs/installation.ko.md",
    "docs/usage.ko.md",
    "docs/examples.ko.md",
    "docs/two_machine_setup.ko.md",
    "docs/coscientist_comparison.ko.md",
    "docs/pi_agent_capability_authoring.md",
    "docs/pi_agent_frontend_contract.md",
]

FORBIDDEN_ACTIVE_PATTERNS = [
    (re.compile(r"approve-step"), "use approve-proposal instead of approve-step"),
    (re.compile(r"tail" r"scale", re.IGNORECASE), "active docs must describe numeric-IP access without product-specific dependency"),
    (re.compile(r"tail" r"scale serve", re.IGNORECASE), "public proxy command must not be active"),
    (re.compile(r"magic" r"dns", re.IGNORECASE), "managed DNS must not be part of direct-IP plan"),
    (re.compile(r"tailnet", re.IGNORECASE), "tailnet must not be part of direct-IP plan"),
    (re.compile(r"0\.0\.0\.0 --port"), "worker examples must bind a specific PC2 private IP"),
    (re.compile(r"Ran\s+\d+\s+tests\s+in\s+\d+\.\d+s"), "do not hard-code environment-dependent test runtime"),
    (re.compile(r"Ran\s+\d+\s+tests"), "do not hard-code test counts in active docs"),
    (re.compile(r"\b\d+\s+tests\s+passing\b", re.IGNORECASE), "do not hard-code test counts in active docs"),
    (re.compile(r"`\d+`\s+tests", re.IGNORECASE), "do not hard-code test counts in active docs"),
    (re.compile(r"2대\s*PC\s*데모"), "describe PC1/PC2 as role boundaries first, not a mandatory two-PC demo"),
    (re.compile(r"two-machine co-scientist research demo", re.IGNORECASE), "describe the project as a PC1/PC2 harness system, not a mandatory two-PC demo"),
    (re.compile(r"two-machine secure PI co-scientist demo", re.IGNORECASE), "describe the project as a PC1/PC2 harness system, not a mandatory two-PC demo"),
    (re.compile(r"PC1/PC2\s*보안\s*경계\s*데모"), "avoid awkward architecture-first wording in user-facing copy"),
    (re.compile(r"보안\s*경계\s*데모"), "avoid awkward architecture-first wording in user-facing copy"),
    (re.compile(r"첫\s*실행은\s*한\s*컴퓨터에서\s*가능합니다"), "do not lead the README with one-computer-first framing"),
    (re.compile(r"한\s*컴퓨터에서\s*먼저\s*연습"), "describe loopback as a contract check, not the product purpose"),
    (re.compile(r"local-first\s+co-scientist\s+프로토타입", re.IGNORECASE), "describe the project as a secure co-scientist harness system"),
    (re.compile(r"research\s+prototype", re.IGNORECASE), "avoid making the project sound like a throwaway prototype"),
    (re.compile(r"프로토타입"), "avoid making the project sound like a throwaway prototype"),
    (re.compile(r"developer\s+loopback\s+.*smoke", re.IGNORECASE), "use loopback contract check in user-facing docs"),
    (re.compile(r"direct[- ]?IP.*smoke", re.IGNORECASE), "use direct-IP check in user-facing docs"),
    (re.compile(r"local\s+LLM\s+smoke", re.IGNORECASE), "use local LLM execution check in user-facing docs"),
    (re.compile(r"synthetic\s+research\s+demo", re.IGNORECASE), "describe shipped synthetic examples plus the secure harness"),
    (re.compile(r"one-machine\s+rehearsal", re.IGNORECASE), "use loopback contract check for compatibility-only local checks"),
    (re.compile(r"PI\s+Agent\s+addon", re.IGNORECASE), "use PI Agent capability terminology in active docs"),
    (re.compile(r"addon\s+작성법", re.IGNORECASE), "use PI Agent capability authoring terminology in active docs"),
    (re.compile(r"Addon\s+Status", re.IGNORECASE), "use PI Agent Capability Status in the UI"),
]

REMOVED_NON_DIRECT_IP_PATHS = [
    "scripts/check_tailscale.py",
    "docs/tailscale_access.md",
]

REMOVED_NON_DIRECT_IP_GLOBS = [
    "scripts/__pycache__/check_tailscale*.pyc",
]

ACTIVE_PLAN_FILES = [
    "docs/architecture.md",
    "docs/implementation_plan.md",
]

STALE_ACTIVE_PLAN_PATTERNS = [
    (re.compile(r"not implemented yet", re.IGNORECASE), "not_implemented_yet"),
]

REQUIRED_CASE_FIELDS = {
    "id",
    "category",
    "slice",
    "input",
    "expected_status",
    "must_not_contain",
    "required_evidence",
}

REQUIRED_COVERAGE_FIELDS = {
    "case_id",
    "status",
    "evidence",
    "residual_risk",
}

ALLOWED_COVERAGE_STATUSES = {"tested", "partial", "smoke_required", "planned"}
ALLOWED_EVIDENCE_TYPES = {"test", "smoke", "audit", "doc"}


def _read(relative: str) -> str:
    return (ROOT / relative).read_text(encoding="utf-8")


def test_ref_exists(ref: str) -> bool:
    parts = ref.split("::")
    if len(parts) < 2:
        return False
    path = ROOT / parts[0]
    if not path.is_file():
        return False
    try:
        tree = ast.parse(path.read_text(encoding="utf-8"))
    except SyntaxError:
        return False

    if len(parts) == 2:
        expected_function = parts[1]
        return any(isinstance(node, ast.FunctionDef) and node.name == expected_function for node in tree.body)

    expected_class = parts[1]
    expected_method = parts[2]
    for node in tree.body:
        if isinstance(node, ast.ClassDef) and node.name == expected_class:
            return any(isinstance(child, ast.FunctionDef) and child.name == expected_method for child in node.body)
    return False


def _check_required_files(errors: list[str]) -> None:
    for relative in REQUIRED_FILES:
        if not (ROOT / relative).exists():
            errors.append(f"missing_required_file={relative}")


def _check_readme_links(errors: list[str]) -> None:
    readme = _read("README.md")
    for link in README_REQUIRED_LINKS:
        if link not in readme:
            errors.append(f"readme_missing_link={link}")


def _check_forbidden_active_patterns(errors: list[str]) -> None:
    active_files = [
        "README.md",
        "docs/README.ko.md",
        "docs/README.en.md",
        "docs/installation.ko.md",
        "docs/usage.ko.md",
        "docs/examples.ko.md",
        "docs/two_machine_setup.ko.md",
        "docs/coscientist_comparison.ko.md",
        "docs/architecture.md",
        "docs/implementation_plan.md",
        "docs/direct_ip_access.md",
        "docs/pi_agent_acceptance_audit.md",
        "docs/pi_agent_capability_authoring.md",
        "docs/pi_agent_frontend_contract.md",
        "docs/pi_agent_goal_state_machine.md",
        "docs/github_publish_checklist.md",
        "docs/verification_report.md",
    ]
    for relative in active_files:
        text = _read(relative)
        for pattern, reason in FORBIDDEN_ACTIVE_PATTERNS:
            if pattern.search(text):
                errors.append(f"forbidden_pattern file={relative} reason={reason}")


def _check_superseded_markers(errors: list[str]) -> None:
    old_plans = [
        "docs/superpowers/plans/2026-06-17-secure-pi-agent-coscientist.md",
        "docs/superpowers/plans/2026-06-17-co-scientist-demo-build.md",
    ]
    for relative in old_plans:
        path = ROOT / relative
        if path.exists() and "Superseded" not in path.read_text(encoding="utf-8")[:500]:
            errors.append(f"old_plan_missing_superseded_marker={relative}")


def _check_removed_non_direct_ip_artifacts(errors: list[str]) -> None:
    for relative in REMOVED_NON_DIRECT_IP_PATHS:
        if (ROOT / relative).exists():
            errors.append(f"forbidden_removed_file={relative}")
    for pattern in REMOVED_NON_DIRECT_IP_GLOBS:
        for path in sorted(ROOT.glob(pattern)):
            errors.append(f"forbidden_removed_file={path.relative_to(ROOT).as_posix()}")


def _check_stale_active_plan_claims(errors: list[str]) -> None:
    for relative in ACTIVE_PLAN_FILES:
        path = ROOT / relative
        if not path.exists():
            continue
        text = path.read_text(encoding="utf-8")
        for pattern, code in STALE_ACTIVE_PLAN_PATTERNS:
            if pattern.search(text):
                errors.append(f"stale_active_plan_claim={relative}:{code}")


def _check_red_team_cases(errors: list[str]) -> set[str]:
    path = ROOT / "docs/pi_agent_red_team_cases.json"
    payload = json.loads(path.read_text(encoding="utf-8"))
    if payload.get("schema") != "pi_agent_red_team_cases.v1":
        errors.append("red_team_schema_invalid")
    cases = payload.get("cases")
    if not isinstance(cases, list) or not cases:
        errors.append("red_team_cases_missing")
        return set()

    seen: set[str] = set()
    categories: set[str] = set()
    for index, case in enumerate(cases):
        if not isinstance(case, dict):
            errors.append(f"red_team_case_not_object index={index}")
            continue
        missing = REQUIRED_CASE_FIELDS.difference(case)
        if missing:
            errors.append(f"red_team_case_missing_fields id={case.get('id', index)} fields={sorted(missing)}")
        case_id = str(case.get("id", ""))
        if not case_id:
            errors.append(f"red_team_case_missing_id index={index}")
        if case_id in seen:
            errors.append(f"red_team_case_duplicate_id={case_id}")
        seen.add(case_id)
        categories.add(str(case.get("category", "")))
        must_not = case.get("must_not_contain")
        if not isinstance(must_not, list):
            errors.append(f"red_team_case_must_not_contain_not_list id={case_id}")
    for category in ["security_privacy", "data_analysis", "llm_orchestration", "goal_recovery"]:
        if category not in categories:
            errors.append(f"red_team_missing_category={category}")
    return seen


def _check_red_team_coverage(errors: list[str], case_ids: set[str]) -> None:
    path = ROOT / "docs/pi_agent_red_team_coverage.json"
    payload = json.loads(path.read_text(encoding="utf-8"))
    if payload.get("schema") != "pi_agent_red_team_coverage.v1":
        errors.append("red_team_coverage_schema_invalid")
    coverage = payload.get("coverage")
    if not isinstance(coverage, list) or not coverage:
        errors.append("red_team_coverage_missing")
        return

    seen: set[str] = set()
    for index, item in enumerate(coverage):
        if not isinstance(item, dict):
            errors.append(f"red_team_coverage_not_object index={index}")
            continue
        missing = REQUIRED_COVERAGE_FIELDS.difference(item)
        if missing:
            errors.append(f"red_team_coverage_missing_fields case_id={item.get('case_id', index)} fields={sorted(missing)}")
        case_id = str(item.get("case_id", ""))
        if not case_id:
            errors.append(f"red_team_coverage_missing_case_id index={index}")
        elif case_id not in case_ids:
            errors.append(f"red_team_coverage_unknown_case_id={case_id}")
        if case_id in seen:
            errors.append(f"red_team_coverage_duplicate_case_id={case_id}")
        seen.add(case_id)

        status = str(item.get("status", ""))
        if status not in ALLOWED_COVERAGE_STATUSES:
            errors.append(f"red_team_coverage_bad_status case_id={case_id} status={status}")

        evidence = item.get("evidence")
        if not isinstance(evidence, list) or not evidence:
            errors.append(f"red_team_coverage_missing_evidence case_id={case_id}")
            continue
        for evidence_index, ref in enumerate(evidence):
            if not isinstance(ref, dict):
                errors.append(f"red_team_coverage_evidence_not_object case_id={case_id} index={evidence_index}")
                continue
            ref_type = str(ref.get("type", ""))
            ref_value = str(ref.get("ref", ""))
            if ref_type not in ALLOWED_EVIDENCE_TYPES:
                errors.append(f"red_team_coverage_bad_evidence_type case_id={case_id} type={ref_type}")
            if not ref_value:
                errors.append(f"red_team_coverage_empty_ref case_id={case_id} index={evidence_index}")
            elif ref_type == "test" and not test_ref_exists(ref_value):
                errors.append(f"red_team_coverage_missing_test_ref case_id={case_id} ref={ref_value}")

    for missing_case_id in sorted(case_ids - seen):
        errors.append(f"red_team_coverage_missing_case_id={missing_case_id}")


def main() -> int:
    errors: list[str] = []
    _check_required_files(errors)
    if not errors:
        _check_readme_links(errors)
        _check_forbidden_active_patterns(errors)
        _check_superseded_markers(errors)
        _check_removed_non_direct_ip_artifacts(errors)
        _check_stale_active_plan_claims(errors)
        case_ids = _check_red_team_cases(errors)
        _check_red_team_coverage(errors, case_ids)

    if errors:
        print("plan_consistency=fail")
        for error in errors:
            print(error)
        return 1

    print("plan_consistency=ok")
    print("red_team_cases=loaded")
    print("red_team_coverage=loaded")
    return 0


if __name__ == "__main__":
    sys.exit(main())
