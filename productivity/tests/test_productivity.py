"""Isolated unit and CLI end-to-end tests for productivity/."""
from __future__ import annotations

import json
import os
from pathlib import Path
import struct
import subprocess
import sys
import tempfile
import unittest
import zlib

PROD_DIR = Path(__file__).resolve().parents[1]
RUN_BIN = PROD_DIR / "run"
sys.path.insert(0, str(PROD_DIR))

import previews  # noqa: E402
import search  # noqa: E402
import system  # noqa: E402
import ui  # noqa: E402
import windows  # noqa: E402


def _make_png(path: Path, width: int = 2, height: int = 2) -> None:
    def chunk(tag: bytes, data: bytes) -> bytes:
        crc = zlib.crc32(tag + data) & 0xFFFFFFFF
        return struct.pack("!I", len(data)) + tag + data + struct.pack("!I", crc)

    raw = b"".join(b"\x00" + b"\xef\xc4\xa6" * width for _ in range(height))
    ihdr = struct.pack("!IIBBBBB", width, height, 8, 2, 0, 0, 0)
    png = b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr) + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b"")
    path.write_bytes(png)


def _rects_overlap(a: tuple[int, int, int, int], b: tuple[int, int, int, int]) -> bool:
    ax, ay, aw, ah = a
    bx, by, bw, bh = b
    return ax < bx + bw and ax + aw > bx and ay < by + bh and ay + ah > by


