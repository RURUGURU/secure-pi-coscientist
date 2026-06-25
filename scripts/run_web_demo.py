from __future__ import annotations

import argparse

from pi_agent.web.server import run_server


def main() -> int:
    parser = argparse.ArgumentParser(description="Run the local PI Agent co-scientist web UI.")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--output-root", default="runs/coscientist_demo")
    args = parser.parse_args()
    try:
        run_server(host=args.host, port=args.port, output_root=args.output_root)
    except ValueError as exc:
        if str(exc) == "web_token_required_for_non_loopback_bind":
            print("web_server=failed")
            print("error=web_token_required_for_non_loopback_bind")
            print("Set PI_AGENT_WEB_TOKEN before binding the Web UI to a non-loopback host.")
            return 2
        raise
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
