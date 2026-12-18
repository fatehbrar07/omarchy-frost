"""Opt-in GTK 4.0 desktop UI for Omarchy Frost Assistant (no polling, no auto-send)."""
from __future__ import annotations

import os
import json
import subprocess
from pathlib import Path
import shlex
import sys
import threading

from assistant.core import (
    Attachment,
    ContextBundle,
    copy_to_clipboard,
    format_review_report,
    load_theme_colors,
)
from assistant.desktop import capture_screen, ocr_image, record_audio_once, transcribe_audio_local
from assistant.hermes import (
    build_chat_command,
    fetch_agents_snapshot,
    format_snapshot_text,
    load_snapshot_file,
    send_reviewed,
)
from assistant.semantic import SemanticIndex


def _load_gtk():
    import gi

    gi.require_version("Gtk", "4.0")
    gi.require_version("Gdk", "4.0")
    from gi.repository import Gdk, GLib, Gtk

    return Gtk, Gdk, GLib


def has_display() -> bool:
    return bool(os.environ.get("WAYLAND_DISPLAY") or os.environ.get("DISPLAY"))


def gui_available() -> bool:
    if not has_display():
        return False
    try:
        _load_gtk()
        return True
    except Exception:
        return False


def build_css() -> str:
    c = load_theme_colors()
    return f"""
window.frost-window {{
    background-color: alpha({c["background"]}, 0.94);
    color: {c["foreground"]};
    font-family: sans-serif;
}}
.frost-header {{
    background-color: alpha({c["dark_background"]}, 0.92);
    border-bottom: 1px solid alpha({c["magenta"]}, 0.25);
    padding: 8px 12px;
}}
.frost-card {{
    background-color: alpha({c["lighter_background"]}, 0.85);
    border: 1px solid alpha({c["magenta"]}, 0.22);
    border-radius: 14px;
    padding: 10px;
}}
.frost-muted {{
    color: {c["dark_foreground"]};
    font-size: 0.9em;
}}
.frost-warning {{
    color: {c["red"]};
    font-weight: 600;
}}
.frost-ok {{
    color: {c["green"]};
}}
.frost-accent-btn {{
    background: {c["accent"]};
    color: {c["darker_background"]};
    font-weight: 600;
    border-radius: 10px;
    padding: 6px 12px;
}}
textview, textview text {{
    background-color: {c["dark_background"]};
    color: {c["foreground"]};
    border-radius: 8px;
}}
scrolledwindow.frost-scroll {{
    border: 1px solid alpha({c["selection"]}, 0.7);
    border-radius: 10px;
}}
"""


def _get_text(buf) -> str:
    start, end = buf.get_bounds()
    return buf.get_text(start, end, True)


def _set_text(buf, value: str) -> None:
    buf.set_text(value)


def _scrolled_textview(Gtk, *, editable: bool = True, height: int = 120, monospace: bool = False):
    tv = Gtk.TextView()
    tv.set_editable(editable)
    tv.set_wrap_mode(Gtk.WrapMode.WORD_CHAR)
    tv.set_monospace(monospace)
    tv.set_top_margin(6)
    tv.set_bottom_margin(6)
    tv.set_left_margin(8)
    tv.set_right_margin(8)
    sc = Gtk.ScrolledWindow()
    sc.add_css_class("frost-scroll")
    sc.set_min_content_height(height)
    sc.set_child(tv)
    sc.set_vexpand(True)
    return sc, tv


def _label(Gtk, text: str, css_class: str = "", wrap: bool = True):
    lbl = Gtk.Label(label=text, xalign=0)
    lbl.set_wrap(wrap)
    if css_class:
        lbl.add_css_class(css_class)
    return lbl


