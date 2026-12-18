"""GTK 4 desktop windows styled with the Omarchy Frost palette."""
from __future__ import annotations

from pathlib import Path
from typing import Any

from previews import preview_file, preview_window
from search import KINDS, execute_result, search_all
from system import UnavailableError, has_display, load_theme_colors
from windows import activate_window, apply_smart_tile, overview_data


def _require_gtk():
    if not has_display():
        raise UnavailableError(
            "No graphical display (WAYLAND_DISPLAY/DISPLAY unset). "
            "Use --json, --query, --list, --dry-run, or --capabilities for CLI output."
        )
    try:
        import gi

        gi.require_version("Gtk", "4.0")
        gi.require_version("Gdk", "4.0")
        from gi.repository import Gdk, Gio, GLib, Gtk, Pango
    except (ImportError, ValueError) as exc:
        raise UnavailableError(f"GTK 4 PyGObject bindings unavailable: {exc}") from exc
    return Gdk, Gio, GLib, Gtk, Pango


def build_css(colors: dict[str, str] | None = None) -> str:
    c = colors or load_theme_colors()
    return f"""
window.frost-surface {{
    background-color: {c["dark_background"]};
    color: {c["foreground"]};
}}
.frost-panel {{
    background-color: {c["background"]};
    border: 1px solid {c["muted"]};
    border-radius: 16px;
    padding: 14px;
}}
.frost-entry {{
    background-color: {c["darker_background"]};
    color: {c["foreground"]};
    border: 1px solid {c["muted"]};
    border-radius: 12px;
    padding: 10px 14px;
    font-size: 16px;
}}
.frost-pill {{
    background-color: {c["lighter_background"]};
    color: {c["dark_foreground"]};
    border-radius: 999px;
    padding: 4px 12px;
    border: 1px solid transparent;
}}
.frost-pill:checked, .frost-pill.active {{
    background-color: {c["selection"]};
    color: {c["accent"]};
    border-color: {c["accent"]};
}}
.frost-row {{
    padding: 8px 10px;
    border-radius: 10px;
}}
.frost-row:selected {{
    background-color: {c["selection"]};
}}
.frost-card {{
    background-color: {c["background"]};
    border: 1px solid {c["muted"]};
    border-radius: 14px;
    padding: 10px;
}}
.frost-card:hover {{
    border-color: {c["accent"]};
}}
.frost-card-active {{
    border-color: {c["accent"]};
}}
.frost-badge {{
    color: {c["accent"]};
    font-size: 11px;
    font-weight: 700;
}}
.frost-muted {{
    color: {c["dark_foreground"]};
    font-size: 12px;
}}
.frost-status {{
    color: {c["yellow"]};
    font-size: 12px;
}}
.frost-mono {{
    font-family: monospace;
    font-size: 12px;
    background-color: {c["darker_background"]};
    color: {c["foreground"]};
    border-radius: 10px;
    padding: 8px;
}}
.frost-thumb {{
    background-color: {c["darker_background"]};
    border-radius: 10px;
    border: 1px solid {c["lighter_background"]};
}}
"""


def _apply_css(Gdk: Any, Gtk: Any) -> None:
    display = Gdk.Display.get_default()
    if display is None:
        return
    provider = Gtk.CssProvider()
    provider.load_from_data(build_css().encode("utf-8"))
    Gtk.StyleContext.add_provider_for_display(
        display, provider, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION
    )


def _format_size(size: int | None) -> str:
    if size is None:
        return ""
    value = float(size)
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if value < 1024.0 or unit == "TB":
            return f"{int(value)} {unit}" if unit == "B" else f"{value:.1f} {unit}"
        value /= 1024.0
    return f"{size} B"


def _clear_box(box: Any) -> None:
    child = box.get_first_child()
    while child is not None:
        nxt = child.get_next_sibling()
        box.remove(child)
        child = nxt


