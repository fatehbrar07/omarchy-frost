"""Real file and window previews with honest capability reporting."""
from __future__ import annotations

from datetime import datetime, timezone
import mimetypes
from pathlib import Path
import shutil
import stat
import subprocess
from typing import Any

from system import cache_dir, digest_key, probe_capabilities, run_cmd
from windows import capture_window_thumbnail, snapshot_hyprland

IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".webp", ".gif", ".bmp", ".svg", ".ico", ".tiff", ".tif", ".avif"}
VIDEO_EXTS = {".mp4", ".mkv", ".webm", ".mov", ".avi", ".m4v"}
AUDIO_EXTS = {".mp3", ".flac", ".ogg", ".wav", ".m4a", ".opus"}


def _image_dimensions(path: Path) -> tuple[int | None, int | None]:
    try:
        import gi

        gi.require_version("GdkPixbuf", "2.0")
        from gi.repository import GdkPixbuf

        _fmt, width, height = GdkPixbuf.Pixbuf.get_file_info(str(path))
        if width > 0 and height > 0:
            return width, height
    except (ImportError, ValueError, Exception):
        pass
    return None, None


def _file_metadata(path: Path) -> dict[str, Any]:
    st = path.stat()
    mime, _enc = mimetypes.guess_type(path.name)
    return {
        "name": path.name or str(path),
        "path": str(path),
        "size": st.st_size,
        "mtime": datetime.fromtimestamp(st.st_mtime, tz=timezone.utc).isoformat(),
        "mode": stat.filemode(st.st_mode),
        "mime": mime or ("inode/directory" if path.is_dir() else "application/octet-stream"),
    }


def _preview_pdf(path: Path, max_dim: int) -> dict[str, Any]:
    if not shutil.which("pdftoppm"):
        return {
            "kind": "pdf",
            "supported": False,
            "preview_path": None,
            "reason": "pdftoppm not installed; cannot render PDF page preview.",
        }
    st = path.stat()
    key = digest_key(path, st.st_size, st.st_mtime_ns, max_dim)
    out_dir = cache_dir("previews")
    prefix = out_dir / f"pdf-{key}"
    png_path = Path(f"{prefix}.png")
    if not (png_path.is_file() and png_path.stat().st_size > 0):
        try:
            proc = run_cmd(
                [
                    "pdftoppm",
                    "-png",
                    "-singlefile",
                    "-f",
                    "1",
                    "-l",
                    "1",
                    "-scale-to",
                    str(max(128, min(1600, max_dim))),
                    str(path),
                    str(prefix),
                ],
                timeout=8.0,
            )
        except (OSError, subprocess.TimeoutExpired) as exc:
            return {
                "kind": "pdf",
                "supported": False,
                "preview_path": None,
                "reason": f"pdftoppm failed: {exc}",
            }
        if proc.returncode != 0 or not png_path.is_file():
            detail = (proc.stderr or proc.stdout).strip() or f"exit {proc.returncode}"
            return {
                "kind": "pdf",
                "supported": False,
                "preview_path": None,
                "reason": f"pdftoppm failed: {detail}",
            }
    width, height = _image_dimensions(png_path)
    return {
        "kind": "pdf",
        "supported": True,
        "preview_path": str(png_path),
        "width": width,
        "height": height,
        "reason": "",
    }


def _preview_video(path: Path, max_dim: int) -> dict[str, Any]:
    if not shutil.which("ffmpegthumbnailer"):
        return {
            "kind": "video",
            "supported": False,
            "preview_path": None,
            "reason": "ffmpegthumbnailer not installed; cannot generate video thumbnail.",
        }
    st = path.stat()
    key = digest_key(path, st.st_size, st.st_mtime_ns, max_dim)
    png_path = cache_dir("previews") / f"vid-{key}.png"
    if not (png_path.is_file() and png_path.stat().st_size > 0):
        try:
            proc = run_cmd(
                [
                    "ffmpegthumbnailer",
                    "-i",
                    str(path),
                    "-o",
                    str(png_path),
                    "-s",
                    str(max(128, min(1600, max_dim))),
                ],
                timeout=8.0,
            )
        except (OSError, subprocess.TimeoutExpired) as exc:
            return {
                "kind": "video",
                "supported": False,
                "preview_path": None,
                "reason": f"ffmpegthumbnailer failed: {exc}",
            }
        if proc.returncode != 0 or not png_path.is_file():
            detail = (proc.stderr or proc.stdout).strip() or f"exit {proc.returncode}"
            return {
                "kind": "video",
                "supported": False,
                "preview_path": None,
                "reason": f"ffmpegthumbnailer failed: {detail}",
            }
    width, height = _image_dimensions(png_path)
    return {
        "kind": "video",
        "supported": True,
        "preview_path": str(png_path),
        "width": width,
        "height": height,
        "reason": "",
    }