class FrostReviewPane:
    """Explicit review-before-send gate reused across palette, screen, voice, semantic, and sidebar."""

    def __init__(self, Gtk, GLib, *, feature: str = "palette", model: str | None = None, safe_mode: bool = True):
        self.Gtk = Gtk
        self.GLib = GLib
        self.feature = feature
        self.model = model
        self.safe_mode = safe_mode
        self.attachments: list[Attachment] = []
        self._staged_bundle: ContextBundle | None = None

        self.root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        self.root.add_css_class("frost-card")

        self.root.append(_label(Gtk, "Prompt", "frost-muted"))
        prompt_sc, self.prompt_tv = _scrolled_textview(Gtk, editable=True, height=76)
        self.root.append(prompt_sc)

        self.root.append(_label(Gtk, "Optional Context (editable — only what appears here is sent)", "frost-muted"))
        ctx_sc, self.ctx_tv = _scrolled_textview(Gtk, editable=True, height=96, monospace=True)
        self.root.append(ctx_sc)

        self.attach_label = _label(Gtk, "Attachments: none", "frost-muted")
        self.root.append(self.attach_label)

        btn_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        self.review_btn = Gtk.Button(label="Preview Exact Payload")
        self.review_btn.connect("clicked", self._on_review)
        btn_row.append(self.review_btn)

        self.redact_btn = Gtk.Button(label="Redact Secrets")
        self.redact_btn.connect("clicked", self._on_redact)
        btn_row.append(self.redact_btn)

        self.clear_btn = Gtk.Button(label="Clear")
        self.clear_btn.connect("clicked", self._on_clear)
        btn_row.append(self.clear_btn)
        self.root.append(btn_row)

        self.warning_label = _label(Gtk, "Review required before sending anything to Hermes.", "frost-muted")
        self.root.append(self.warning_label)

        self.ack_secrets = Gtk.CheckButton(label="I reviewed flagged secret warnings and still want to send.")
        self.ack_secrets.set_visible(False)
        self.root.append(self.ack_secrets)

        self.review_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        self.review_box.set_visible(False)
        preview_sc, self.preview_tv = _scrolled_textview(Gtk, editable=False, height=130, monospace=True)
        self.review_box.append(preview_sc)

        send_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        self.send_btn = Gtk.Button(label="Confirm & Send to Hermes")
        self.send_btn.add_css_class("frost-accent-btn")
        self.send_btn.connect("clicked", self._on_send)
        send_row.append(self.send_btn)

        cancel_btn = Gtk.Button(label="Cancel Review")
        cancel_btn.connect("clicked", lambda *_: self._cancel_review())
        send_row.append(cancel_btn)
        self.review_box.append(send_row)
        self.root.append(self.review_box)

        self.root.append(_label(Gtk, "Hermes Response (read-only — never auto-executed)", "frost-muted"))
        out_sc, self.out_tv = _scrolled_textview(Gtk, editable=False, height=120, monospace=True)
        self.root.append(out_sc)

        copy_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        copy_btn = Gtk.Button(label="Copy Response")
        copy_btn.connect("clicked", self._on_copy)
        copy_row.append(copy_btn)
        self.status_label = _label(Gtk, "", "frost-muted")
        copy_row.append(self.status_label)
        self.root.append(copy_row)

    def stage(self, *, prompt: str | None = None, context: str | None = None, image_path: str | None = None, source: str = "context") -> None:
        if prompt is not None:
            _set_text(self.prompt_tv.get_buffer(), prompt)
        if context is not None:
            _set_text(self.ctx_tv.get_buffer(), context)
        if image_path:
            self.attachments = [a for a in self.attachments if a.kind != "image"]
            self.attachments.append(Attachment(kind="image", source=source, path=image_path))
        self._update_attach_label()
        self._cancel_review()

    def _update_attach_label(self) -> None:
        images = [a for a in self.attachments if a.kind == "image"]
        if not images:
            self.attach_label.set_text("Attachments: none (inline text only)")
        else:
            desc = ", ".join(f"{Path(a.path).name} ({a.byte_size} bytes)" for a in images)
            self.attach_label.set_text(f"Image attachment staged: {desc}")

    def _build_bundle(self) -> ContextBundle:
        prompt = _get_text(self.prompt_tv.get_buffer()).strip()
        ctx = _get_text(self.ctx_tv.get_buffer()).strip()
        attachments = list(self.attachments)
        if ctx:
            attachments.append(Attachment(kind="text", source=f"{self.feature}:reviewed-text", content=ctx))
        return ContextBundle(feature=self.feature, prompt=prompt, attachments=attachments)

    def _on_redact(self, *_args) -> None:
        p_buf = self.prompt_tv.get_buffer()
        c_buf = self.ctx_tv.get_buffer()
        from assistant.core import redact_secrets

        p_new, n1 = redact_secrets(_get_text(p_buf))
        c_new, n2 = redact_secrets(_get_text(c_buf))
        _set_text(p_buf, p_new)
        _set_text(c_buf, c_new)
        self.status_label.set_text(f"Redacted {n1 + n2} match(es).")
        if self.review_box.get_visible():
            self._on_review()

    def _on_clear(self, *_args) -> None:
        _set_text(self.prompt_tv.get_buffer(), "")
        _set_text(self.ctx_tv.get_buffer(), "")
        _set_text(self.out_tv.get_buffer(), "")
        self.attachments.clear()
        self._update_attach_label()
        self._cancel_review()
        self.status_label.set_text("Cleared.")

    def _cancel_review(self) -> None:
        self._staged_bundle = None
        self.review_box.set_visible(False)
        self.ack_secrets.set_visible(False)
        self.ack_secrets.set_active(False)

    def _on_review(self, *_args) -> None:
        bundle = self._build_bundle()
        if not bundle.prompt:
            self.warning_label.set_text("Enter a prompt first before previewing.")
            self.review_box.set_visible(False)
            return
        cmd = build_chat_command(model=self.model, safe_mode=self.safe_mode, image_paths=bundle.image_paths())
        _set_text(self.preview_tv.get_buffer(), format_review_report(bundle, cmd))
        warnings = bundle.secret_warnings()
        if warnings:
            self.warning_label.set_text("Secret warning: " + ", ".join(warnings))
            self.warning_label.remove_css_class("frost-muted")
            self.warning_label.add_css_class("frost-warning")
            self.ack_secrets.set_visible(True)
        else:
            self.warning_label.set_text("No secret patterns detected. Ready for explicit send.")
            self.warning_label.remove_css_class("frost-warning")
            self.warning_label.add_css_class("frost-ok")
            self.ack_secrets.set_visible(False)
            self.ack_secrets.set_active(False)
        self._staged_bundle = bundle
        self.review_box.set_visible(True)

    def _on_send(self, *_args) -> None:
        bundle = self._staged_bundle
        if bundle is None:
            self.status_label.set_text("Preview payload first.")
            return
        if bundle.secret_warnings() and not self.ack_secrets.get_active():
            self.status_label.set_text("Redact secrets or check acknowledgement first.")
            return
        bundle.allow_secret_warnings = bool(self.ack_secrets.get_active())
        bundle.approved = True
        self.send_btn.set_sensitive(False)
        self.status_label.set_text("Sending reviewed context to Hermes...")

        def worker():
            res = send_reviewed(bundle, model=self.model, safe_mode=self.safe_mode)

            def done():
                self.send_btn.set_sensitive(True)
                self._cancel_review()
                if res.ok:
                    _set_text(self.out_tv.get_buffer(), res.output)
                    self.status_label.set_text("Response received (read-only).")
                else:
                    _set_text(self.out_tv.get_buffer(), f"Error: {res.error}\nCommand: {shlex.join(res.command)}")
                    self.status_label.set_text("Send failed.")
                return False

            self.GLib.idle_add(done)

        threading.Thread(target=worker, daemon=True).start()

    def _on_copy(self, *_args) -> None:
        text = _get_text(self.out_tv.get_buffer())
        if not text:
            self.status_label.set_text("Nothing to copy.")
            return
        ok = copy_to_clipboard(text)
        self.status_label.set_text("Copied via wl-copy." if ok else "wl-copy not available.")


