# -*- mode: python ; coding: utf-8 -*-

from pathlib import Path


ROOT = Path(SPECPATH).resolve().parents[1]

datas = [
    (str(ROOT / "examples" / "public_report_artifact.json"), "examples"),
    (str(ROOT / "examples" / "public_retinamnist_manifest.csv"), "examples"),
    (str(ROOT / "examples" / "synthetic_fundus_manifest.csv"), "examples"),
    (str(ROOT / "examples" / "synthetic_metrics.json"), "examples"),
    (str(ROOT / "src" / "pi_agent" / "web" / "static"), "pi_agent/web/static"),
]

a = Analysis(
    [str(ROOT / "scripts" / "run_local_user_flow.py")],
    pathex=[str(ROOT / "src")],
    binaries=[],
    datas=datas,
    hiddenimports=[],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
    noarchive=False,
    optimize=0,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name="secure-pi-coscientist",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=True,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
)
