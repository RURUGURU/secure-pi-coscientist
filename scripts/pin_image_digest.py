#!/usr/bin/env python3
"""Resolve, verify, and pin the GPU image by immutable digest (supply-chain H-3).

A mutable tag (``:server-cuda``) can be repointed upstream to a backdoored build
that loads on the next deploy. This tool pins ``LLAMA_CPP_IMAGE`` to
``repo@sha256:<digest>`` and can verify a configured pin still matches the local
image.

Modes:
  (default)   resolve the digest of the configured image and print the pinned
              reference; with --write-env <file> rewrite the LLAMA_CPP_IMAGE line.
  --verify    require the image to be digest-pinned and confirm the local image's
              RepoDigests contain that digest (exit 3 on mismatch).

Docker is shelled out to; if it is unavailable the tool exits 2 with a clear
message. The pure parsing/decision helpers are import-testable.
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess


def is_digest_pinned(image: str) -> bool:
    return "@sha256:" in image


def image_repo(image: str) -> str:
    """Return the repository part of an image ref (no tag, no digest)."""

    ref = image.split("@", 1)[0]
    slash = ref.rfind("/")
    colon = ref.rfind(":")
    if colon > slash:  # a tag follows the final path segment
        ref = ref[:colon]
    return ref


def configured_digest(image: str) -> str:
    """Return the ``sha256:...`` digest already pinned in the ref, or ''."""

    return image.split("@", 1)[1] if "@sha256:" in image else ""


def pinned_reference(image: str, digest: str) -> str:
    digest = digest.strip()
    if not digest.startswith("sha256:"):
        digest = f"sha256:{digest}"
    return f"{image_repo(image)}@{digest}"


def select_repo_digest(repo_digests: list[str], repo: str) -> str | None:
    """From docker RepoDigests (['repo@sha256:..']) pick the digest for repo."""

    for entry in repo_digests:
        if "@" not in entry:
            continue
        entry_repo, digest = entry.split("@", 1)
        if entry_repo == repo:
            return digest
    # Fall back to the first entry if the repo name does not match exactly
    # (e.g. registry-host normalization differences).
    for entry in repo_digests:
        if "@sha256:" in entry:
            return entry.split("@", 1)[1]
    return None


def rewrite_env_image(env_text: str, pinned_ref: str) -> str:
    lines = env_text.splitlines()
    out: list[str] = []
    replaced = False
    for line in lines:
        if line.startswith("LLAMA_CPP_IMAGE="):
            out.append(f"LLAMA_CPP_IMAGE={pinned_ref}")
            replaced = True
        else:
            out.append(line)
    if not replaced:
        out.append(f"LLAMA_CPP_IMAGE={pinned_ref}")
    return "\n".join(out) + ("\n" if env_text.endswith("\n") or not env_text else "")


def _docker_repo_digests(image: str) -> list[str] | None:
    try:
        result = subprocess.run(
            ["docker", "image", "inspect", image, "--format", "{{json .RepoDigests}}"],
            capture_output=True,
            text=True,
            check=False,
        )
    except FileNotFoundError:
        return None
    if result.returncode != 0:
        return []
    try:
        data = json.loads(result.stdout.strip() or "[]")
    except json.JSONDecodeError:
        return []
    return [str(item) for item in data] if isinstance(data, list) else []


def main() -> int:
    parser = argparse.ArgumentParser(description="Resolve/verify the GPU image digest pin.")
    parser.add_argument("--image", default=os.environ.get("LLAMA_CPP_IMAGE", "").strip())
    parser.add_argument("--verify", action="store_true", help="confirm the configured pin matches the local image")
    parser.add_argument("--write-env", default="", help="rewrite LLAMA_CPP_IMAGE in this env file with the pinned ref")
    args = parser.parse_args()

    image = args.image.strip()
    if not image:
        print("image_pin=error")
        print("error=no_image (set LLAMA_CPP_IMAGE or pass --image)")
        return 2

    repo = image_repo(image)
    repo_digests = _docker_repo_digests(image)
    if repo_digests is None:
        print("image_pin=error")
        print("error=docker_not_available")
        return 2

    if args.verify:
        if not is_digest_pinned(image):
            print("image_pin=not_pinned")
            print("error=image_is_not_digest_pinned")
            return 3
        local = select_repo_digest(repo_digests, repo)
        want = configured_digest(image)
        if local is None:
            print(f"repo={repo} configured={want} local=<none>")
            print("image_pin=not_found")
            print(f"error=image_not_present_locally (docker pull {image})")
            return 2
        print(f"repo={repo} configured={want} local={local}")
        if local == want:
            print("image_pin=ok")
            return 0
        print("image_pin=mismatch")
        return 3

    local = select_repo_digest(repo_digests, repo)
    if not local:
        print("image_pin=error")
        print("error=no_local_digest (pull the image first: docker pull " + image + ")")
        return 2
    pinned = pinned_reference(image, local)
    print(f"image_pin=resolved")
    print(f"pinned_reference={pinned}")
    if args.write_env:
        from pathlib import Path

        path = Path(args.write_env)
        new_text = rewrite_env_image(path.read_text(encoding="utf-8"), pinned)
        # Atomic rewrite so a crash never truncates/corrupts the operator env file.
        tmp = path.with_name(f".{path.name}.tmp-{os.getpid()}")
        try:
            with tmp.open("w", encoding="utf-8") as handle:
                handle.write(new_text)
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(tmp, path)
        except BaseException:
            tmp.unlink(missing_ok=True)
            raise
        print(f"wrote={path.name}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
