from __future__ import annotations

from pathlib import Path
import sys
import tempfile
import unittest

from pi_agent.resources import runtime_resource_path, runtime_resource_root, web_static_dir


class FrozenResourcePathTests(unittest.TestCase):
    def test_source_resource_paths_exist(self) -> None:
        self.assertTrue((runtime_resource_path("examples", "public_retinamnist_manifest.csv")).is_file())
        self.assertTrue((web_static_dir() / "index.html").is_file())

    def test_pyinstaller_meipass_overrides_source_root(self) -> None:
        had_original = hasattr(sys, "_MEIPASS")
        original = getattr(sys, "_MEIPASS", None)
        with tempfile.TemporaryDirectory() as temp_dir:
            bundle_root = Path(temp_dir).resolve()
            try:
                # [QC][Invariant:frozen_resource_root]
                # A frozen executable must not derive data paths from the build
                # checkout. PyInstaller exposes bundled files under sys._MEIPASS.
                setattr(sys, "_MEIPASS", str(bundle_root))
                self.assertEqual(runtime_resource_root(), bundle_root)
                self.assertEqual(
                    web_static_dir(),
                    bundle_root / "pi_agent" / "web" / "static",
                )
            finally:
                if had_original:
                    setattr(sys, "_MEIPASS", original)
                elif hasattr(sys, "_MEIPASS"):
                    delattr(sys, "_MEIPASS")


if __name__ == "__main__":
    unittest.main()
