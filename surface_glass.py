"""Reversible, marker-fenced background-only translucency for terminals and GTK 4.

Keeps text, outlines, icons, and borders at 100% opacity while letting
compatible apps draw translucent backgrounds for Hyprland/hyprglass blur.
"""

from __future__ import annotations

import os
from pathlib import Path
import re
import tempfile

PROFILE_BG_ALPHA = {"mist": 0.64, "frost": 0.76, "ink": 0.88}
MARK = "frost-glass"
GTK_BG_RGB = (32, 28, 43)


def _theme_dir() -> Path:
    state = Path(os.getenv("XDG_STATE_HOME") or Path.home() / ".local/state")
    return state / "omarchy/current/theme"


def _gtk4_css() -> Path:
    config = Path(os.getenv("XDG_CONFIG_HOME") or Path.home() / ".config")
    return config / "gtk-4.0/gtk.css"


def targets() -> dict[str, Path]:
    tdir = _theme_dir()
    return {
        "foot": tdir / "foot.ini",
        "kitty": tdir / "kitty.conf",
        "alacritty": tdir / "alacritty.toml",
        "ghostty": tdir / "ghostty.conf",
        "gtk4": _gtk4_css(),
    }


def _markers(kind: str) -> tuple[str, str]:
    if kind == "gtk4":
        return "/*", " */"
    return "#", ""


def _remove_block(text: str, open_m: str, close_m: str) -> str:
    begin_re = re.escape(f"{open_m} {MARK} begin")
    end_re = re.escape(f"{open_m} {MARK} end{close_m}")
    pattern = re.compile(
        rf"(?ms)^(?P<lead>{begin_re}(?P<nl> after no-newline)?{re.escape(close_m)}\n).*?^{end_re}\n?"
    )

    def repl(match: re.Match[str]) -> str:
        return "\x00STRIP_NL" if match.group("nl") else ""

    cleaned = pattern.sub(repl, text)
    # If the original file lacked a trailing newline and the block was appended
    # at EOF, drop the newline we added right before the begin marker.
    cleaned = cleaned.replace("\n\x00STRIP_NL", "")
    cleaned = cleaned.replace("\x00STRIP_NL", "")
    return cleaned


def _block_lines(kind: str, alpha: float) -> tuple[str | None, str]:
    a = f"{alpha:.2f}".rstrip("0").rstrip(".")
    if a == "1":
        return None, ""
    if kind == "foot":
        return "[colors-dark]", f"alpha={a}"
    if kind == "kitty":
        return None, f"background_opacity {a}"
    if kind == "alacritty":
        return "[window]", f"opacity = {a}"
    if kind == "ghostty":
        return None, f"background-opacity = {a}"
    if kind == "gtk4":
        r, g, b = GTK_BG_RGB
        return None, (
            "window.background, headerbar, popover > contents, .titlebar {\n"
            f"  background-color: rgba({r}, {g}, {b}, {a});\n"
            "}"
        )
    raise ValueError(f"Unknown surface kind: {kind}")


def render(text: str, kind: str, alpha: float | None) -> str:
    open_m, close_m = _markers(kind)
    cleaned = _remove_block(text, open_m, close_m)
    if alpha is None or alpha >= 1.0:
        return cleaned
    section, lines = _block_lines(kind, alpha)
    if not lines:
        return cleaned
    begin = f"{open_m} {MARK} begin{close_m}"
    end = f"{open_m} {MARK} end{close_m}"
    if section:
        header_re = re.compile(rf"(?m)^{re.escape(section)}[ \t]*(?:#.*)?$")
        match = header_re.search(cleaned)
        if match:
            block = f"{begin}\n{lines}\n{end}\n"
            line_end = cleaned.find("\n", match.end())
            if line_end == -1:
                return cleaned + "\n" + block
            return cleaned[: line_end + 1] + block + cleaned[line_end + 1 :]
        payload = f"{section}\n{lines}"
    else:
        payload = lines

    if cleaned and not cleaned.endswith("\n"):
        return f"{cleaned}\n{open_m} {MARK} begin after no-newline{close_m}\n{payload}\n{end}\n"
    return f"{cleaned}{begin}\n{payload}\n{end}\n"


def _write_atomic(path: Path, data: str | None) -> None:
    if path.is_symlink():
        raise RuntimeError(f"Refusing symlink: {path}")
    if data is None:
        path.unlink(missing_ok=True)
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile("w", dir=path.parent, delete=False) as tmp:
        try:
            tmp.write(data)
            tmp.close()
            os.replace(tmp.name, path)
        finally:
            Path(tmp.name).unlink(missing_ok=True)


def snapshot() -> dict[Path, str | None]:
    saved: dict[Path, str | None] = {}
    for path in targets().values():
        if path.is_symlink():
            continue
        saved[path] = path.read_text() if path.is_file() else None
    return saved


def restore(saved: dict[Path, str | None]) -> None:
    for path, content in saved.items():
        if content is None:
            if path.exists() and not path.is_symlink():
                path.unlink(missing_ok=True)
        else:
            _write_atomic(path, content)


def apply(alpha: float | None) -> list[Path]:
    """Apply background-only translucency (or strip Frost blocks when alpha is None)."""
    updated: list[Path] = []
    for kind, path in targets().items():
        if path.is_symlink():
            continue
        if kind != "gtk4" and not path.is_file():
            continue
        if kind == "gtk4" and not path.is_file() and (alpha is None or alpha >= 1.0):
            continue
        old = path.read_text() if path.is_file() else ""
        new = render(old, kind, alpha)
        if new != old:
            _write_atomic(path, new)
            updated.append(path)
    return updated