def _render_preview_widget(Gtk: Any, Pango: Any, data: dict[str, Any]) -> Any:
    box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
    title = data.get("name") or (data.get("window") or {}).get("title") or "Preview"
    heading = Gtk.Label(label=str(title), xalign=0)
    heading.set_ellipsize(Pango.EllipsizeMode.END)
    heading.add_css_class("title-4")
    box.append(heading)

    kind = data.get("kind", "unknown")
    meta_parts = [kind]
    if data.get("size") is not None:
        meta_parts.append(_format_size(data["size"]))
    if data.get("width") and data.get("height"):
        meta_parts.append(f"{data['width']}x{data['height']}")
    if data.get("mime"):
        meta_parts.append(data["mime"])
    meta_label = Gtk.Label(label=" · ".join(meta_parts), xalign=0, wrap=True)
    meta_label.add_css_class("frost-muted")
    box.append(meta_label)

    if data.get("preview_path") or data.get("thumbnail_path"):
        img_path = data.get("preview_path") or data.get("thumbnail_path")
        pic = Gtk.Picture.new_for_filename(str(img_path))
        pic.set_can_shrink(True)
        pic.set_hexpand(True)
        pic.set_vexpand(True)
        pic.add_css_class("frost-thumb")
        box.append(pic)
        if data.get("thumbnail_reason"):
            note = Gtk.Label(label=data["thumbnail_reason"], xalign=0, wrap=True)
            note.add_css_class("frost-status")
            box.append(note)
        return box

    if kind == "text":
        scroll = Gtk.ScrolledWindow()
        scroll.set_vexpand(True)
        scroll.set_hexpand(True)
        view = Gtk.TextView()
        view.set_editable(False)
        view.set_cursor_visible(False)
        view.set_monospace(True)
        view.get_buffer().set_text(data.get("text", ""))
        view.add_css_class("frost-mono")
        scroll.set_child(view)
        box.append(scroll)
        if data.get("truncated"):
            note = Gtk.Label(label="Preview truncated for responsiveness.", xalign=0)
            note.add_css_class("frost-muted")
            box.append(note)
        return box

    if kind == "directory":
        scroll = Gtk.ScrolledWindow()
        scroll.set_vexpand(True)
        entries_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        for entry in data.get("entries", []):
            prefix = "[dir] " if entry["is_dir"] else ""
            suffix = f" ({_format_size(entry['size'])})" if entry.get("size") is not None else ""
            lbl = Gtk.Label(label=f"{prefix}{entry['name']}{suffix}", xalign=0)
            lbl.set_ellipsize(Pango.EllipsizeMode.END)
            entries_box.append(lbl)
        scroll.set_child(entries_box)
        box.append(scroll)
        return box

    reason = data.get("reason") or data.get("thumbnail_reason") or "Preview unavailable."
    status = Gtk.Label(label=reason, xalign=0, wrap=True)
    status.add_css_class("frost-status")
    box.append(status)
    return box


