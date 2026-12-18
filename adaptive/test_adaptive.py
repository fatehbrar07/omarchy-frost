"""Isolated tests for adaptive/run with fake desktop IPC and temporary homes."""
import importlib.machinery
import importlib.util
import json
import os
from pathlib import Path
import struct
import subprocess
import tempfile
import unittest
import zlib

ADAPTIVE_DIR = Path(__file__).resolve().parent
PLUGIN_ROOT = ADAPTIVE_DIR.parent
RUNNER = ADAPTIVE_DIR / "run"
VESPER = PLUGIN_ROOT / "theme" / "backgrounds" / "Vesper.png"


def load_module():
    loader = importlib.machinery.SourceFileLoader("adaptive_run", str(RUNNER))
    spec = importlib.util.spec_from_loader("adaptive_run", loader)
    mod = importlib.util.module_from_spec(spec)
    loader.exec_module(mod)
    return mod


def make_solid_png(path, width, height, rgb):
    def chunk(kind, data):
        crc = zlib.crc32(kind + data) & 0xFFFFFFFF
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", crc)

    row = b"\x00" + bytes(rgb) * width
    ihdr = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    data = b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr) + chunk(b"IDAT", zlib.compress(row * height)) + chunk(b"IEND", b"")
    path.write_bytes(data)


class AdaptiveTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name)
        self.bin_dir = self.home / "bin"
        self.bin_dir.mkdir()
        self.log = self.home / "calls.log"
        self.state_home = self.home / "state"
        self.config_home = self.home / "config"
        self.env = {
            "HOME": str(self.home),
            "XDG_STATE_HOME": str(self.state_home),
            "XDG_CONFIG_HOME": str(self.config_home),
            "PATH": f"{self.bin_dir}:/usr/bin:/bin",
        }
        self.stub("frost", """
echo "frost $*" >> "$HOME/calls.log"
if [ "$1" = "status" ]; then
    cat "$HOME/frost_status" 2>/dev/null || echo off
else
    printf %s "$1" > "$HOME/frost_status"
    echo "$1"
fi
""")
        self.stub("omarchy-theme-bg-set", """
echo "bg $*" >> "$HOME/calls.log"
""")
        self.stub("systemctl", """
echo "systemctl $*" >> "$HOME/calls.log"
""")
        self.stub("hyprctl", """
echo "hyprctl $*" >> "$HOME/calls.log"
case "$*" in
    "-j version") echo '{"branch":"main","commit":"abc123"}' ;;
    "-j monitors") echo '[{"name":"eDP-1","width":1920,"height":1080,"refreshRate":60.0,"scale":1.0}]' ;;
    "-j clients") echo '[{"class":"kitty"}]' ;;
    "-j configerrors") echo '[]' ;;
    "-j getoption decoration:blur:enabled") echo '{"int":1}' ;;
    "-j getoption decoration:blur:size") echo '{"int":5}' ;;
    "-j getoption decoration:blur:passes") echo '{"int":2}' ;;
    "-j getoption decoration:rounding") echo '{"int":18}' ;;
    "-j getoption animations:enabled") echo '{"int":1}' ;;
    *) exit 2 ;;
esac
""")

    def stub(self, name, code):
        path = self.bin_dir / name
        path.write_text("#!/bin/sh\nset -eu\n" + code + "\n")
        path.chmod(0o755)
        return path

    def cli(self, *args, fail=False, env_extra=None, remove_env=()):
        env = dict(self.env)
        if env_extra:
            env.update(env_extra)
        for key in remove_env:
            env.pop(key, None)
        res = subprocess.run([str(RUNNER), *args], env=env, text=True, capture_output=True)
        self.assertEqual(res.returncode != 0, fail, res.stderr or res.stdout)
        return (res.stderr if fail else res.stdout).strip()

    def test_executable_and_relative_defaults(self):
        self.assertTrue(os.access(RUNNER, os.X_OK))
        mod = load_module()
        self.assertEqual(mod.DEFAULT_WALLPAPER, VESPER.resolve())
        self.assertEqual(mod.DEFAULT_FROST, (PLUGIN_ROOT / "frost").resolve())

    def test_lighting_wrap_and_profile_thresholds(self):
        mod = load_module()
        midnight = mod.lighting_for_hour(0.0)
        near_end = mod.lighting_for_hour(23.999)
        self.assertAlmostEqual(midnight.brightness, near_end.brightness, places=2)
        self.assertAlmostEqual(midnight.gamma, near_end.gamma, places=2)
        self.assertGreater(mod.lighting_for_hour(13.0).brightness, midnight.brightness)
        self.assertEqual(mod.select_profile(0.08), "mist")
        self.assertEqual(mod.select_profile(0.22), "frost")
        self.assertEqual(mod.select_profile(0.45), "ink")
        with self.assertRaises(ValueError):
            mod.select_profile(0.2, low=0.4, high=0.2)

    def test_apply_dry_run_on_vesper_makes_no_live_changes(self):
        night = json.loads(self.cli("apply", "--time", "00:00", "--dry-run", "--json"))
        midday = json.loads(self.cli("apply", "--time", "13:00", "--dry-run", "--json"))
        self.assertEqual(night["profile"], "mist")
        self.assertEqual(midday["profile"], "ink")
        self.assertLess(night["luminance"], midday["luminance"])
        self.assertFalse(self.log.exists())
        self.assertFalse(self.state_home.exists())

    def test_apply_requires_session_unless_dry_run_or_render_only(self):
        msg = self.cli("apply", "--time", "12:00", fail=True)
        self.assertIn("Hyprland session", msg)
        out = self.home / "preview.png"
        data = json.loads(self.cli("apply", "--time", "18:30", "--no-wallpaper", "--no-opacity", "--output", str(out), "--json"))
        self.assertTrue(out.is_file())
        self.assertEqual(data["profile"], "frost")
        self.assertFalse(self.log.exists())

    def test_apply_live_invokes_setter_and_frost_with_skip_unchanged(self):
        env = {"HYPRLAND_INSTANCE_SIGNATURE": "test-sig"}
        frost_stub = self.bin_dir / "frost"
        first = json.loads(
            self.cli("apply", "--time", "00:00", "--frost-bin", str(frost_stub), "--json", env_extra=env)
        )
        self.assertEqual(first["profile"], "mist")
        self.assertTrue(first["wallpaper_applied"])
        self.assertTrue(first["frost"]["applied"])
        self.assertTrue((self.state_home / "omarchy/frost-adaptive/state.json").is_file())

        second = json.loads(
            self.cli(
                "apply",
                "--time",
                "00:00",
                "--frost-bin",
                str(frost_stub),
                "--skip-unchanged",
                "--json",
                env_extra=env,
            )
        )
        self.assertFalse(second["frost"]["applied"])
        calls = self.log.read_text().splitlines()
        self.assertIn(f"bg {self.state_home / 'omarchy/frost-adaptive/wallpaper.png'}", calls)
        self.assertIn("frost mist", calls)
        self.assertEqual(calls.count("frost mist"), 1)

    def test_refuse_overwrite_source_and_symlink(self):
        src = self.home / "src.png"
        make_solid_png(src, 8, 8, (120, 120, 120))
        self.cli("apply", "--wallpaper", str(src), "--output", str(src), "--no-wallpaper", "--no-opacity", fail=True)
        link = self.home / "link.png"
        link.symlink_to(src)
        self.cli("apply", "--wallpaper", str(src), "--output", str(link), "--no-wallpaper", "--no-opacity", fail=True)

    def test_start_and_stop_user_timer(self):
        unit_dir = self.home / "units"
        started = json.loads(
            self.cli("start", "--interval", "10m", "--unit-dir", str(unit_dir), "--json")
        )
        self.assertEqual(started["interval"], "10min")
        service = (unit_dir / "frost-adaptive.service").read_text()
        timer = (unit_dir / "frost-adaptive.timer").read_text()
        self.assertIn("ConditionEnvironment=HYPRLAND_INSTANCE_SIGNATURE", service)
        self.assertIn("apply", service)
        self.assertIn("OnUnitActiveSec=10min", timer)

        self.cli("start", "--interval", "bad", "--unit-dir", str(unit_dir), fail=True)

        stopped = json.loads(
            self.cli("stop", "--unit-dir", str(unit_dir), "--remove-units", "--json")
        )
        self.assertEqual(len(stopped["removed_units"]), 2)
        self.assertFalse((unit_dir / "frost-adaptive.service").exists())
        self.assertFalse((unit_dir / "frost-adaptive.timer").exists())

        calls = self.log.read_text().splitlines()
        self.assertIn("systemctl --user daemon-reload", calls)
        self.assertIn("systemctl --user enable --now frost-adaptive.timer", calls)
        self.assertIn("systemctl --user disable --now frost-adaptive.timer", calls)

    def test_benchmark_offline_and_readonly_hyprland(self):
        offline = json.loads(self.cli("benchmark", "--json"))
        self.assertTrue(offline["read_only"])
        self.assertFalse(offline["hyprland"]["available"])
        self.assertTrue(offline["wallpaper_benchmark"]["ordering_ok"])
        self.assertFalse(self.log.exists())

        online = json.loads(
            self.cli(
                "benchmark",
                "--skip-wallpaper",
                "--ipc-probes",
                "3",
                "--json",
                env_extra={"HYPRLAND_INSTANCE_SIGNATURE": "test-sig"},
            )
        )
        self.assertTrue(online["hyprland"]["available"])
        self.assertTrue(online["hyprland"]["read_only"])
        self.assertEqual(online["hyprland"]["monitor_count"], 1)
        self.assertEqual(online["hyprland"]["ipc_latency"]["probes"], 3)
        self.assertTrue(any("smaller than largest monitor" in w for w in online["hyprland"]["warnings"]))

        allowed_prefixes = (
            "hyprctl -j version",
            "hyprctl -j monitors",
            "hyprctl -j clients",
            "hyprctl -j configerrors",
            "hyprctl -j getoption ",
        )
        hypr_calls = self.log.read_text().splitlines()
        self.assertTrue(hypr_calls)
        for line in hypr_calls:
            self.assertTrue(line.startswith(allowed_prefixes), f"Non-readonly hyprctl call: {line}")

    def test_synthetic_luminance_profiles(self):
        dark = self.home / "dark.png"
        mid = self.home / "mid.png"
        bright = self.home / "bright.png"
        make_solid_png(dark, 16, 16, (10, 10, 10))
        make_solid_png(mid, 16, 16, (70, 70, 70))
        make_solid_png(bright, 16, 16, (210, 210, 210))
        for path, expected in ((dark, "mist"), (mid, "frost"), (bright, "ink")):
            data = json.loads(
                self.cli("apply", "--wallpaper", str(path), "--time", "18:30", "--dry-run", "--json")
            )
            self.assertEqual(data["profile"], expected)


if __name__ == "__main__":
    unittest.main()