def _build_screen_tab(Gtk, GLib, review: FrostReviewPane, initial_image: str | None = None):
    box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
    box.set_margin_top(8)
    box.set_margin_bottom(8)
    box.set_margin_start(8)
    box.set_margin_end(8)

    row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
    status = _label(Gtk, "Manual capture only — no background screenshots.", "frost-muted")

    def apply_result(res, attach_image: bool = False):
        review.stage(
            prompt="Analyze this screen text or image carefully.",
            context=res.ocr_text,
            image_path=res.image_path if attach_image else None,
            source="screen-capture",
        )
        note = res.warning or f"Captured {res.image_path} ({len(res.ocr_text)} OCR chars). Staged for review."
        status.set_text(note)

    def do_capture(region: bool):
        try:
            res = capture_screen(region=region, run_ocr=True)
            apply_result(res, attach_image=False)
        except Exception as exc:
            status.set_text(str(exc))

    btn_full = Gtk.Button(label="Capture Screen + OCR")
    btn_full.connect("clicked", lambda *_: do_capture(False))
    btn_reg = Gtk.Button(label="Capture Region + OCR")
    btn_reg.connect("clicked", lambda *_: do_capture(True))
    row.append(btn_full)
    row.append(btn_reg)
    box.append(row)
    box.append(status)

    if initial_image:
        try:
            apply_result(ocr_image(Path(initial_image)), attach_image=False)
        except Exception as exc:
            status.set_text(str(exc))
    return box


