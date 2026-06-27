#!/usr/bin/env python3
"""Verify the local GGUF model against an expected SHA256 (supply-chain H-3).

The deploy template documents pinning the image by digest and recording the
model checksum in ``LLAMA_CPP_GGUF_SHA256``; this script makes that check
executable so a poisoned/mutated GGUF is caught before serving.

Outputs are public-safe: only file basenames and hashes are printed, never the
private cache path.

Exit codes: 0 = verified (or not pinned, with a warning), 2 = no GGUF found /
bad invocation, 3 = checksum mismatch.
"""

from __future__ import annotations

import argparse
import hashlib
import os
from pathlib import Path


def sha256_file(path: Path, *, chunk: int = 1 << 20) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(chunk), b""):
            digest.update(block)
    return digest.hexdigest()


def main() -> int:
    parser = argparse.ArgumentParser(description="Verify local GGUF integrity against an expected SHA256.")
    parser.add_argument("--cache-dir", default=os.environ.get("HF_CACHE_DIR", ""))
    parser.add_argument("--gguf", default="", help="explicit .gguf path (overrides cache-dir search)")
    parser.add_argument("--expected-sha256", default=os.environ.get("LLAMA_CPP_GGUF_SHA256", "").strip())
    args = parser.parse_args()

    expected = args.expected_sha256.strip().lower()

    if args.gguf:
        candidates = [Path(args.gguf)]
    elif args.cache_dir:
        candidates = sorted(Path(args.cache_dir).rglob("*.gguf"))
    else:
        print("model_integrity=error")
        print("error=no_cache_dir_or_gguf")
        return 2

    candidates = [path for path in candidates if path.is_file()]
    if not candidates:
        print("model_integrity=error")
        print("error=no_gguf_found")
        return 2

    if not expected:
        print("model_integrity=not_pinned")
        for path in candidates:
            print(f"gguf={path.name} sha256={sha256_file(path)}")
        print("hint=set LLAMA_CPP_GGUF_SHA256 to enforce")
        return 0

    matched = False
    for path in candidates:
        digest = sha256_file(path)
        is_match = digest == expected
        matched = matched or is_match
        print(f"gguf={path.name} sha256={digest} match={'true' if is_match else 'false'}")

    if matched:
        print("model_integrity=ok")
        return 0
    print("model_integrity=mismatch")
    return 3


if __name__ == "__main__":
    raise SystemExit(main())
