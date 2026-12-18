"""Isolated unit and CLI end-to-end tests for Omarchy Frost Assistant (no live AI calls)."""
from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

REPO_ROOT = Path(__file__).resolve().parents[2]
RUNNER = REPO_ROOT / "assistant" / "run"
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from assistant.core import (
    Attachment,
    ContextBundle,
    ReviewRequiredError,
    find_secret_warnings,
    load_theme_colors,
    redact_secrets,
)
from assistant.gui import build_css
from assistant.hermes import build_chat_command, send_reviewed
from assistant.semantic import SemanticIndex


class AssistantTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.bin = self.root / "bin"
        self.bin.mkdir()
        self.log = self.root / "calls.log"
        self.db = self.root / "cache" / "semantic.sqlite"
        self.env = {
            "HOME": str(self.root),
            "XDG_CACHE_HOME": str(self.root / "cache"),
            "PATH": f"{self.bin}:/usr/bin:/bin",
            "OMARCHY_FROST_HERMES_BIN": str(self.bin / "hermes"),
        }
        self._install_default_stubs()

    def _stub(self, name: str, body: str) -> Path:
        path = self.bin / name
        path.write_text("#!/bin/sh\nset -eu\n" + body + "\n", encoding="utf-8")
        path.chmod(0o755)
        return path

    def _install_default_stubs(self):
        log = str(self.log)
        self._stub(
            "hermes",
            f"""
printf 'hermes %s\\n' "$*" >> "{log}"
case "${{1:-}}" in
    chat)
        payload=$(cat)
        printf 'STDIN_START\\n%s\\nSTDIN_END\\n' "$payload" >> "{log}"
        echo "fake-hermes-reply"
        ;;
    status)
        echo "Gateway: stopped"
        echo "token=supersecret123456"
        ;;
    cron)
        echo "0 active jobs"
        ;;
    kanban)
        echo "0 open tasks"
        ;;
    *)
        echo "unexpected subcommand: $*" >&2
        exit 2
        ;;
esac
""",
        )
        self._stub("wl-paste", 'printf "clipboard context line"')
        self._stub("wofi", 'printf "prompt from wofi"')
        self._stub("slurp", 'echo "10,20 300x200"')
        self._stub(
            "grim",
            f"""
printf 'grim %s\\n' "$*" >> "{log}"
last=""
for arg in "$@"; do last="$arg"; done
printf 'PNGDATA' > "$last"
""",
        )
        self._stub(
            "tesseract",
            f"""
printf 'tesseract %s\\n' "$*" >> "{log}"
printf 'Extracted OCR text line\\n'
""",
        )
        self._stub(
            "timeout",
            f"""
printf 'timeout %s\\n' "$*" >> "{log}"
shift 2
last=""
for arg in "$@"; do last="$arg"; done
printf 'WAVDATA' > "$last"
""",
        )
        self._stub("parecord", 'echo "should be called via timeout" >&2; exit 2')
        self._stub(
            "whisper",
            f"""
printf 'whisper %s\\n' "$*" >> "{log}"
audio="$1"
outdir=""
while [ "$#" -gt 0 ]; do
    if [ "$1" = "--output_dir" ]; then outdir="$2"; shift 2; else shift; fi
done
stem=$(basename "$audio")
stem="${{stem%.*}}"
printf 'Transcribed local voice note\\n' > "$outdir/$stem.txt"
""",
        )

    def _run(self, *args: str, stdin: str = "", expected_rc: int = 0) -> subprocess.CompletedProcess[str]:
        res = subprocess.run(
            [str(RUNNER), *args],
            env=self.env,
            input=stdin,
            text=True,
            capture_output=True,
            timeout=20,
        )
        self.assertEqual(
            res.returncode,
            expected_rc,
            f"args={args}\nstdout={res.stdout}\nstderr={res.stderr}",
        )
        return res

    def test_runner_is_executable(self):
        self.assertTrue(os.access(RUNNER, os.X_OK))

    def test_send_reviewed_requires_explicit_approval(self):
        bundle = ContextBundle(feature="palette", prompt="hello")
        with self.assertRaises(ReviewRequiredError):
            send_reviewed(bundle, hermes_bin=str(self.bin / "hermes"))
        self.assertFalse(self.log.exists())

    def test_secret_detection_and_redaction(self):
        sample = "api_key=abcdef1234567890 sk-1234567890abcdefghij Bearer eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9"
        warnings = find_secret_warnings(sample)
        self.assertIn("secret assignment", warnings)
        self.assertIn("OpenAI-style key", warnings)
        self.assertIn("Bearer token", warnings)
        cleaned, count = redact_secrets(sample)
        self.assertGreaterEqual(count, 3)
        self.assertEqual(find_secret_warnings(cleaned), [])
        self.assertNotIn("abcdef1234567890", cleaned)

    def test_build_chat_command_uses_stdin_and_safe_mode(self):
        cmd = build_chat_command("/usr/bin/hermes", model="test-model", image_paths=["/tmp/a.png"])
        self.assertEqual(
            cmd,
            [
                "/usr/bin/hermes",
                "chat",
                "--query-file",
                "-",
                "--oneshot",
                "--quiet",
                "--format",
                "text",
                "--safe-mode",
                "--model",
                "test-model",
                "--image",
                "/tmp/a.png",
            ],
        )

    def test_theme_colors_and_css(self):
        colors = load_theme_colors()
        self.assertEqual(colors["background"], "#201c2b")
        self.assertEqual(colors["accent"], "#efc4a6")
        css = build_css()
        self.assertIn("#201c2b", css)
        self.assertIn("#efc4a6", css)

    def test_palette_review_gate_and_send(self):
        # Non-TTY without --yes or --dry-run must refuse without calling hermes.
        res = self._run("palette", "--prompt", "Say hi", expected_rc=2)
        self.assertIn("Review required", res.stderr)
        self.assertFalse(self.log.exists())

        # --dry-run prints exact review packet without calling hermes.
        res = self._run("palette", "--prompt", "Say hi", "--clipboard", "--dry-run")
        self.assertIn("clipboard context line", res.stderr)
        self.assertIn("--query-file -", res.stderr)
        self.assertFalse(self.log.exists())

        # Secret blocks even with --yes unless --redact is used.
        secret_file = self.root / "note.txt"
        secret_file.write_text("password=verysecretpassword123\n", encoding="utf-8")
        res = self._run("palette", "--prompt", "Check", "--context-file", str(secret_file), "--yes", expected_rc=2)
        self.assertIn("secret-like patterns", res.stderr)
        self.assertFalse(self.log.exists())

        # --redact + --yes masks secrets and sends reviewed payload over stdin.
        res = self._run("palette", "--prompt", "Check", "--context-file", str(secret_file), "--redact", "--yes")
        self.assertEqual(res.stdout.strip(), "fake-hermes-reply")
        logged = self.log.read_text(encoding="utf-8")
        self.assertIn("--safe-mode", logged)
        self.assertIn("[REDACTED]", logged)
        self.assertNotIn("verysecretpassword123", logged)

        # --wofi picks prompt safely and honors --dry-run.
        res = self._run("palette", "--wofi", "--dry-run")
        self.assertIn("prompt from wofi", res.stderr)

    def test_symlink_refused_for_context_file(self):
        target = self.root / "real.txt"
        target.write_text("hello", encoding="utf-8")
        link = self.root / "link.txt"
        link.symlink_to(target)
        res = self._run("palette", "--prompt", "Read", "--context-file", str(link), "--dry-run", expected_rc=1)
        self.assertIn("symlink", res.stderr.lower())

    def test_screen_capture_region_ocr_and_review(self):
        out_png = self.root / "shot.png"
        res = self._run("screen", "--region", "--output", str(out_png), "--attach-image", "--dry-run")
        self.assertTrue(out_png.is_file())
        self.assertIn("Extracted OCR text line", res.stderr)
        self.assertIn(f"--image {out_png}", res.stderr)
        logged = self.log.read_text(encoding="utf-8")
        self.assertIn("grim -g 10,20 300x200", logged)
        self.assertNotIn("hermes chat", logged)

        # Existing image OCR without sending.
        res = self._run("screen", "--image", str(out_png), "--yes")
        self.assertEqual(res.stdout.strip(), "fake-hermes-reply")
        self.assertIn("Extracted OCR text line", self.log.read_text(encoding="utf-8"))

    def test_voice_record_transcribe_and_review(self):
        wav = self.root / "clip.wav"
        res = self._run("voice", "--record", "--duration", "3", "--output", str(wav), "--dry-run")
        self.assertTrue(wav.is_file())
        self.assertIn("Transcribed local voice note", res.stderr)
        self.assertNotIn("hermes chat", self.log.read_text(encoding="utf-8"))

        res = self._run("voice", "--transcript", "Draft status update", "--yes")
        self.assertEqual(res.stdout.strip(), "fake-hermes-reply")
        self.assertIn("Draft status update", self.log.read_text(encoding="utf-8"))

    def test_agents_snapshot_redacts_and_handles_missing_cli(self):
        res = self._run("agents", "--no-probe", "--json")
        data = json.loads(res.stdout)
        self.assertEqual(data["source"], "none")
        self.assertFalse(self.log.exists())

        res = self._run("agents", "--cli", "--json")
        data = json.loads(res.stdout)
        self.assertTrue(data["available"])
        self.assertIn("Gateway: stopped", data["status"])
        self.assertNotIn("supersecret123456", data["status"])
        self.assertIn("[REDACTED]", data["status"])
        self.assertIn("0 active jobs", data["cron"])

        snap = self.root / "snap.json"
        snap.write_text(json.dumps({"status": "ok api_key=abcd1234567890", "cron": "none", "kanban": "none"}))
        res = self._run("agents", "--snapshot", str(snap), "--json")
        data = json.loads(res.stdout)
        self.assertIn("[REDACTED]", data["status"])
        self.assertNotIn("abcd1234567890", data["status"])

        # Missing Hermes CLI returns graceful report.
        missing_env = dict(self.env, OMARCHY_FROST_HERMES_BIN=str(self.root / "no-hermes"))
        res = subprocess.run([str(RUNNER), "agents", "--cli", "--json"], env=missing_env, text=True, capture_output=True)
        self.assertEqual(res.returncode, 0)
        self.assertFalse(json.loads(res.stdout)["available"])

    def test_sidebar_cli_mode(self):
        res = self._run("sidebar", "--cli")
        self.assertIn("palette", res.stdout)
        self.assertIn("semantic", res.stdout)

    def test_semantic_index_search_exclusions_and_ask_gate(self):
        docs = self.root / "docs"
        docs.mkdir()
        (docs / "review.md").write_text(
            "Explicit user review blocks sending context until confirmed.\n"
            "Redacting credentials prevents accidental token leakage.\n",
            encoding="utf-8",
        )
        (docs / "hyprland.md").write_text(
            "Frost Liquid configures rounded window corners and frosted glass blur.\n",
            encoding="utf-8",
        )
        # Sensitive / hidden / binary / symlink entries must be skipped.
        (docs / ".env").write_text("API_KEY=hidden_value_123456\n", encoding="utf-8")
        (docs / "private.pem").write_text("BEGIN KEY\n", encoding="utf-8")
        (docs / "app_credentials.json").write_text('{"password":"nope"}\n', encoding="utf-8")
        (docs / "binary.md").write_bytes(b"hello\x00world")
        (docs / "link.md").symlink_to(docs / "review.md")

        idx_res = self._run("semantic", "--db", str(self.db), "--json", "index", str(docs))
        stats = json.loads(idx_res.stdout)
        self.assertEqual(stats["indexed"], 2)
        self.assertGreaterEqual(stats["skipped"], 4)

        # Re-indexing unchanged files skips rewriting.
        idx_res2 = self._run("semantic", "--db", str(self.db), "--json", "index", str(docs))
        stats2 = json.loads(idx_res2.stdout)
        self.assertEqual(stats2["unchanged"], 2)
        self.assertEqual(stats2["indexed"], 0)

        # Search uses stemming/morphological recall ("redacted" matches "Redacting").
        s_res = self._run("semantic", "--db", str(self.db), "--json", "search", "redacted credential review")
        hits = json.loads(s_res.stdout)
        self.assertTrue(hits)
        self.assertTrue(hits[0]["path"].endswith("review.md"))

        # Excluded files never appear in results.
        s_secret = self._run("semantic", "--db", str(self.db), "--json", "search", "hidden_value_123456")
        self.assertEqual(json.loads(s_secret.stdout), [])

        # --ask enforces review gate before sending snippets to Hermes.
        ask_res = self._run(
            "semantic",
            "--db",
            str(self.db),
            "search",
            "rounded glass corners",
            "--ask",
            "Explain Frost",
            "--dry-run",
        )
        self.assertIn("hyprland.md", ask_res.stderr)
        self.assertFalse(self.log.exists())

        # Deleting a file prunes it on re-index.
        (docs / "hyprland.md").unlink()
        idx_res3 = self._run("semantic", "--db", str(self.db), "--json", "index", str(docs))
        self.assertEqual(json.loads(idx_res3.stdout)["removed"], 1)

        # Status and clear work cleanly.
        st_res = self._run("semantic", "--db", str(self.db), "--json", "status")
        self.assertEqual(json.loads(st_res.stdout)["files"], 1)
        self._run("semantic", "--db", str(self.db), "clear")
        self.assertFalse(self.db.exists())

        # Direct API sanity check on empty index.
        self.assertEqual(SemanticIndex(self.db).search("anything"), [])


if __name__ == "__main__":
    unittest.main()