def _build_voice_tab(Gtk, GLib, review: FrostReviewPane, initial_transcript: str = ""):
    box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
    box.set_margin_top(8)
    box.set_margin_bottom(8)
    box.set_margin_start(8)
    box.set_margin_end(8)

    row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
    dur_spin = Gtk.SpinButton.new_with_range(1, 60, 1)
    dur_spin.set_value(8)
    status = _label(Gtk, "Push-to-record only — mic is never monitored continuously.", "frost-muted")

    def on_record(*_args):
        seconds = int(dur_spin.get_value())
        status.set_text(f"Recording {seconds}s clip...")

        def worker():
            try:
                audio = record_audio_once(duration_sec=seconds)
                res = transcribe_audio_local(audio)
                msg = res.warning or f"Transcribed via {res.transcribed_by}: {audio.name}"

                def done():
                    review.stage(prompt=res.transcript or None, context=res.transcript)
                    status.set_text(msg)
                    return False

                GLib.idle_add(done)
            except Exception as exc:
                err = str(exc)
                GLib.idle_add(lambda msg=err: (status.set_text(msg), False)[1])

        threading.Thread(target=worker, daemon=True).start()

    rec_btn = Gtk.Button(label="Record Clip (s)")
    rec_btn.connect("clicked", on_record)
    row.append(rec_btn)
    row.append(dur_spin)
    box.append(row)
    box.append(status)

    if initial_transcript:
        review.stage(prompt=initial_transcript)
    return box


