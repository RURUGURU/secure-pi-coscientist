from __future__ import annotations

import argparse
import sys

from pi_agent.harness.coscientist import run_coscientist_demo


def main() -> int:
    parser = argparse.ArgumentParser(description="Run the local PI Agent co-scientist workflow.")
    parser.add_argument("--case", choices=["safe_demo", "phi_leak"], required=True)
    parser.add_argument("--backend", choices=["llama_cpp"], default="llama_cpp")
    parser.add_argument("--output-root", default="runs/coscientist_demo")
    args = parser.parse_args()

    result = run_coscientist_demo(args.case, args.output_root, args.backend)
    print(result.report.rstrip())
    for name, path in sorted(result.artifact_paths.items()):
        print(f"{name}={path}")
    if result.status == "completed":
        return 0
    if result.status == "llama_cpp_unavailable":
        return 3
    return 2


if __name__ == "__main__":
    sys.exit(main())