def run_search_gui(
    initial_query: str = "",
    initial_kind: str = "all",
    *,
    roots: list[Path] | None = None,
    limit: int = 24,
) -> None:
    Gdk, Gio, GLib, Gtk, Pango = _require_gtk()
    app = Gtk.Application(
        application_id="dev.omarchy.frost.search",
        flags=Gio.ApplicationFlags.NON_UNIQUE,
    )

    def on_activate(application: Any) -> None:
        _apply_css(Gdk, Gtk)
        win = Gtk.ApplicationWindow(application=application, title="Frost Search")
        win.set_default_size(940, 560)
        win.add_css_class("frost-surface")

        outer = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        outer.set_margin_top(14)
        outer.set_margin_bottom(14)
        outer.set_margin_start(14)
        outer.set_margin_end(14)
        win.set_child(outer)

        entry = Gtk.SearchEntry()
        entry.set_placeholder_text("Search apps, files, clipboard, or commands (>cmd, @app, /file, :clip)")
        entry.set_text(initial_query)
        entry.add_css_class("frost-entry")
        outer.append(entry)

        state: dict[str, Any] = {"kind": initial_kind if initial_kind in KINDS else "all", "results": [], "timer": None}

        pills = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        pill_buttons: dict[str, Any] = {}
        for kind in KINDS:
            btn = Gtk.ToggleButton(label=kind.capitalize())
            btn.add_css_class("frost-pill")
            btn.set_active(kind == state["kind"])
            pills.append(btn)
            pill_buttons[kind] = btn
        outer.append(pills)

        split = Gtk.Paned(orientation=Gtk.Orientation.HORIZONTAL)
        split.set_vexpand(True)
        split.set_position(520)
        outer.append(split)

        list_scroll = Gtk.ScrolledWindow()
        listbox = Gtk.ListBox()
        listbox.set_selection_mode(Gtk.SelectionMode.SINGLE)
        list_scroll.set_child(listbox)
        split.set_start_child(list_scroll)

        preview_frame = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        preview_frame.add_css_class("frost-panel")
        split.set_end_child(preview_frame)

        status_label = Gtk.Label(label="", xalign=0)
        status_label.add_css_class("frost-muted")
        outer.append(status_label)

        def update_preview(row: Any) -> None:
            _clear_box(preview_frame)
            if row is None:
                return
            idx = row.get_index()
            if idx < 0 or idx >= len(state["results"]):
                return
            item = state["results"][idx]
            if item["kind"] == "files":
                try:
                    preview_frame.append(_render_preview_widget(Gtk, Pango, preview_file(item["target"], max_lines=50)))
                    return
                except OSError as exc:
                    err = Gtk.Label(label=str(exc), xalign=0, wrap=True)
                    err.add_css_class("frost-status")
                    preview_frame.append(err)
                    return
            hdr = Gtk.Label(label=item["title"], xalign=0, wrap=True)
            hdr.add_css_class("title-4")
            preview_frame.append(hdr)
            sub = Gtk.Label(label=item["subtitle"], xalign=0, wrap=True)
            sub.add_css_class("frost-muted")
            preview_frame.append(sub)
            raw_text = (item.get("meta") or {}).get("raw") or item["target"]
            mono = Gtk.Label(label=str(raw_text)[:1200], xalign=0, wrap=True, selectable=True)
            mono.add_css_class("frost-mono")
            preview_frame.append(mono)

        def run_search() -> bool:
            state["timer"] = None
            data = search_all(entry.get_text(), kind=state["kind"], limit=limit, roots=roots)
            state["results"] = data["results"]
            _clear_box(listbox)
            for item in state["results"]:
                row = Gtk.ListBoxRow()
                row.add_css_class("frost-row")
                hb = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
                badge = Gtk.Label(label=item["kind"].upper(), xalign=0)
                badge.set_width_chars(9)
                badge.add_css_class("frost-badge")
                hb.append(badge)
                vb = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
                t = Gtk.Label(label=item["title"], xalign=0)
                t.set_ellipsize(Pango.EllipsizeMode.END)
                s = Gtk.Label(label=item["subtitle"], xalign=0)
                s.set_ellipsize(Pango.EllipsizeMode.END)
                s.add_css_class("frost-muted")
                vb.append(t)
                vb.append(s)
                hb.append(vb)
                row.set_child(hb)
                listbox.append(row)
            notes = []
            clip = data["sources"].get("clipboard")
            if clip and not clip.get("available"):
                notes.append(f"Clipboard unavailable: {clip.get('reason')}")
            status_label.set_text(
                f"{len(state['results'])} results" + (f" · {' | '.join(notes)}" if notes else "")
            )
            first = listbox.get_row_at_index(0)
            if first is not None:
                listbox.select_row(first)
            else:
                _clear_box(preview_frame)
            return GLib.SOURCE_REMOVE

        def schedule_search(*_args: Any) -> None:
            if state["timer"] is not None:
                GLib.source_remove(state["timer"])
            state["timer"] = GLib.timeout_add(90, run_search)

        def activate_selected() -> None:
            row = listbox.get_selected_row()
            if row is None:
                return
            idx = row.get_index()
            if idx < 0 or idx >= len(state["results"]):
                return
            try:
                execute_result(state["results"][idx])
                win.close()
            except (OSError, RuntimeError, ValueError) as exc:
                status_label.set_text(f"Action failed: {exc}")

        for kind, btn in pill_buttons.items():
            def on_pill(button: Any, chosen: str = kind) -> None:
                if not button.get_active():
                    if state["kind"] == chosen:
                        button.set_active(True)
                    return
                state["kind"] = chosen
                for other_kind, other_btn in pill_buttons.items():
                    if other_kind != chosen and other_btn.get_active():
                        other_btn.set_active(False)
                schedule_search()

            btn.connect("toggled", on_pill)

        listbox.connect("row-selected", lambda _lb, row: update_preview(row))
        listbox.connect("row-activated", lambda _lb, _row: activate_selected())
        entry.connect("search-changed", schedule_search)
        entry.connect("activate", lambda _e: activate_selected())

        key_ctrl = Gtk.EventControllerKey()

        def on_key(_ctrl: Any, keyval: int, _keycode: int, _mod: Any) -> bool:
            if keyval == Gdk.KEY_Escape:
                win.close()
                return True
            if keyval in (Gdk.KEY_Down, Gdk.KEY_Up):
                cur = listbox.get_selected_row()
                idx = cur.get_index() if cur is not None else -1
                nxt_idx = idx + (1 if keyval == Gdk.KEY_Down else -1)
                nxt = listbox.get_row_at_index(nxt_idx)
                if nxt is not None:
                    listbox.select_row(nxt)
                return True
            return False

        key_ctrl.connect("key-pressed", on_key)
        win.add_controller(key_ctrl)

        run_search()
        entry.grab_focus()
        win.present()

    app.connect("activate", on_activate)
    app.run(None)