def _build_semantic_tab(Gtk, review: FrostReviewPane, index: SemanticIndex):
    box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
    box.set_margin_top(8)
    box.set_margin_bottom(8)
    box.set_margin_start(8)
    box.set_margin_end(8)

    idx_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
    dir_entry = Gtk.Entry()
    dir_entry.set_placeholder_text("Explicit directory path to index...")
    dir_entry.set_hexpand(True)
    idx_btn = Gtk.Button(label="Index Dir")
    idx_row.append(dir_entry)
    idx_row.append(idx_btn)
    box.append(idx_row)

    q_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
    q_entry = Gtk.Entry()
    q_entry.set_placeholder_text("Search indexed files semantically...")
    q_entry.set_hexpand(True)
    q_btn = Gtk.Button(label="Search")
    q_row.append(q_entry)
    q_row.append(q_btn)
    box.append(q_row)

    status = _label(Gtk, f"Index: {index.db_path}", "frost-muted")
    box.append(status)

    results_sc, results_tv = _scrolled_textview(Gtk, editable=False, height=150, monospace=True)
    box.append(results_sc)

    stage_btn = Gtk.Button(label="Stage Top Results for Review")
    box.append(stage_btn)

    last_hits = []

    def on_index(*_args):
        raw = dir_entry.get_text().strip()
        if not raw:
            status.set_text("Enter an explicit directory path first.")
            return
        try:
            stats = index.index_paths([Path(raw)])
            status.set_text(
                f"Indexed {stats['indexed']}, unchanged {stats['unchanged']}, removed {stats['removed']}, skipped {stats['skipped']}."
            )
        except Exception as exc:
            status.set_text(str(exc))

    def on_search(*_args):
        nonlocal last_hits
        q = q_entry.get_text().strip()
        if not q:
            return
        last_hits = index.search(q, limit=6)
        if not last_hits:
            _set_text(results_tv.get_buffer(), "No matches in current index.")
            return
        blocks = []
        for h in last_hits:
            warn = f" [SECRET WARN: {', '.join(h.secret_warnings)}]" if h.secret_warnings else ""
            blocks.append(f"[{h.score:.3f}] {h.path}:{h.start_line}-{h.end_line}{warn}\n{h.snippet[:320]}")
        _set_text(results_tv.get_buffer(), "\n\n---\n\n".join(blocks))
        status.set_text(f"Found {len(last_hits)} snippet(s).")

    def on_stage(*_args):
        if not last_hits:
            status.set_text("Search first to stage snippets.")
            return
        formatted = "\n\n".join(f"{h.path}:{h.start_line}-{h.end_line}\n{h.snippet}" for h in last_hits[:4])
        review.stage(context=formatted, source="semantic-search")
        status.set_text("Staged top snippets into Review pane.")

    idx_btn.connect("clicked", on_index)
    q_btn.connect("clicked", on_search)
    q_entry.connect("activate", on_search)
    stage_btn.connect("clicked", on_stage)
    return box


def _build_agents_tab(Gtk, GLib, *, snapshot_path: Path | None = None, probe: bool = False):
    box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
    box.set_margin_top(8)
    box.set_margin_bottom(8)
    box.set_margin_start(8)
    box.set_margin_end(8)

    bar = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
    refresh_btn = Gtk.Button(label="Refresh Snapshot (Manual)")
    status = _label(Gtk, "Manual refresh only — no background monitoring.", "frost-muted")
    bar.append(refresh_btn)
    bar.append(status)
    box.append(bar)

    sc, tv = _scrolled_textview(Gtk, editable=False, height=260, monospace=True)
    box.append(sc)

    def render_snapshot(snap):
        summary = ""
        if not snapshot_path:
            names = ("codex", "claude", "gemini", "hermes")
            counts = dict.fromkeys(names, 0)
            for comm in Path("/proc").glob("[0-9]*/comm"):
                try:
                    if comm.stat().st_uid == os.getuid():
                        name = comm.read_text().strip().lower()
                        if name in counts:
                            counts[name] += 1
                except (OSError, UnicodeError):
                    continue
            summary = "Local processes by executable name\n" + " · ".join(
                f"{name} {n}" for name, n in counts.items()) + "\n\n"
        _set_text(tv.get_buffer(), summary + format_snapshot_text(snap))
        status.set_text(f"Source: {snap.source} ({len(snap.errors)} error(s))")

    def on_refresh(*_args):
        refresh_btn.set_sensitive(False)
        status.set_text("Querying local Hermes CLI...")

        def worker():
            snap = load_snapshot_file(snapshot_path) if snapshot_path else fetch_agents_snapshot(probe=True)

            def done():
                refresh_btn.set_sensitive(True)
                render_snapshot(snap)
                return False

            GLib.idle_add(done)

        threading.Thread(target=worker, daemon=True).start()

    refresh_btn.connect("clicked", on_refresh)
    if snapshot_path:
        render_snapshot(load_snapshot_file(snapshot_path))
    elif probe:
        on_refresh()
    else:
        render_snapshot(fetch_agents_snapshot(probe=False))
    return box