class ProductivityTest(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.bin_dir = self.root / "bin"
        self.bin_dir.mkdir()
        self.home = self.root / "home"
        self.home.mkdir()
        self.cache = self.root / "cache"
        self.env = {
            "HOME": str(self.home),
            "XDG_CACHE_HOME": str(self.cache),
            "XDG_DATA_HOME": str(self.home / ".local/share"),
            "XDG_DATA_DIRS": f"{self.root / 'share'}:/usr/share",
            "PATH": f"{self.bin_dir}:/usr/bin:/bin",
        }
        self._old_env = os.environ.copy()
        os.environ.clear()
        os.environ.update(self.env)
        self.addCleanup(self._restore_env)

    def _restore_env(self) -> None:
        os.environ.clear()
        os.environ.update(self._old_env)

    def _stub(self, name: str, body: str) -> Path:
        p = self.bin_dir / name
        p.write_text("#!/bin/sh\nset -eu\n" + body + "\n", encoding="utf-8")
        p.chmod(0o755)
        return p

    def _run_cli(self, *args: str, fail: bool = False, extra_env: dict[str, str] | None = None) -> subprocess.CompletedProcess[str]:
        env = dict(os.environ)
        if extra_env:
            env.update(extra_env)
        proc = subprocess.run([str(RUN_BIN), *args], env=env, text=True, capture_output=True, timeout=10)
        self.assertEqual(proc.returncode != 0, fail, f"stdout={proc.stdout!r}\nstderr={proc.stderr!r}")
        return proc

    def _sample_snapshot(self) -> dict:
        return {
            "active_workspace_id": 1,
            "active_window_address": "0x111",
            "monitors": [
                {
                    "id": 0,
                    "name": "eDP-1",
                    "x": 0,
                    "y": 0,
                    "width": 2000,
                    "height": 1200,
                    "scale": 1.0,
                    "transform": 0,
                    "reserved": [0, 40, 0, 20],
                    "activeWorkspace": {"id": 1, "name": "1"},
                }
            ],
            "workspaces": [{"id": 1, "name": "1"}, {"id": 2, "name": "2"}],
            "windows": [
                {
                    "address": "0x111",
                    "title": "Editor",
                    "class": "code",
                    "workspace_id": 1,
                    "workspace_name": "1",
                    "monitor_id": 0,
                    "monitor_name": "eDP-1",
                    "at": [10, 50],
                    "size": [900, 1000],
                    "floating": False,
                    "fullscreen": 0,
                    "pinned": False,
                    "mapped": True,
                    "hidden": False,
                    "focus_history_id": 0,
                    "focused": True,
                    "on_active_workspace": True,
                    "occluded": False,
                },
                {
                    "address": "0x222",
                    "title": "Terminal",
                    "class": "foot",
                    "workspace_id": 1,
                    "workspace_name": "1",
                    "monitor_id": 0,
                    "monitor_name": "eDP-1",
                    "at": [920, 50],
                    "size": [900, 500],
                    "floating": False,
                    "fullscreen": 0,
                    "pinned": False,
                    "mapped": True,
                    "hidden": False,
                    "focus_history_id": 1,
                    "focused": False,
                    "on_active_workspace": True,
                    "occluded": False,
                },
                {
                    "address": "0x333",
                    "title": "Notes",
                    "class": "obsidian",
                    "workspace_id": 1,
                    "workspace_name": "1",
                    "monitor_id": 0,
                    "monitor_name": "eDP-1",
                    "at": [920, 560],
                    "size": [900, 500],
                    "floating": True,
                    "fullscreen": 0,
                    "pinned": False,
                    "mapped": True,
                    "hidden": False,
                    "focus_history_id": 2,
                    "focused": False,
                    "on_active_workspace": True,
                    "occluded": False,
                },
                {
                    "address": "0x444",
                    "title": "Browser",
                    "class": "firefox",
                    "workspace_id": 2,
                    "workspace_name": "2",
                    "monitor_id": 0,
                    "monitor_name": "eDP-1",
                    "at": [0, 40],
                    "size": [1920, 1080],
                    "floating": False,
                    "fullscreen": 0,
                    "pinned": False,
                    "mapped": True,
                    "hidden": False,
                    "focus_history_id": 3,
                    "focused": False,
                    "on_active_workspace": False,
                    "occluded": False,
                },
            ],
        }

    def _install_hypr_stub(self) -> Path:
        log = self.root / "hypr.log"
        clients = json.dumps(
            [
                {
                    "address": "0x111",
                    "title": "Editor",
                    "class": "code",
                    "workspace": {"id": 1, "name": "1"},
                    "monitor": 0,
                    "at": [10, 50],
                    "size": [900, 1000],
                    "floating": False,
                    "fullscreen": 0,
                    "pinned": False,
                    "mapped": True,
                    "hidden": False,
                    "focusHistoryID": 0,
                },
                {
                    "address": "0x222",
                    "title": "Overlay",
                    "class": "foot",
                    "workspace": {"id": 1, "name": "1"},
                    "monitor": 0,
                    "at": [200, 200],
                    "size": [400, 300],
                    "floating": True,
                    "fullscreen": 0,
                    "pinned": False,
                    "mapped": True,
                    "hidden": False,
                    "focusHistoryID": 1,
                },
                {
                    "address": "0x444",
                    "title": "Browser",
                    "class": "firefox",
                    "workspace": {"id": 2, "name": "2"},
                    "monitor": 0,
                    "at": [0, 40],
                    "size": [1920, 1080],
                    "floating": False,
                    "fullscreen": 0,
                    "pinned": False,
                    "mapped": True,
                    "hidden": False,
                    "focusHistoryID": 2,
                },
            ]
        )
        monitors = json.dumps(
            [
                {
                    "id": 0,
                    "name": "eDP-1",
                    "x": 0,
                    "y": 0,
                    "width": 1920,
                    "height": 1080,
                    "scale": 1.0,
                    "transform": 0,
                    "reserved": [0, 36, 0, 0],
                    "activeWorkspace": {"id": 1, "name": "1"},
                }
            ]
        )
        workspaces = json.dumps([{"id": 1, "name": "1"}, {"id": 2, "name": "2"}])
        self._stub(
            "hyprctl",
            f"""
case "$*" in
  "-j clients") cat <<'EOF'
{clients}
EOF
    ;;
  "-j monitors") cat <<'EOF'
{monitors}
EOF
    ;;
  "-j workspaces") cat <<'EOF'
{workspaces}
EOF
    ;;
  "-j activeworkspace") echo '{{"id":1,"name":"1"}}' ;;
  "-j activewindow") echo '{{"address":"0x111"}}' ;;
  dispatch*) printf '%s\\n' "$*" >> "{log}"; echo ok ;;
  --batch*) printf '%s\\n' "$*" >> "{log}"; echo ok ;;
  *) exit 2 ;;
esac""",
        )
        os.environ["HYPRLAND_INSTANCE_SIGNATURE"] = "test-sig"
        os.environ["WAYLAND_DISPLAY"] = "wayland-0"
        return log

    def test_desktop_app_parsing_and_exec_stripping(self) -> None:
        apps = self.home / ".local/share/applications"
        apps.mkdir(parents=True)
        (apps / "demo.desktop").write_text(
            "[Desktop Entry]\nType=Application\nName=Frost Term\nComment=Fast terminal\n"
            "Exec=foot --title \"My Term\" %U\nKeywords=shell;cli;\n",
            encoding="utf-8",
        )
        (apps / "hidden.desktop").write_text(
            "[Desktop Entry]\nType=Application\nName=Hidden App\nExec=true\nNoDisplay=true\n",
            encoding="utf-8",
        )
        results = search.search_apps("frost", app_dirs=[apps])
        self.assertEqual(len(results), 1)
        self.assertEqual(results[0].title, "Frost Term")
        self.assertEqual(results[0].meta["argv"], ["foot", "--title", "My Term"])
        self.assertEqual(search.search_apps("Hidden", app_dirs=[apps]), [])

    def test_file_search_and_ranking(self) -> None:
        docs = self.home / "Documents"
        docs.mkdir()
        (docs / "notes.md").write_text("hello", encoding="utf-8")
        nested = docs / "sub" / "notes_dir"
        nested.mkdir(parents=True)
        (nested / "other.txt").write_text("world", encoding="utf-8")
        git_dir = docs / ".git"
        git_dir.mkdir()
        (git_dir / "notes.md").write_text("ignored", encoding="utf-8")
        res = search.search_files("notes", roots=[docs])
        titles = [r.title for r in res]
        self.assertEqual(titles[0], "notes.md")
        self.assertFalse(any(".git" in r.target for r in res))

    def test_clipboard_cliphist_and_copy(self) -> None:
        clip_log = self.root / "copied.txt"
        self._stub("cliphist", 'if [ "$1" = list ]; then printf "42\\thello frost\\n99\\tother\\n"; else cat; fi')
        self._stub("wl-copy", f'cat > "{clip_log}"')
        data = search.search_all(":frost")
        self.assertEqual(data["kind"], "clipboard")
        self.assertTrue(data["sources"]["clipboard"]["available"])
        self.assertEqual(len(data["results"]), 1)
        self.assertEqual(data["results"][0]["title"], "hello frost")
        outcome = search.execute_result(data["results"][0])
        self.assertTrue(outcome["ok"])
        self.assertEqual(clip_log.read_text(encoding="utf-8"), "42\thello frost")

    def test_clipboard_honest_when_unavailable(self) -> None:
        clips, status = search.search_clipboard("anything")
        self.assertEqual(clips, [])
        self.assertFalse(status["available"])
        self.assertIn("cliphist", status["reason"])

    def test_commands_and_prefix_routing(self) -> None:
        self._stub("my-custom-tool", "echo ok")
        data = search.search_all(">custom")
        self.assertEqual(data["kind"], "commands")
        self.assertTrue(any(r["title"] == "my-custom-tool" for r in data["results"]))
        frost_data = search.search_all(">frost mist")
        self.assertTrue(any(r["title"] == "frost mist" for r in frost_data["results"]))

    def test_lua_tiling(self):
        from unittest.mock import patch
        with patch.object(windows, "uses_lua", return_value=True):
            plan = windows.plan_smart_tile(self._sample_snapshot(), "grid", workspace_id=1)
            for name in ("float", "move", "resize"):
                self.assertIn("hl.dsp.window." + name, plan["batch"])
            self.assertNotIn("resizewindowpixel", plan["batch"])

    def test_smart_tile_all_layouts_non_overlapping_and_insets(self) -> None:
        snap = self._sample_snapshot()
        for layout in windows.LAYOUTS:
            plan = windows.plan_smart_tile(snap, layout, workspace_id=1, gap=12, ratio=0.6)
            self.assertEqual(plan["workspace_id"], 1)
            if layout == "restore-tiled":
                self.assertIn("settiled address:0x333", plan["batch"])
                self.assertNotIn("0x111", plan["batch"])
                continue
            area = plan["monitor_area"]
            self.assertEqual(area, {"x": 0, "y": 40, "width": 2000, "height": 1140})
            rects = [(a["rect"]["x"], a["rect"]["y"], a["rect"]["width"], a["rect"]["height"]) for a in plan["assignments"]]
            self.assertEqual(len(rects), 3)
            for x, y, w, h in rects:
                self.assertGreaterEqual(x, area["x"])
                self.assertGreaterEqual(y, area["y"])
                self.assertLessEqual(x + w, area["x"] + area["width"])
                self.assertLessEqual(y + h, area["y"] + area["height"])
                self.assertGreater(w, 0)
                self.assertGreater(h, 0)
            for i in range(len(rects)):
                for j in range(i + 1, len(rects)):
                    self.assertFalse(_rects_overlap(rects[i], rects[j]), f"{layout}: {rects[i]} overlaps {rects[j]}")

    def test_single_window_focus_and_rotated_monitor(self) -> None:
        area = windows._usable_monitor_rect(
            {"x": 100, "y": 0, "width": 2400, "height": 1600, "scale": 2.0, "transform": 1, "reserved": [10, 20, 10, 0]}
        )
        # Logical rotated size: 800 x 1200, minus reserved insets.
        self.assertEqual(area, (110, 20, 780, 1180))
        resolved, rects = windows.compute_tile_rects(1, area, "auto", gap=10)
        self.assertEqual(resolved, "focus")
        self.assertEqual(len(rects), 1)
        self.assertGreater(rects[0][0], area[0])

    def test_overview_thumbnails_occlusion_and_activation(self) -> None:
        log = self._install_hypr_stub()
        self._stub("grim", 'printf "\\211PNG" > "$3"')
        data = windows.overview_data(thumbnails=True, force_thumbnails=True)
        by_addr = {w["address"]: w for w in data["windows"]}
        self.assertEqual(by_addr["0x111"]["thumbnail_status"], "occluded_region")
        self.assertTrue(Path(by_addr["0x111"]["thumbnail_path"]).is_file())
        self.assertEqual(by_addr["0x222"]["thumbnail_status"], "captured")
        self.assertEqual(by_addr["0x444"]["thumbnail_status"], "unavailable")
        self.assertIn("inactive workspace 2", by_addr["0x444"]["thumbnail_reason"])

        with self.assertRaises(ValueError):
            windows.activate_window("0x111;rm -rf /")
        res = windows.activate_window("0x222")
        self.assertTrue(res["ok"])
        self.assertIn("focuswindow address:0x222", log.read_text(encoding="utf-8"))

    def test_previews_image_text_binary_dir_and_pdf(self) -> None:
        img = self.root / "sample.png"
        _make_png(img, 4, 3)
        img_prev = previews.preview_file(img)
        self.assertEqual(img_prev["kind"], "image")
        self.assertTrue(img_prev["supported"])
        self.assertEqual(img_prev["width"], 4)
        self.assertEqual(img_prev["height"], 3)

        txt = self.root / "notes.md"
        txt.write_text("\n".join(f"line {i}" for i in range(10)), encoding="utf-8")
        txt_prev = previews.preview_file(txt, max_lines=3)
        self.assertEqual(txt_prev["kind"], "text")
        self.assertTrue(txt_prev["truncated"])
        self.assertEqual(txt_prev["lines"], ["line 0", "line 1", "line 2"])

        bin_file = self.root / "blob.bin"
        bin_file.write_bytes(b"\x01\x02\x00\x03")
        bin_prev = previews.preview_file(bin_file)
        self.assertEqual(bin_prev["kind"], "binary")
        self.assertFalse(bin_prev["supported"])

        dir_prev = previews.preview_file(self.root)
        self.assertEqual(dir_prev["kind"], "directory")
        self.assertTrue(any(e["name"] == "sample.png" for e in dir_prev["entries"]))

        pdf = self.root / "doc.pdf"
        pdf.write_bytes(b"%PDF-1.4\n")
        missing_pdf = previews.preview_file(pdf)
        self.assertEqual(missing_pdf["kind"], "pdf")
        self.assertFalse(missing_pdf["supported"])

        self._stub("pdftoppm", 'out=""; for a in "$@"; do out="$a"; done; printf "\\211PNG" > "${out}.png"')
        ok_pdf = previews.preview_file(pdf)
        self.assertTrue(ok_pdf["supported"])
        self.assertTrue(Path(ok_pdf["preview_path"]).is_file())

    def test_cli_end_to_end_and_headless_refusal(self) -> None:
        self.assertTrue(os.access(RUN_BIN, os.X_OK))
        # No display / no hyprctl: truthful capability report & clean GUI refusal.
        caps = json.loads(self._run_cli("previews", "--capabilities", "--json").stdout)
        self.assertFalse(caps["hyprland_session"])
        self.assertFalse(caps["gui_ready"])
        self._run_cli("search", fail=True)
        self._run_cli("overview", "--json", fail=True)
        self._run_cli("tile", "--dry-run", "--json", fail=True)

        # With stubbed Hyprland, dry-run does not dispatch any commands.
        log = self._install_hypr_stub()
        tile_res = json.loads(self._run_cli("tile", "--layout", "split-h", "--dry-run", "--json").stdout)
        self.assertTrue(tile_res["dry_run"])
        self.assertFalse(tile_res["applied"])
        self.assertFalse(log.exists())

        ov = json.loads(self._run_cli("overview", "--no-thumbnails", "--json").stdout)
        self.assertEqual(len(ov["windows"]), 3)

        docs = self.home / "Documents"
        docs.mkdir()
        (docs / "frost-guide.txt").write_text("guide", encoding="utf-8")
        sr = json.loads(self._run_cli("search", "--kind", "files", "--root", str(docs), "--query", "guide", "--json").stdout)
        self.assertEqual(sr["results"][0]["title"], "frost-guide.txt")

        # CSS generation uses repo theme palette without requiring a display.
        css = ui.build_css(system.load_theme_colors())
        self.assertIn("#efc4a6", css)


if __name__ == "__main__":
    unittest.main()