def run_overview_gui(*, workspace_id: int | None = None, thumbnails: bool = True) -> None:
    Gdk, Gio, _GLib, Gtk, Pango = _require_gtk()
    app = Gtk.Application(
        application_id="dev.omarchy.frost.overview",
        flags=Gio.ApplicationFlags.NON_UNIQUE,
    )

    def on_activate(application: Any) -> None:
        _apply_css(Gdk, Gtk)
        win = Gtk.ApplicationWindow(application=application, title="Frost Overview")
        win.set_default_size(1160, 720)
        win.add_css_class("frost-surface")

        outer = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        outer.set_margin_top(14)
        outer.set_margin_bottom(14)
        outer.set_margin_start(14)
        outer.set_margin_end(14)
        win.set_child(outer)

        toolbar = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        outer.append(toolbar)

        status_label = Gtk.Label(label="", xalign=0)
        status_label.add_css_class("frost-muted")

        scroll = Gtk.ScrolledWindow()
        scroll.set_vexpand(True)
        flow = Gtk.FlowBox()
        flow.set_selection_mode(Gtk.SelectionMode.NONE)
        flow.set_row_spacing(12)
        flow.set_column_spacing(12)
        flow.set_max_children_per_line(4)
        flow.set_homogeneous(True)
        scroll.set_child(flow)
        outer.append(scroll)
        outer.append(status_label)

        def refresh() -> None:
            _clear_box(flow)
            try:
                data = overview_data(workspace_id=workspace_id, thumbnails=thumbnails)
            except UnavailableError as exc:
                msg = Gtk.Label(label=str(exc), xalign=0, wrap=True)
                msg.add_css_class("frost-status")
                flow.append(msg)
                status_label.set_text("Hyprland unavailable.")
                return
            for item in data["windows"]:
                card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
                card.add_css_class("frost-card")
                if item.get("focused"):
                    card.add_css_class("frost-card-active")

                if item.get("thumbnail_path"):
                    pic = Gtk.Picture.new_for_filename(item["thumbnail_path"])
                    pic.set_size_request(240, 140)
                    pic.set_can_shrink(True)
                    pic.add_css_class("frost-thumb")
                    card.append(pic)
                else:
                    ph = Gtk.Label(
                        label=item.get("thumbnail_reason") or "Thumbnail unavailable",
                        wrap=True,
                        xalign=0.5,
                    )
                    ph.set_size_request(240, 140)
                    ph.add_css_class("frost-status")
                    ph.add_css_class("frost-thumb")
                    card.append(ph)

                title = Gtk.Label(label=item["title"], xalign=0)
                title.set_ellipsize(Pango.EllipsizeMode.END)
                card.append(title)

                meta = (
                    f"ws {item['workspace_name']} · {item['class'] or 'app'} · "
                    f"{item['size'][0]}x{item['size'][1]}"
                )
                if item.get("thumbnail_status") == "occluded_region":
                    meta += " · occluded"
                meta_lbl = Gtk.Label(label=meta, xalign=0)
                meta_lbl.set_ellipsize(Pango.EllipsizeMode.END)
                meta_lbl.add_css_class("frost-muted")
                card.append(meta_lbl)

                btn = Gtk.Button()
                btn.set_child(card)
                btn.connect("clicked", lambda _b, addr=item["address"]: _activate_and_close(addr))
                flow.append(btn)

            status_label.set_text(
                f"{len(data['windows'])} windows · active workspace {data['active_workspace_id']}"
            )

        def _activate_and_close(addr: str) -> None:
            try:
                activate_window(addr)
                win.close()
            except (UnavailableError, ValueError) as exc:
                status_label.set_text(f"Activation failed: {exc}")

        def _tile(layout: str) -> None:
            try:
                res = apply_smart_tile(layout, workspace_id=workspace_id)
                status_label.set_text(
                    f"Applied {res['resolved_layout']} to {len(res['assignments'])} windows."
                )
                refresh()
            except (UnavailableError, ValueError) as exc:
                status_label.set_text(f"Tile failed: {exc}")

        for label, layout in (
            ("Auto Tile", "auto"),
            ("Master-Stack", "master-stack"),
            ("Grid", "grid"),
            ("Columns", "columns"),
            ("BSP", "bsp"),
            ("Focus", "focus"),
            ("Restore Tiled", "restore-tiled"),
        ):
            btn = Gtk.Button(label=label)
            btn.add_css_class("frost-pill")
            btn.connect("clicked", lambda _b, lay=layout: _tile(lay))
            toolbar.append(btn)

        refresh_btn = Gtk.Button(label="Refresh")
        refresh_btn.connect("clicked", lambda _b: refresh())
        toolbar.append(refresh_btn)

        key_ctrl = Gtk.EventControllerKey()
        key_ctrl.connect(
            "key-pressed",
            lambda _c, keyval, _k, _m: (win.close() or True) if keyval == Gdk.KEY_Escape else False,
        )
        win.add_controller(key_ctrl)

        refresh()
        win.present()

    app.connect("activate", on_activate)
    app.run(None)