def launch_gui(
    mode: str,
    *,
    prompt: str = "",
    context: str = "",
    image_path: str | None = None,
    transcript: str = "",
    index_path: Path | None = None,
    snapshot_path: Path | None = None,
    probe: bool = False,
    model: str | None = None,
    safe_mode: bool = True,
) -> int:
    """Open the requested opt-in Frost Liquid GTK 4.0 window."""
    if not has_display():
        print("No Wayland/X11 display detected. Re-run with --cli for terminal mode.", file=sys.stderr)
        return 1
    Gtk, Gdk, GLib = _load_gtk()

    if mode == "sidebar" and not context and os.environ.get("HYPRLAND_INSTANCE_SIGNATURE"):
        try:
            active = json.loads(subprocess.check_output(["hyprctl", "-j", "activewindow"], timeout=2))
            if active.get("class"):
                context = f"Active application: {active['class']}\nWindow title: {active.get('title', '')}"
        except (OSError, ValueError, subprocess.SubprocessError):
            pass
    app = Gtk.Application(application_id="org.omarchy.frost.assistant." + mode)

    def on_activate(gtk_app):
        provider = Gtk.CssProvider()
        provider.load_from_data(build_css().encode("utf-8"))
        Gtk.StyleContext.add_provider_for_display(
            Gdk.Display.get_default(),
            provider,
            Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION,
        )

        win = Gtk.ApplicationWindow(application=gtk_app)
        win.add_css_class("frost-window")
        titles = {
            "palette": "Frost Palette",
            "screen": "Frost Screen Review",
            "agents": "Frost Agents Dashboard",
            "voice": "Frost Voice Draft",
            "semantic": "Frost Semantic Search",
            "sidebar": "Frost Assistant Sidebar",
        }
        win.set_title(titles.get(mode, "Frost Assistant"))
        if mode == "sidebar":
            win.set_default_size(460, 820)
        else:
            win.set_default_size(640, 620)

        outer = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        header = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        header.add_css_class("frost-header")
        header.append(_label(Gtk, f"◈ {titles.get(mode, 'Frost Assistant')} — Opt-In Local Controls"))
        outer.append(header)

        content = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        content.set_margin_start(10)
        content.set_margin_end(10)
        content.set_margin_bottom(10)

        review = FrostReviewPane(Gtk, GLib, feature=mode, model=model, safe_mode=safe_mode)
        if prompt or context or image_path:
            review.stage(prompt=prompt or None, context=context or None, image_path=image_path, source=mode)

        index = SemanticIndex(index_path)

        if mode == "palette":
            content.append(review.root)
        elif mode == "screen":
            content.append(_build_screen_tab(Gtk, GLib, review, initial_image=image_path))
            content.append(review.root)
        elif mode == "voice":
            content.append(_build_voice_tab(Gtk, GLib, review, initial_transcript=transcript))
            content.append(review.root)
        elif mode == "semantic":
            content.append(_build_semantic_tab(Gtk, review, index))
            content.append(review.root)
        elif mode == "agents":
            content.append(_build_agents_tab(Gtk, GLib, snapshot_path=snapshot_path, probe=probe))
        else:
            nb = Gtk.Notebook()
            nb.append_page(_build_screen_tab(Gtk, GLib, review, initial_image=image_path), Gtk.Label(label="Screen"))
            nb.append_page(_build_voice_tab(Gtk, GLib, review, initial_transcript=transcript), Gtk.Label(label="Voice"))
            nb.append_page(_build_semantic_tab(Gtk, review, index), Gtk.Label(label="Search"))
            nb.append_page(_build_agents_tab(Gtk, GLib, snapshot_path=snapshot_path, probe=probe), Gtk.Label(label="Agents"))
            content.append(nb)
            content.append(review.root)

        outer.append(content)
        win.set_child(outer)
        win.present()

    app.connect("activate", on_activate)
    return int(app.run([]))
