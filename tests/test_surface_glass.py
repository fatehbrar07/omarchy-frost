"""Unit tests for reversible background-only translucency (surface_glass.py)."""

from pathlib import Path
import os
import sys
import tempfile
import tomllib
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import surface_glass  # noqa: E402


class SurfaceGlassTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.env = {
            "XDG_STATE_HOME": str(self.root / "state"),
            "XDG_CONFIG_HOME": str(self.root / "config"),
        }
        self.tdir = self.root / "state/omarchy/current/theme"
        self.tdir.mkdir(parents=True)
        (self.tdir / "foot.ini").write_text("[colors-dark]\nbackground=201c2b\nblur=yes\n")
        (self.tdir / "kitty.conf").write_text("background #201c2b\ndynamic_background_opacity yes")
        (self.tdir / "alacritty.toml").write_text('[colors.primary]\nbackground = "#201c2b"\n')
        (self.tdir / "ghostty.conf").write_text("background = #201c2b\n")

    def test_apply_idempotent_toml_and_restore(self):
        with patch.dict(os.environ, self.env, clear=False):
            orig = {k: p.read_text() if p.exists() else None for k, p in surface_glass.targets().items()}
            surface_glass.apply(0.64)
            foot_text = (self.tdir / "foot.ini").read_text()
            self.assertIn("[colors-dark]\n# frost-glass begin\nalpha=0.64\n# frost-glass end\n", foot_text)
            self.assertIn("blur=yes", foot_text)
            self.assertIn("background_opacity 0.64", (self.tdir / "kitty.conf").read_text())
            parsed = tomllib.loads((self.tdir / "alacritty.toml").read_text())
            self.assertEqual(parsed["window"]["opacity"], 0.64)
            self.assertIn("background-opacity = 0.64", (self.tdir / "ghostty.conf").read_text())
            gtk_css = self.root / "config/gtk-4.0/gtk.css"
            self.assertIn("rgba(32, 28, 43, 0.64)", gtk_css.read_text())

            # Re-applying the same value is a no-op; switching replaces cleanly.
            self.assertEqual(surface_glass.apply(0.64), [])
            surface_glass.apply(0.88)
            self.assertEqual((self.tdir / "kitty.conf").read_text().count("frost-glass begin"), 1)
            self.assertIn("background_opacity 0.88", (self.tdir / "kitty.conf").read_text())

            # Clearing restores every original file byte-for-byte, including missing trailing newline.
            surface_glass.apply(None)
            for kind, path in surface_glass.targets().items():
                if orig[kind] is None:
                    self.assertEqual(path.read_text(), "")
                else:
                    self.assertEqual(path.read_text(), orig[kind], kind)

    def test_snapshot_restore_and_symlink_safety(self):
        with patch.dict(os.environ, self.env, clear=False):
            secret = self.root / "outside.ini"
            secret.write_text("keep")
            foot = self.tdir / "foot.ini"
            foot.unlink()
            foot.symlink_to(secret)
            snap = surface_glass.snapshot()
            surface_glass.apply(0.76)
            self.assertEqual(secret.read_text(), "keep")
            gtk_css = self.root / "config/gtk-4.0/gtk.css"
            self.assertTrue(gtk_css.exists())
            surface_glass.restore(snap)
            self.assertFalse(gtk_css.exists())


if __name__ == "__main__":
    unittest.main()
