#!/usr/bin/env python3
from __future__ import annotations

import argparse
import ast
import csv
import hashlib
from pathlib import Path
import struct
import sys
import urllib.request
import zipfile


RETINAMNIST_URL = "https://zenodo.org/records/10519652/files/retinamnist.npz?download=1"
RETINAMNIST_MD5 = "bd4c0672f1bba3e3a89f0e4e876791e4"
NPY_MAGIC = b"\x93NUMPY"


def _download(url: str, destination: Path) -> None:
    destination.parent.mkdir(parents=True, exist_ok=True)
    with urllib.request.urlopen(url, timeout=120) as response:
        destination.write_bytes(response.read())


def _md5(path: Path) -> str:
    digest = hashlib.md5()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _dtype_itemsize(descr: str) -> int:
    digits = ""
    for char in reversed(descr):
        if char.isdigit():
            digits = char + digits
        else:
            break
    if not digits:
        raise ValueError(f"unsupported_npy_dtype:{descr}")
    return int(digits)


def _parse_npy(raw: bytes) -> tuple[dict[str, object], memoryview]:
    if not raw.startswith(NPY_MAGIC):
        raise ValueError("invalid_npy_magic")
    major = raw[6]
    if major == 1:
        header_len = struct.unpack("<H", raw[8:10])[0]
        offset = 10
    elif major in {2, 3}:
        header_len = struct.unpack("<I", raw[8:12])[0]
        offset = 12
    else:
        raise ValueError(f"unsupported_npy_version:{major}")
    header_text = raw[offset : offset + header_len].decode("latin1").strip()
    header = ast.literal_eval(header_text)
    if not isinstance(header, dict):
        raise ValueError("invalid_npy_header")
    if header.get("fortran_order"):
        raise ValueError("fortran_order_not_supported")
    return header, memoryview(raw)[offset + header_len :]


def _load_labels(npz: zipfile.ZipFile, split: str) -> list[int]:
    raw = npz.read(f"{split}_labels.npy")
    header, data = _parse_npy(raw)
    shape = tuple(int(item) for item in header["shape"])
    descr = str(header["descr"])
    itemsize = _dtype_itemsize(descr)
    if not shape:
        raise ValueError(f"invalid_label_shape:{split}")
    n_rows = shape[0]
    values_per_row = 1
    for dim in shape[1:]:
        values_per_row *= dim
    row_bytes = values_per_row * itemsize
    signed = "i" in descr
    labels: list[int] = []
    for index in range(n_rows):
        start = index * row_bytes
        item = bytes(data[start : start + itemsize])
        labels.append(int.from_bytes(item, byteorder="little", signed=signed))
    return labels


def _load_image_hashes(npz: zipfile.ZipFile, split: str, limit: int) -> list[str]:
    raw = npz.read(f"{split}_images.npy")
    header, data = _parse_npy(raw)
    shape = tuple(int(item) for item in header["shape"])
    descr = str(header["descr"])
    itemsize = _dtype_itemsize(descr)
    if len(shape) < 2:
        raise ValueError(f"invalid_image_shape:{split}")
    n_rows = shape[0]
    values_per_row = 1
    for dim in shape[1:]:
        values_per_row *= dim
    row_bytes = values_per_row * itemsize
    hashes: list[str] = []
    for index in range(min(limit, n_rows)):
        start = index * row_bytes
        row_bytes_view = data[start : start + row_bytes]
        hashes.append(hashlib.sha256(row_bytes_view).hexdigest())
    return hashes


def build_manifest(npz_path: Path, manifest_out: Path, *, max_per_split: int) -> int:
    rows: list[dict[str, str]] = []
    with zipfile.ZipFile(npz_path) as npz:
        for split in ("train", "val", "test"):
            labels = _load_labels(npz, split)
            image_hashes = _load_image_hashes(npz, split, max_per_split)
            for index, image_hash in enumerate(image_hashes):
                # [DATA][Scope:public_fixture]
                # These IDs and paths are synthetic/public smoke-test handles.
                # They intentionally exercise the same manifest columns as a
                # private PC2 registry without writing real PHI or local paths.
                rows.append(
                    {
                        "patient_id": f"retinamnist-{split}-{index:06d}",
                        "image_path": f"medmnist://retinamnist/{split}/{index:06d}",
                        "image_hash": image_hash,
                        "split": split,
                        "label": str(labels[index]),
                    }
                )
    manifest_out.parent.mkdir(parents=True, exist_ok=True)
    with manifest_out.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=["patient_id", "image_path", "image_hash", "split", "label"])
        writer.writeheader()
        writer.writerows(rows)
    return len(rows)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Download public RetinaMNIST and build a small manifest for PC2 smoke.")
    parser.add_argument("--data-dir", default=".cache/public_data", help="Directory for the downloaded .npz file.")
    parser.add_argument("--manifest-out", default="examples/public_retinamnist_manifest.csv")
    parser.add_argument("--max-per-split", type=int, default=25)
    parser.add_argument("--force", action="store_true")
    args = parser.parse_args(argv)

    if args.max_per_split < 5 or args.max_per_split > 500:
        raise SystemExit("max_per_split must be between 5 and 500")

    data_dir = Path(args.data_dir)
    npz_path = data_dir / "retinamnist.npz"
    manifest_out = Path(args.manifest_out)

    if args.force or not npz_path.exists():
        print("retinamnist_download=started")
        _download(RETINAMNIST_URL, npz_path)
    checksum = _md5(npz_path)
    if checksum != RETINAMNIST_MD5:
        print(f"retinamnist_md5=failed expected={RETINAMNIST_MD5} actual={checksum}", file=sys.stderr)
        return 2
    print("retinamnist_md5=ok")

    row_count = build_manifest(npz_path, manifest_out, max_per_split=args.max_per_split)
    print(f"manifest_out={manifest_out}")
    print(f"manifest_rows={row_count}")
    print("retinamnist_manifest=ok")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