def run_preview_gui(*, path: str | None = None, window_address: str | None = None) -> None:
    Gdk, Gio, _GLib, Gtk, Pango = _require_gtk()
    if path is not None:
        data = preview_file(path)
    else:
        data = preview_window(window_address)

    app = Gtk.Application(
        application_id="dev.omarchy.frost.preview",
        flags=Gio.ApplicationFlags.NON_UNIQUE,
    )

    def on_activate(application: Any) -> None:
        _apply_css(Gdk, Gtk)
        win = Gtk.ApplicationWindow(application=application, title="Frost Preview")
        win.set_default_size(760, 560)
        win.add_css_class("frost-surface")

        frame = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        frame.set_margin_top(14)
        frame.set_margin_bottom(14)
        frame.set_margin_start(14)
        frame.set_margin_end(14)
        frame.add_css_class("frost-panel")
        frame.append(_render_preview_widget(Gtk, Pango, data))
        win.set_child(frame)

        key_ctrl = Gtk.EventControllerKey()
        key_ctrl.connect(
            "key-pressed",
            lambda _c, keyval, _k, _m: (win.close() or True) if keyval == Gdk.KEY_Escape else False,
        )
        win.add_controller(key_ctrl)
        win.present()

    app.connect("activate", on_activate)
    app.run(None)