def preview_file(
    path_str: str | Path,
    *,
    max_bytes: int = 65536,
    max_lines: int = 80,
    max_dim: int = 640,
) -> dict[str, Any]:
    path = Path(path_str).expanduser()
    if not path.exists():
        raise FileNotFoundError(f"Path does not exist: {path}")
    resolved = path.resolve()
    meta = _file_metadata(resolved)
    ext = resolved.suffix.lower()

    if resolved.is_dir():
        entries: list[dict[str, Any]] = []
        children = sorted(resolved.iterdir(), key=lambda p: (not p.is_dir(), p.name.lower()))
        for child in children[:60]:
            try:
                size = child.stat().st_size if child.is_file() else None
            except OSError:
                size = None
            entries.append({"name": child.name, "is_dir": child.is_dir(), "size": size})
        return {
            **meta,
            "kind": "directory",
            "supported": True,
            "entries": entries,
            "total_entries": len(children),
            "truncated": len(children) > 60,
            "reason": "",
        }

    if ext in IMAGE_EXTS or (meta["mime"].startswith("image/")):
        width, height = _image_dimensions(resolved)
        return {
            **meta,
            "kind": "image",
            "supported": True,
            "preview_path": str(resolved),
            "width": width,
            "height": height,
            "reason": "",
        }

    if ext == ".pdf" or meta["mime"] == "application/pdf":
        return {**meta, **_preview_pdf(resolved, max_dim=max_dim)}

    if ext in VIDEO_EXTS or meta["mime"].startswith("video/"):
        return {**meta, **_preview_video(resolved, max_dim=max_dim)}

    if ext in AUDIO_EXTS or meta["mime"].startswith("audio/"):
        return {
            **meta,
            "kind": "audio",
            "supported": False,
            "preview_path": None,
            "reason": "Audio waveform/tag previews are not implemented; showing file metadata only.",
        }

    # Attempt safe UTF-8 text preview after checking for binary NUL bytes.
    with resolved.open("rb") as handle:
        raw = handle.read(max_bytes + 1)
    truncated_bytes = len(raw) > max_bytes
    sample = raw[:max_bytes]
    if b"\x00" in sample:
        return {
            **meta,
            "kind": "binary",
            "supported": False,
            "preview_path": None,
            "reason": f"Binary file ({meta['mime']}) has no supported preview.",
        }
    text = sample.decode("utf-8", errors="replace")
    all_lines = text.splitlines()
    shown = all_lines[:max_lines]
    return {
        **meta,
        "kind": "text",
        "supported": True,
        "preview_path": None,
        "lines": shown,
        "text": "\n".join(shown),
        "line_count": len(all_lines),
        "truncated": truncated_bytes or len(all_lines) > max_lines,
        "reason": "",
    }


def preview_window(address: str | None = None, *, force: bool = False) -> dict[str, Any]:
    snap = snapshot_hyprland()
    target_addr = address or snap["active_window_address"]
    window = next((w for w in snap["windows"] if w["address"] == target_addr), None)
    if window is None:
        raise LookupError(f"Window not found: {target_addr!r}")
    thumb = capture_window_thumbnail(window, force=force)
    return {
        "kind": "window",
        "supported": thumb["thumbnail_path"] is not None,
        "window": window,
        **thumb,
    }


def capabilities_report() -> dict[str, Any]:
    return probe_capabilities()
