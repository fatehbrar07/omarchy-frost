"""Shared environment probing, theme colors, caching, and safe Hyprland IPC."""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import tomllib
from typing import Any

PRODUCTIVITY_DIR = Path(__file__).resolve().parent
REPO_ROOT = PRODUCTIVITY_DIR.parent
HEX_ADDR_RE = re.compile(r"^0x[0-9a-fA-F]+$")

DEFAULT_COLORS = {
    "background": "#201c2b",
    "dark_background": "#181523",
    "darker_background": "#100f1b",
    "lighter_background": "#30293e",
    "foreground": "#eee8fc",
    "dark_foreground": "#aea2bd",
    "accent": "#efc4a6",
    "selection": "#49405e",
    "muted": "#635975",
    "red": "#fa939c",
    "yellow": "#f5d49e",
    "green": "#acdabd",
    "cyan": "#95d7dd",
    "blue": "#adbef8",
    "magenta": "#d3aff7",
}


class UnavailableError(RuntimeError):
    """Raised when a required compositor, tool, or display capability is absent."""


def cache_dir(*parts: str) -> Path:
    base = Path(os.environ.get("XDG_CACHE_HOME") or (Path.home() / ".cache"))
    path = base / "omarchy-frost" / "productivity"
    for part in parts:
        path = path / part
    path.mkdir(parents=True, exist_ok=True)
    return path


def load_theme_colors() -> dict[str, str]:
    colors = dict(DEFAULT_COLORS)
    palette = REPO_ROOT / "theme" / "colors.toml"
    if palette.is_file():
        try:
            data = tomllib.loads(palette.read_text(encoding="utf-8"))
        except (OSError, tomllib.TOMLDecodeError):
            return colors
        for key in DEFAULT_COLORS:
            val = data.get(key)
            if isinstance(val, str) and re.fullmatch(r"#[0-9a-fA-F]{6}([0-9a-fA-F]{2})?", val):
                colors[key] = val
    return colors


def has_display() -> bool:
    return bool(os.environ.get("WAYLAND_DISPLAY") or os.environ.get("DISPLAY"))


def has_hyprland_session() -> bool:
    return bool(os.environ.get("HYPRLAND_INSTANCE_SIGNATURE") and shutil.which("hyprctl"))


def has_gtk4() -> bool:
    try:
        import gi

        gi.require_version("Gtk", "4.0")
        from gi.repository import Gtk  # noqa: F401

        return True
    except (ImportError, ValueError):
        return False


def run_cmd(
    args: list[str],
    *,
    timeout: float = 5.0,
    input_bytes: bytes | None = None,
    text: bool = True,
) -> subprocess.CompletedProcess[Any]:
    return subprocess.run(
        args,
        input=input_bytes,
        capture_output=True,
        text=text,
        timeout=timeout,
        check=False,
    )


def hyprctl_json(*args: str, timeout: float = 5.0) -> Any:
    if not os.environ.get("HYPRLAND_INSTANCE_SIGNATURE"):
        raise UnavailableError("No active Hyprland session (HYPRLAND_INSTANCE_SIGNATURE is unset).")
    if not shutil.which("hyprctl"):
        raise UnavailableError("hyprctl is not installed or not in PATH.")
    try:
        proc = run_cmd(["hyprctl", "-j", *args], timeout=timeout)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise UnavailableError(f"hyprctl failed: {exc}") from exc
    if proc.returncode != 0:
        detail = (proc.stderr or proc.stdout).strip() or f"exit {proc.returncode}"
        raise UnavailableError(f"hyprctl -j {' '.join(args)} failed: {detail}")
    try:
        return json.loads(proc.stdout)
    except json.JSONDecodeError as exc:
        raise UnavailableError(f"hyprctl returned invalid JSON: {exc}") from exc


