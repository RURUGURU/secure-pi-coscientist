from __future__ import annotations

import argparse
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile


EXCLUDED_NAMES = {
    ".git",
    ".mypy_cache",
    ".pytest_cache",
    ".runtime",
    "__pycache__",
    "build",
    "dist",
    "node_modules",
    "runs",
}

PUBLIC_LINE_PREFIXES = (
    "plan_consistency=",
    "red_team_cases=",
    "red_team_coverage=",
    "local_user_flow=",
    "web_health=",
    "goal_created=",
    "proposal_created=",
    "proposal_approved=",
    "approved_step_run=",
    "final_report=",
    "public_payload_safe=",
)


def _ignore(_directory: str, names: list[str]) -> set[str]:
    ignored = {name for name in names if name in EXCLUDED_NAMES}
    ignored.update(name for name in names if name.endswith(".pyc"))
    return ignored


def _copy_source(source: Path, target: Path) -> None:
    if not source.exists():
        raise FileNotFoundError("source_not_found")
    shutil.copytree(source, target, ignore=_ignore)


def _public_lines(text: str) -> list[str]:
    lines: list[str] = []
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if line.startswith(PUBLIC_LINE_PREFIXES):
            lines.append(line)
    return lines


def _run_step(name: str, command: list[str], *, cwd: Path, env: dict[str, str]) -> int:
    result = subprocess.run(
        command,
        cwd=cwd,
        env=env,
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        check=False,
    )
    for line in _public_lines(result.stdout):
        print(line)
    if result.returncode != 0:
        print(f"step={name} failed")
        print(f"returncode={result.returncode}")
        for line in _public_lines(result.stderr):
            print(line)
        return result.returncode
    print(f"step={name} ok")
    return 0


def _smoke_checkout(checkout_dir: Path, *, skip_local_flow: bool) -> int:
    env = os.environ.copy()
    env["PYTHONPATH"] = "src"
    steps: list[tuple[str, list[str]]] = [
        ("compileall", [sys.executable, "-m", "compileall", "-q", "src", "scripts"]),
        ("plan_consistency", [sys.executable, "scripts/check_plan_consistency.py"]),
    ]
    if not skip_local_flow:
        steps.append(
            (
                "local_user_flow",
                [
                    sys.executable,
                    "scripts/run_local_user_flow.py",
                    "--self-check",
                    "--web-port",
                    "0",
                    "--output-root",
                    "runs/fresh_checkout_smoke",
                ],
            )
        )
    for name, command in steps:
        exit_code = _run_step(name, command, cwd=checkout_dir, env=env)
        if exit_code != 0:
            return exit_code
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="Run a fresh-checkout smoke for Secure PI Co-Scientist.")
    parser.add_argument("--source", default=".", help="Source checkout to copy. Defaults to the current repository.")
    parser.add_argument("--skip-local-flow", action="store_true", help="Skip the Web UI/worker loopback self-check.")
    args = parser.parse_args()

    source = Path(args.source).resolve()
    print("fresh_checkout_smoke=started")
    print(f"python={sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}")
    with tempfile.TemporaryDirectory(prefix="secure-pi-fresh-") as temp_dir:
        checkout_dir = Path(temp_dir) / "checkout"
        try:
            _copy_source(source, checkout_dir)
        except OSError:
            print("fresh_checkout_smoke=failed")
            print("step=copy_source failed")
            return 2
        print("step=copy_source ok")
        exit_code = _smoke_checkout(checkout_dir, skip_local_flow=args.skip_local_flow)
        if exit_code != 0:
            print("fresh_checkout_smoke=failed")
            return exit_code
        print("fresh_checkout_smoke=ok")
    return 0


if __name__ == "__main__":
    sys.exit(main())
