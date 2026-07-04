from __future__ import annotations

from pathlib import Path
import sys


def _pyinstaller_bundle_root() -> Path | None:
    bundle_root = getattr(sys, "_MEIPASS", None)
    if not bundle_root:
        return None
    return Path(bundle_root).resolve()


def runtime_resource_root() -> Path:
    """Return the source checkout root or the PyInstaller extraction root."""

    frozen_root = _pyinstaller_bundle_root()
    if frozen_root is not None:
        return frozen_root
    return Path(__file__).resolve().parents[2]


def runtime_resource_path(*parts: str) -> Path:
    return runtime_resource_root().joinpath(*parts)


def web_static_dir() -> Path:
    """Return the built React static directory for source and frozen runs."""

    frozen_root = _pyinstaller_bundle_root()
    if frozen_root is not None:
        return frozen_root / "pi_agent" / "web" / "static"
    return Path(__file__).resolve().parent / "web" / "static"
