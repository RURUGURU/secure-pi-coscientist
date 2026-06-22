from __future__ import annotations

import argparse

from pi_agent.web.server import run_server


def main() -> int:
    parser = argparse.ArgumentParser(description="Run the local PI Agent co-scientist web demo.")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--output-root", default="runs/coscientist_demo")
    args = parser.parse_args()
    run_server(host=args.host, port=args.port, output_root=args.output_root)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