def hyprctl_dispatch(*args: str, timeout: float = 5.0) -> str:
    if not os.environ.get("HYPRLAND_INSTANCE_SIGNATURE"):
        raise UnavailableError("No active Hyprland session (HYPRLAND_INSTANCE_SIGNATURE is unset).")
    if not shutil.which("hyprctl"):
        raise UnavailableError("hyprctl is not installed or not in PATH.")
    try:
        proc = run_cmd(["hyprctl", *args], timeout=timeout)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise UnavailableError(f"hyprctl failed: {exc}") from exc
    if proc.returncode != 0:
        detail = (proc.stderr or proc.stdout).strip() or f"exit {proc.returncode}"
        raise UnavailableError(f"hyprctl {' '.join(args)} failed: {detail}")
    return proc.stdout.strip()


def validate_window_address(address: str) -> str:
    cleaned = address.strip()
    if not HEX_ADDR_RE.fullmatch(cleaned):
        raise ValueError(f"Invalid Hyprland window address: {address!r}")
    return cleaned


def atomic_write_bytes(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(dir=path.parent, prefix=".tmp-")
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
        os.replace(tmp_name, path)
    finally:
        if os.path.exists(tmp_name):
            os.unlink(tmp_name)


def digest_key(*parts: object) -> str:
    payload = "\0".join(str(p) for p in parts).encode("utf-8", errors="replace")
    return hashlib.sha256(payload).hexdigest()[:16]


def probe_capabilities() -> dict[str, Any]:
    tools = {
        name: bool(shutil.which(name))
        for name in (
            "hyprctl",
            "grim",
            "cliphist",
            "wl-paste",
            "wl-copy",
            "fd",
            "rg",
            "xdg-open",
            "pdftoppm",
            "ffmpegthumbnailer",
        )
    }
    gtk4 = has_gtk4()
    display = has_display()
    hypr = has_hyprland_session()
    frost_script = (REPO_ROOT / "frost").is_file() and os.access(REPO_ROOT / "frost", os.X_OK)
    return {
        "display": display,
        "wayland": bool(os.environ.get("WAYLAND_DISPLAY")),
        "hyprland_session": hypr,
        "gtk4": gtk4,
        "gui_ready": bool(gtk4 and display),
        "tools": tools,
        "features": {
            "search_apps": True,
            "search_files": True,
            "search_clipboard": bool(tools["cliphist"] or (tools["wl-paste"] and display)),
            "clipboard_backend": (
                "cliphist"
                if tools["cliphist"]
                else ("wl-paste" if tools["wl-paste"] and display else None)
            ),
            "search_commands": True,
            "frost_profiles": frost_script,
            "overview_windows": hypr,
            "overview_thumbnails": bool(hypr and tools["grim"]),
            "smart_tile": hypr,
            "preview_text": True,
            "preview_directory": True,
            "preview_image": gtk4 or True,
            "preview_pdf": tools["pdftoppm"],
            "preview_video": tools["ffmpegthumbnailer"],
            "preview_window": bool(hypr and tools["grim"]),
        },
        "limitations": _collect_limitations(display, hypr, gtk4, tools),
    }


def _collect_limitations(
    display: bool, hypr: bool, gtk4: bool, tools: dict[str, bool]
) -> list[str]:
    notes: list[str] = []
    if not display:
        notes.append("No graphical display (WAYLAND_DISPLAY/DISPLAY unset); CLI/JSON mode only.")
    if not gtk4:
        notes.append("GTK 4 PyGObject bindings unavailable; CLI/JSON mode only.")
    if not hypr:
        notes.append("No active Hyprland session or hyprctl missing; window overview/tiling unavailable.")
    if not tools["grim"]:
        notes.append("grim not installed; window thumbnails and live window previews unavailable.")
    if not tools["cliphist"]:
        if tools["wl-paste"]:
            notes.append("cliphist not installed; clipboard search limited to current wl-paste item.")
        else:
            notes.append("cliphist and wl-paste not installed; clipboard search unavailable.")
    if not tools["pdftoppm"]:
        notes.append("pdftoppm not installed; PDF image previews unavailable.")
    if not tools["ffmpegthumbnailer"]:
        notes.append("ffmpegthumbnailer not installed; video thumbnail previews unavailable.")
    return notes
