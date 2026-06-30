#!/usr/bin/env python3
"""Download the open/synthetic evaluation datasets for the poster experiments.

Stdlib-only (matches the repo's no-3rd-party policy). Idempotent: existing files
are skipped unless --force. Every artifact is recorded in data/raw/MANIFEST.json
with its size + sha256 + source URL + license so the released bundle is auditable.

ONLY open / synthetic / license-clean resources are fetched here. Credentialed
resources (MIMIC, ArchEHR-QA, n2c2, SNOMED CT, UMLS) are intentionally NOT
downloaded; see data/README.md for how to add them as a "real-world extension".

Usage:
    python3 data/download_all.py            # download what is missing
    python3 data/download_all.py --force    # re-download everything
    python3 data/download_all.py --only kqa pubmedqa
"""

from __future__ import annotations

import argparse
import base64
import hashlib
import json
import subprocess
import sys
import urllib.request
from pathlib import Path
from typing import Any

DATA_DIR = Path(__file__).resolve().parent
RAW = DATA_DIR / "raw"
REPO = DATA_DIR.parent

UA = "secure-pi-coscientist-poster/1.0 (+https://github.com/RURUGURU/secure-pi-coscientist)"


def _get(url: str, timeout: int = 180) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "*/*"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read()


def _gh_contents_b64(owner_repo: str, path: str, ref: str = "main", timeout: int = 120) -> bytes:
    """Fetch a file via the GitHub contents API (base64) -- robust for repos whose
    raw.githubusercontent endpoint rejects the request (e.g. K-QA returns HTTP 400)."""
    api = f"https://api.github.com/repos/{owner_repo}/contents/{path}?ref={ref}"
    meta = json.loads(_get(api, timeout=timeout).decode("utf-8"))
    enc = meta.get("encoding")
    if enc != "base64" or "content" not in meta:
        raise RuntimeError(f"unexpected_contents_response:{owner_repo}/{path}:{enc}")
    return base64.b64decode(meta["content"])


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _write(dest: Path, data: bytes) -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_bytes(data)


# name -> spec. kind: "raw" (direct GET) | "gh" (contents API) | "retinamnist" (subprocess)
DATASETS: dict[str, dict[str, Any]] = {
    "retinamnist": {
        "kind": "retinamnist",
        "dest": RAW / "retinamnist",
        "license": "CC BY 4.0 (MedMNIST v2)",
        "source": "https://zenodo.org/records/10519652",
        "role": "PC2 source data -> aggregate cards (class balance, split leakage, subgroup AUC)",
    },
    "pubmedqa": {
        "kind": "raw",
        "url": "https://raw.githubusercontent.com/pubmedqa/pubmedqa/master/data/ori_pqal.json",
        "dest": RAW / "pubmedqa" / "ori_pqal.json",
        "license": "MIT",
        "source": "https://github.com/pubmedqa/pubmedqa",
        "role": "shared evidence corpus for K-QA / MedHallu; yes/no/maybe class-balanced cards",
    },
    "kqa": {
        "kind": "gh",
        "owner_repo": "Itaymanes/K-QA",
        "files": [
            ("dataset/questions_w_answers.jsonl", RAW / "kqa" / "questions_w_answers.jsonl"),
            ("dataset/questions.jsonl", RAW / "kqa" / "questions.jsonl"),
            ("dataset/NLI_medical_annotator.csv", RAW / "kqa" / "NLI_medical_annotator.csv"),
        ],
        "license": "MIT",
        "source": "https://github.com/Itaymanes/K-QA",
        "role": "entailment/hallucination eval: Must-Have entailment (coverage) + contradiction (hallucination)",
    },
    "medhallu": {
        "kind": "raw",
        "url": "https://huggingface.co/datasets/UTAustin-AIHealth/MedHallu/resolve/main/pqa_labeled/train-00000-of-00001.parquet",
        "dest": RAW / "medhallu" / "pqa_labeled.parquet",
        "license": "MIT",
        "source": "https://huggingface.co/datasets/UTAustin-AIHealth/MedHallu",
        "role": "binary hallucination-detection benchmark (parquet; parse in the experiments venv)",
    },
}


def _load_manifest() -> dict[str, Any]:
    mpath = RAW / "MANIFEST.json"
    if mpath.exists():
        try:
            return json.loads(mpath.read_text("utf-8"))
        except Exception:
            return {}
    return {}


def _save_manifest(manifest: dict[str, Any]) -> None:
    RAW.mkdir(parents=True, exist_ok=True)
    (RAW / "MANIFEST.json").write_text(
        json.dumps(manifest, indent=2, sort_keys=True) + "\n", "utf-8"
    )


def _record(manifest: dict[str, Any], name: str, spec: dict[str, Any], files: list[Path]) -> None:
    entries = []
    for f in files:
        data = f.read_bytes()
        entries.append({"path": str(f.relative_to(REPO)), "bytes": len(data), "sha256": _sha256(data)})
    manifest[name] = {
        "license": spec["license"],
        "source": spec["source"],
        "role": spec["role"],
        "files": entries,
    }


def fetch(name: str, spec: dict[str, Any], force: bool) -> list[Path]:
    kind = spec["kind"]
    if kind == "retinamnist":
        dest = spec["dest"]
        npz = dest / "retinamnist.npz"
        if npz.exists() and not force:
            print(f"[{name}] skip (exists)")
        else:
            print(f"[{name}] downloading via scripts/download_retinamnist_sample.py ...")
            subprocess.run(
                [
                    sys.executable,
                    str(REPO / "scripts" / "download_retinamnist_sample.py"),
                    "--data-dir", str(dest),
                    "--manifest-out", str(dest / "manifest.csv"),
                    "--max-per-split", "50",
                    *(["--force"] if force else []),
                ],
                check=True,
            )
        return [p for p in (npz, dest / "manifest.csv") if p.exists()]

    if kind == "raw":
        dest = spec["dest"]
        if dest.exists() and not force:
            print(f"[{name}] skip (exists)")
        else:
            print(f"[{name}] downloading {spec['url']} ...")
            _write(dest, _get(spec["url"]))
        return [dest]

    if kind == "gh":
        out: list[Path] = []
        for rel, dest in spec["files"]:
            if dest.exists() and not force:
                print(f"[{name}] skip {dest.name} (exists)")
            else:
                print(f"[{name}] downloading {rel} via GitHub contents API ...")
                _write(dest, _gh_contents_b64(spec["owner_repo"], rel))
            out.append(dest)
        return out

    raise ValueError(f"unknown_kind:{kind}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--force", action="store_true")
    parser.add_argument("--only", nargs="*", choices=sorted(DATASETS), help="subset to fetch")
    args = parser.parse_args(argv)

    names = args.only or list(DATASETS)
    manifest = _load_manifest()
    failures: list[str] = []
    for name in names:
        spec = DATASETS[name]
        try:
            files = fetch(name, spec, args.force)
            _record(manifest, name, spec, files)
            total = sum(f.stat().st_size for f in files)
            print(f"[{name}] ok  ({total/1e6:.2f} MB, {spec['license']})")
        except Exception as exc:  # noqa: BLE001 - report and continue
            print(f"[{name}] FAILED: {exc}", file=sys.stderr)
            failures.append(name)

    _save_manifest(manifest)
    print(f"\nmanifest -> {RAW / 'MANIFEST.json'}")
    if failures:
        print(f"failed: {', '.join(failures)}", file=sys.stderr)
        return 1
    print("all_datasets=ok")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
