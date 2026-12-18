"""Isolated end-to-end CLI and installer tests, with fake desktop IPC."""
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]


class FrostTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name)
        self.config = self.home / ".config/hypr"
        self.config.mkdir(parents=True)
        self.toggles = self.home / ".local/state/omarchy/toggles/hypr"
        self.lua = self.toggles / "zz-frost.lua"
        self.mode = self.home / "mode"
        self.mode.write_text("opaque")
        self.env = dict(HOME=tmp.name, PATH=tmp.name + ":/usr/bin:/bin",
                        HYPRLAND_INSTANCE_SIGNATURE="test")
        (self.config / "hyprland.lua").write_text('require("default.hypr.toggles")\n')
        self.stub("hyprctl", """
case "$*" in
    reload) echo ok ;;
    "-j configerrors")
        if test -f "$HOME/reject" && grep -q 'glass mist' "$HOME"/.local/state/omarchy/toggles/hypr/zz-frost.lua; then
            echo '["existing", "bad animation"]'
        else echo '["existing"]'; fi ;;
    "-j getoption decoration:rounding") echo '{"int":18}' ;;
    *) exit 2 ;;
esac""")
        self.stub("omarchy-hyprland-window-transparency", """
if test $# -eq 0; then cat "$HOME/mode"; else printf %s "$1" > "$HOME/mode"; fi""")

    def stub(self, name, code):
        stub = self.home / name
        stub.write_text("#!/bin/sh\nset -eu\n" + code + "\n")
        stub.chmod(0o755)

    def cli(self, *args, fail=False, name="frost"):
        result = subprocess.run([ROOT / name, *args], env=self.env, text=True, capture_output=True)
        self.assertEqual(result.returncode != 0, fail, result.stderr or result.stdout)
        return (result.stderr if fail else result.stdout).strip()

    def test_cycle_restore(self):
        self.assertEqual(self.cli("status"), "off")
        self.assertFalse(self.toggles.exists())
        for profile in ["frost", "mist", "ink"]:
            self.assertEqual(self.cli("cycle"), profile)
            self.assertEqual(self.mode.read_text(), "glassy")
            self.assertIn("1 override", self.lua.read_text())
        self.assertEqual(self.cli("cycle"), "off")
        self.assertFalse(self.lua.exists())
        self.assertEqual(self.mode.read_text(), "opaque")
        self.assertEqual(self.cli("off"), "off")

    def test_external_change(self):
        self.cli("toggle")
        self.mode.write_text("transparent")
        self.cli("toggle")
        self.assertEqual(self.mode.read_text(), "transparent")

    def test_rollback(self):
        (self.home / "reject").touch()
        self.assertIn("bad animation", self.cli("mist", fail=True))
        self.assertEqual(self.mode.read_text(), "opaque")
        self.assertFalse(self.lua.exists())
        self.cli("ink")
        before = self.lua.read_bytes()
        self.cli("mist", fail=True)
        self.assertEqual(self.lua.read_bytes(), before)

    def test_legacy_install(self):
        (self.config / "hyprland.lua").unlink()
        conf = self.config / "hyprland.conf"
        content = "source = ~/.local/state/omarchy/toggles/hypr/*.conf\n"
        conf.write_text(content)
        self.cli(name="install")
        target = self.lua.with_suffix(".conf")
        self.assertIn("match:class .*", target.read_text())
        self.assertEqual(conf.read_text(), content)
        self.assertEqual(self.mode.read_text(), "opaque")
        self.cli("--remove", name="install")
        self.assertFalse(target.exists())

    def test_widget_install(self):
        self.stub("omarchy-plugin-validate", 'test -f "$1/Frost.qml"')
        self.stub("omarchy-plugin-list", """echo '[{"id":"frost.glass"}]'""")
        self.stub("omarchy-shell", 'test "$*" = "shell rescanPlugins"')
        self.stub("omarchy-plugin-enable", 'test "$*" = "frost.glass --section right"')
        self.stub("omarchy-plugin-remove", 'test "$*" = "frost.glass --yes"')
        for _ in range(2):
            self.cli(name="install")
        widget = self.home / ".config/omarchy/plugins/frost.glass"
        self.assertEqual(self.cli("status", name=widget / "frost"), "frost")
        self.cli("--remove", name="install")
        self.assertEqual(self.mode.read_text(), "opaque")

    def test_refuse_foreign_data(self):
        self.toggles.mkdir(parents=True)
        self.lua.write_text("mine")
        self.cli("ink", fail=True)
        self.assertEqual(self.lua.read_text(), "mine")
        self.lua.unlink()
        self.lua.symlink_to(self.mode)
        self.cli("off", fail=True)
        self.assertTrue(self.lua.is_symlink())

    def test_no_session(self):
        del self.env["HYPRLAND_INSTANCE_SIGNATURE"]
        self.cli("frost", fail=True)
        self.assertFalse(self.lua.exists())

    def test_no_loader(self):
        (self.config / "hyprland.lua").write_text('-- require("default.hypr.toggles")')
        self.cli("toggle", fail=True)
        self.assertFalse(self.toggles.exists())


if __name__ == "__main__":
    unittest.main()
