"""Spotlight-like search over real apps, files, clipboard history, and commands."""
from __future__ import annotations

from dataclasses import asdict, dataclass
import os
from pathlib import Path
import re
import shlex
import shutil
import subprocess
from typing import Any

from system import (
    PRODUCTIVITY_DIR,
    REPO_ROOT,
    UnavailableError,
    run_cmd,
)

FIELD_CODE_RE = re.compile(r"%[fFuUdDnNickvm]")
SKIP_DIRS = {
    ".git",
    ".hg",
    ".svn",
    "node_modules",
    "__pycache__",
    ".pytest_cache",
    ".mypy_cache",
    ".venv",
    "venv",
    ".cache",
    "target",
    "dist",
    "build",
}
KINDS = ("all", "apps", "files", "clipboard", "commands")
PREFIX_MAP = (
    (">", "commands"),
    ("cmd:", "commands"),
    ("command:", "commands"),
    ("@", "apps"),
    ("app:", "apps"),
    ("apps:", "apps"),
    ("/", "files"),
    ("file:", "files"),
    ("files:", "files"),
    (":", "clipboard"),
    ("clip:", "clipboard"),
    ("clipboard:", "clipboard"),
)
FROST_ACTIONS = (
    ("frost", "Frost: apply everyday glass profile (80%/74%)"),
    ("mist", "Frost: apply strong transparency Mist profile (69%/64%)"),
    ("ink", "Frost: apply high-contrast Ink profile (93%/89%)"),
    ("toggle", "Frost: toggle glass profile on/off"),
    ("off", "Frost: turn glass profile off and restore mode"),
    ("status", "Frost: show active glass profile"),
)
TILE_LAYOUT_ACTIONS = (
    ("auto", "Smart tile: auto layout for window count"),
    ("master-stack", "Smart tile: master left, stack right"),
    ("grid", "Smart tile: balanced grid"),
    ("columns", "Smart tile: equal vertical columns"),
    ("rows", "Smart tile: equal horizontal rows"),
    ("bsp", "Smart tile: recursive binary space partition"),
    ("focus", "Smart tile: centered wide focus window"),
    ("split-h", "Smart tile: horizontal side-by-side split"),
    ("split-v", "Smart tile: vertical top-bottom split"),
    ("restore-tiled", "Smart tile: restore floating windows to tiled"),
)


@dataclass(frozen=True)
class SearchResult:
    kind: str
    title: str
    subtitle: str
    action: str
    target: str
    score: float
    meta: dict[str, Any]

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def parse_query_prefix(query: str, requested_kind: str = "all") -> tuple[str, str]:
    stripped = query.lstrip()
    if requested_kind != "all":
        return requested_kind, stripped
    for prefix, kind in PREFIX_MAP:
        if prefix == "/" and stripped.startswith("/") and len(stripped) > 1 and " " not in stripped:
            # Allow direct absolute path lookup like /etc/hosts in files mode.
            return "files", stripped
        if stripped.lower().startswith(prefix):
            return kind, stripped[len(prefix) :].lstrip()
    return "all", stripped


def fuzzy_score(query: str, text: str) -> float:
    """Return a positive score when query matches text, else 0.0."""
    q = query.strip().lower()
    t = text.strip().lower()
    if not q:
        return 1.0
    if not t:
        return 0.0
    if t == q:
        return 100.0
    if t.startswith(q):
        return 85.0 - min(len(t) - len(q), 30) * 0.25
    # Word-boundary prefix match
    words = re.split(r"[\s_\-./:]+", t)
    for idx, word in enumerate(words):
        if word.startswith(q):
            return 72.0 - min(idx, 10) * 1.5 - min(len(word) - len(q), 20) * 0.2
    pos = t.find(q)
    if pos >= 0:
        return 60.0 - min(pos, 40) * 0.4 - min(len(t) - len(q), 40) * 0.1
    # Subsequence match
    qi = 0
    consecutive = 0
    best_consecutive = 0
    first_hit = -1
    for ti, ch in enumerate(t):
        if qi < len(q) and ch == q[qi]:
            if first_hit < 0:
                first_hit = ti
            qi += 1
            consecutive += 1
            best_consecutive = max(best_consecutive, consecutive)
        else:
            consecutive = 0
    if qi == len(q):
        spread = (ti - first_hit + 1) if first_hit >= 0 else len(t)
        return max(10.0, 35.0 + best_consecutive * 3.0 - spread * 0.15)
    return 0.0


def xdg_application_dirs() -> list[Path]:
    dirs: list[Path] = []
    data_home = Path(os.environ.get("XDG_DATA_HOME") or (Path.home() / ".local/share"))
    dirs.append(data_home / "applications")
    data_dirs = os.environ.get("XDG_DATA_DIRS") or "/usr/local/share:/usr/share"
    for raw in data_dirs.split(os.pathsep):
        if raw:
            dirs.append(Path(raw) / "applications")
    dirs.append(Path.home() / ".local/share/flatpak/exports/share/applications")
    seen: set[Path] = set()
    unique: list[Path] = []
    for item in dirs:
        if item not in seen and item.is_dir():
            seen.add(item)
            unique.append(item)
    return unique


def _parse_desktop_file(path: Path) -> dict[str, Any] | None:
    try:
        content = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None
    in_entry = False
    fields: dict[str, str] = {}
    for raw_line in content.splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("[") and line.endswith("]"):
            if in_entry:
                break
            in_entry = line == "[Desktop Entry]"
            continue
        if not in_entry or "=" not in line:
            continue
        key, value = line.split("=", 1)
        fields.setdefault(key.strip(), value.strip())
    if fields.get("Type") != "Application":
        return None
    if fields.get("Hidden", "").lower() == "true" or fields.get("NoDisplay", "").lower() == "true":
        return None
    desktops = {d.strip().lower() for d in os.environ.get("XDG_CURRENT_DESKTOP", "").split(":") if d.strip()}
    if desktops:
        only_in = {d.strip().lower() for d in fields.get("OnlyShowIn", "").split(";") if d.strip()}
        not_in = {d.strip().lower() for d in fields.get("NotShowIn", "").split(";") if d.strip()}
        if only_in and not (desktops & only_in):
            return None
        if not_in and (desktops & not_in):
            return None
    name = fields.get("Name")
    exec_line = fields.get("Exec")
    if not name or not exec_line:
        return None
    return {
        "name": name,
        "generic_name": fields.get("GenericName", ""),
        "comment": fields.get("Comment", ""),
        "keywords": fields.get("Keywords", ""),
        "exec": exec_line,
        "icon": fields.get("Icon", ""),
        "terminal": fields.get("Terminal", "").lower() == "true",
        "path": str(path),
    }


def strip_desktop_exec(exec_line: str) -> list[str]:
    """Convert a freedesktop Exec= string to an argv list without field codes."""
    try:
        tokens = shlex.split(exec_line)
    except ValueError:
        tokens = exec_line.split()
    cleaned: list[str] = []
    for token in tokens:
        if FIELD_CODE_RE.fullmatch(token):
            continue
        token = token.replace("%%", "%")
        token = FIELD_CODE_RE.sub("", token)
        if token:
            cleaned.append(token)
    return cleaned


def search_apps(query: str, *, limit: int = 20, app_dirs: list[Path] | None = None) -> list[SearchResult]:
    seen_ids: set[str] = set()
    results: list[SearchResult] = []
    for root in (app_dirs if app_dirs is not None else xdg_application_dirs()):
        if not root.is_dir():
            continue
        for desktop_file in sorted(root.rglob("*.desktop")):
            if not desktop_file.is_file():
                continue
            rel_id = str(desktop_file.relative_to(root)).replace(os.sep, "-")
            if rel_id in seen_ids:
                continue
            seen_ids.add(rel_id)
            entry = _parse_desktop_file(desktop_file)
            if not entry:
                continue
            score = max(
                fuzzy_score(query, entry["name"]) * 1.1,
                fuzzy_score(query, entry["generic_name"]) * 0.85,
                fuzzy_score(query, entry["comment"]) * 0.7,
                fuzzy_score(query, entry["keywords"].replace(";", " ")) * 0.8,
                fuzzy_score(query, rel_id.removesuffix(".desktop")) * 0.75,
            )
            if score <= 0:
                continue
            subtitle = entry["comment"] or entry["generic_name"] or rel_id.removesuffix(".desktop")
            results.append(
                SearchResult(
                    kind="apps",
                    title=entry["name"],
                    subtitle=subtitle,
                    action="launch_app",
                    target=entry["path"],
                    score=round(score, 2),
                    meta={
                        "desktop_id": rel_id,
                        "exec": entry["exec"],
                        "argv": strip_desktop_exec(entry["exec"]),
                        "icon": entry["icon"],
                        "terminal": entry["terminal"],
                    },
                )
            )
    results.sort(key=lambda r: (-r.score, r.title.lower()))
    return results[:limit]


def _default_file_roots() -> list[Path]:
    home = Path.home()
    candidates = [
        home / "Desktop",
        home / "Documents",
        home / "Downloads",
        home / "Pictures",
        home / "Videos",
        home / "projects",
    ]
    roots = [p for p in candidates if p.is_dir()]
    return roots or [home]


def _iter_files(roots: list[Path], max_files: int = 4000, max_depth: int = 5) -> list[Path]:
    # Prefer fd, then rg --files, then stdlib os.walk.
    collected: list[Path] = []
    fd_bin = shutil.which("fd")
    rg_bin = shutil.which("rg")
    if fd_bin:
        for root in roots:
            if len(collected) >= max_files:
                break
            cmd = [fd_bin, "--type", "f", "--max-depth", str(max_depth), "--max-results", str(max_files - len(collected))]
            for skip in sorted(SKIP_DIRS):
                cmd.extend(["--exclude", skip])
            cmd.extend([".", str(root)])
            try:
                proc = run_cmd(cmd, timeout=4.0)
            except (OSError, subprocess.TimeoutExpired):
                continue
            if proc.returncode == 0:
                for line in proc.stdout.splitlines():
                    if line:
                        collected.append(Path(line))
        if collected:
            return collected[:max_files]
    if rg_bin:
        for root in roots:
            if len(collected) >= max_files:
                break
            cmd = [rg_bin, "--files", "--max-depth", str(max_depth)]
            for skip in sorted(SKIP_DIRS):
                cmd.extend(["--glob", f"!{skip}", "--glob", f"!**/{skip}/**"])
            cmd.append(str(root))
            try:
                proc = run_cmd(cmd, timeout=4.0)
            except (OSError, subprocess.TimeoutExpired):
                continue
            if proc.returncode in (0, 1):
                for line in proc.stdout.splitlines():
                    if line:
                        collected.append(Path(line))
                        if len(collected) >= max_files:
                            break
        if collected:
            return collected[:max_files]
    for root in roots:
        if not root.is_dir():
            continue
        root_depth = len(root.parts)
        for cur_root, dirnames, filenames in os.walk(root):
            cur_path = Path(cur_root)
            depth = len(cur_path.parts) - root_depth
            if depth >= max_depth:
                dirnames[:] = []
            else:
                dirnames[:] = [d for d in sorted(dirnames) if d not in SKIP_DIRS and not d.startswith(".")]
            for name in sorted(filenames):
                if name.startswith("."):
                    continue
                collected.append(cur_path / name)
                if len(collected) >= max_files:
                    return collected
    return collected


def search_files(
    query: str,
    *,
    limit: int = 20,
    roots: list[Path] | None = None,
    max_files: int = 4000,
    max_depth: int = 5,
) -> list[SearchResult]:
    active_roots = roots if roots is not None else _default_file_roots()
    if query.startswith("/") and Path(query).exists():
        direct = Path(query).resolve()
        return [
            SearchResult(
                kind="files",
                title=direct.name or str(direct),
                subtitle=str(direct),
                action="open_file",
                target=str(direct),
                score=100.0,
                meta={"is_dir": direct.is_dir()},
            )
        ]
    home = str(Path.home())
    results: list[SearchResult] = []
    for path in _iter_files(active_roots, max_files=max_files, max_depth=max_depth):
        name_score = fuzzy_score(query, path.name) * 1.15
        path_score = fuzzy_score(query, str(path)) * 0.65
        score = max(name_score, path_score)
        if score <= 0:
            continue
        try:
            st = path.stat()
            size = st.st_size
            mtime = st.st_mtime
        except OSError:
            size = 0
            mtime = 0.0
        display_parent = str(path.parent)
        if display_parent.startswith(home):
            display_parent = "~" + display_parent[len(home) :]
        results.append(
            SearchResult(
                kind="files",
                title=path.name,
                subtitle=display_parent,
                action="open_file",
                target=str(path),
                score=round(score, 2),
                meta={"size": size, "mtime": mtime, "is_dir": path.is_dir()},
            )
        )
    results.sort(key=lambda r: (-r.score, -float(r.meta.get("mtime", 0.0)), r.title.lower()))
    return results[:limit]


def clipboard_entries() -> tuple[list[dict[str, str]], dict[str, Any]]:
    """Return real clipboard entries and honest backend status."""
    if shutil.which("cliphist"):
        try:
            proc = run_cmd(["cliphist", "list"], timeout=3.0)
        except (OSError, subprocess.TimeoutExpired) as exc:
            return [], {"available": False, "source": "cliphist", "reason": f"cliphist failed: {exc}"}
        if proc.returncode != 0:
            detail = (proc.stderr or proc.stdout).strip() or f"exit {proc.returncode}"
            return [], {"available": False, "source": "cliphist", "reason": f"cliphist error: {detail}"}
        items: list[dict[str, str]] = []
        for raw in proc.stdout.splitlines():
            if not raw.strip():
                continue
            if "\t" in raw:
                clip_id, preview = raw.split("\t", 1)
            else:
                parts = raw.split(None, 1)
                clip_id = parts[0]
                preview = parts[1] if len(parts) > 1 else ""
            items.append({"id": clip_id, "preview": preview, "raw": raw, "source": "cliphist"})
        return items, {"available": True, "source": "cliphist", "reason": ""}

    if shutil.which("wl-paste") and os.environ.get("WAYLAND_DISPLAY"):
        try:
            proc = run_cmd(["wl-paste", "--no-newline"], timeout=2.0)
        except (OSError, subprocess.TimeoutExpired) as exc:
            return [], {"available": False, "source": "wl-paste", "reason": f"wl-paste failed: {exc}"}
        if proc.returncode != 0:
            detail = (proc.stderr or proc.stdout).strip() or "clipboard empty or unavailable"
            return [], {"available": False, "source": "wl-paste", "reason": detail}
        if not proc.stdout:
            return [], {"available": True, "source": "wl-paste", "reason": "clipboard is empty"}
        preview = " ".join(proc.stdout.splitlines())[:240]
        return (
            [{"id": "current", "preview": preview, "raw": proc.stdout, "source": "wl-paste"}],
            {"available": True, "source": "wl-paste", "reason": ""},
        )

    reason = "cliphist not installed"
    if not shutil.which("wl-paste"):
        reason += " and wl-paste not installed"
    elif not os.environ.get("WAYLAND_DISPLAY"):
        reason += " and WAYLAND_DISPLAY is unset"
    return [], {"available": False, "source": None, "reason": reason}


def search_clipboard(query: str, *, limit: int = 20) -> tuple[list[SearchResult], dict[str, Any]]:
    entries, status = clipboard_entries()
    results: list[SearchResult] = []
    for idx, item in enumerate(entries):
        score = fuzzy_score(query, item["preview"])
        if score <= 0:
            continue
        # Slight recency preference for earlier cliphist lines.
        adjusted = score + max(0.0, 5.0 - idx * 0.1)
        title = item["preview"][:96] if item["preview"] else f"Clipboard #{item['id']}"
        results.append(
            SearchResult(
                kind="clipboard",
                title=title,
                subtitle=f"Clipboard ({item['source']} #{item['id']})",
                action="copy_clipboard",
                target=item["id"],
                score=round(adjusted, 2),
                meta={"source": item["source"], "raw": item["raw"]},
            )
        )
    results.sort(key=lambda r: -r.score)
    return results[:limit], status


def _builtin_commands() -> list[tuple[str, str, list[str]]]:
    cmds: list[tuple[str, str, list[str]]] = []
    frost_bin = REPO_ROOT / "frost"
    if frost_bin.is_file() and os.access(frost_bin, os.X_OK):
        for action, desc in FROST_ACTIONS:
            cmds.append((f"frost {action}", desc, [str(frost_bin), action]))
    run_bin = PRODUCTIVITY_DIR / "run"
    if run_bin.is_file() and os.access(run_bin, os.X_OK):
        cmds.append(("overview", "Productivity: open window thumbnail overview", [str(run_bin), "overview"]))
        cmds.append(("previews", "Productivity: inspect preview capabilities", [str(run_bin), "previews", "--capabilities"]))
        for layout, desc in TILE_LAYOUT_ACTIONS:
            cmds.append((f"tile {layout}", desc, [str(run_bin), "tile", "--layout", layout]))
    return cmds


def search_commands(query: str, *, limit: int = 20, include_path: bool = True) -> list[SearchResult]:
    results: list[SearchResult] = []
    for name, desc, argv in _builtin_commands():
        score = max(fuzzy_score(query, name) * 1.15, fuzzy_score(query, desc) * 0.75)
        if score > 0:
            results.append(
                SearchResult(
                    kind="commands",
                    title=name,
                    subtitle=desc,
                    action="run_command",
                    target=shlex.join(argv),
                    score=round(score + 10.0, 2),
                    meta={"argv": argv, "builtin": True},
                )
            )
    if include_path:
        seen: set[str] = set()
        for raw_dir in os.environ.get("PATH", "").split(os.pathsep):
            if not raw_dir:
                continue
            d = Path(raw_dir)
            if not d.is_dir():
                continue
            try:
                names = os.listdir(d)
            except OSError:
                continue
            for name in names:
                if name in seen:
                    continue
                score = fuzzy_score(query, name)
                if score <= 0:
                    continue
                full = d / name
                if not (full.is_file() and os.access(full, os.X_OK)):
                    continue
                seen.add(name)
                results.append(
                    SearchResult(
                        kind="commands",
                        title=name,
                        subtitle=str(full),
                        action="run_command",
                        target=str(full),
                        score=round(score, 2),
                        meta={"argv": [str(full)], "builtin": False},
                    )
                )
    results.sort(key=lambda r: (-r.score, r.title.lower()))
    return results[:limit]


def search_all(
    query: str,
    *,
    kind: str = "all",
    limit: int = 24,
    roots: list[Path] | None = None,
    app_dirs: list[Path] | None = None,
) -> dict[str, Any]:
    if kind not in KINDS:
        raise ValueError(f"Unsupported search kind: {kind!r}")
    effective_kind, effective_query = parse_query_prefix(query, kind)
    items: list[SearchResult] = []
    sources: dict[str, Any] = {}
    per_kind_limit = limit if effective_kind != "all" else max(6, limit // 2)

    if effective_kind in ("all", "apps"):
        apps = search_apps(effective_query, limit=per_kind_limit, app_dirs=app_dirs)
        items.extend(apps)
        sources["apps"] = {"available": True, "count": len(apps)}
    if effective_kind in ("all", "files"):
        files = search_files(effective_query, limit=per_kind_limit, roots=roots)
        items.extend(files)
        sources["files"] = {"available": True, "count": len(files)}
    if effective_kind in ("all", "clipboard"):
        clips, clip_status = search_clipboard(effective_query, limit=per_kind_limit)
        items.extend(clips)
        sources["clipboard"] = {**clip_status, "count": len(clips)}
    if effective_kind in ("all", "commands"):
        cmds = search_commands(effective_query, limit=per_kind_limit, include_path=bool(effective_query))
        items.extend(cmds)
        sources["commands"] = {"available": True, "count": len(cmds)}

    items.sort(key=lambda r: (-r.score, r.kind, r.title.lower()))
    trimmed = items[:limit]
    return {
        "query": query,
        "effective_query": effective_query,
        "kind": effective_kind,
        "results": [r.to_dict() for r in trimmed],
        "sources": sources,
    }


def execute_result(result: dict[str, Any] | SearchResult) -> dict[str, Any]:
    item = result.to_dict() if isinstance(result, SearchResult) else result
    action = item.get("action", "")
    target = str(item.get("target", ""))
    meta = item.get("meta") or {}

    if action == "launch_app":
        argv = meta.get("argv")
        if not argv:
            entry = _parse_desktop_file(Path(target))
            if not entry:
                raise UnavailableError(f"Desktop entry unreadable: {target}")
            argv = strip_desktop_exec(entry["exec"])
        if not argv:
            raise UnavailableError("Desktop entry has empty Exec command.")
        if meta.get("terminal"):
            term = shutil.which("xdg-terminal-exec") or shutil.which("foot") or shutil.which("kitty") or shutil.which("alacritty")
            if not term:
                raise UnavailableError("No terminal emulator found to launch terminal app.")
            argv = [term, "-e", *argv] if Path(term).name != "xdg-terminal-exec" else [term, *argv]
        subprocess.Popen(
            argv,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
        )
        return {"ok": True, "action": action, "launched": argv}

    if action == "open_file":
        opener = shutil.which("xdg-open")
        if not opener:
            raise UnavailableError("xdg-open is not installed.")
        subprocess.Popen(
            [opener, target],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
        )
        return {"ok": True, "action": action, "opened": target}

    if action == "copy_clipboard":
        if not shutil.which("wl-copy"):
            raise UnavailableError("wl-copy is not installed.")
        source = meta.get("source")
        if source == "cliphist":
            if not shutil.which("cliphist"):
                raise UnavailableError("cliphist is not installed.")
            raw = str(meta.get("raw") or target)
            decoded = run_cmd(["cliphist", "decode"], input_bytes=raw.encode("utf-8"), text=False, timeout=3.0)
            if decoded.returncode != 0:
                raise UnavailableError(decoded.stderr.decode("utf-8", errors="replace").strip() or "cliphist decode failed")
            payload = decoded.stdout
        else:
            payload = str(meta.get("raw", "")).encode("utf-8")
        copied = run_cmd(["wl-copy"], input_bytes=payload, text=False, timeout=3.0)
        if copied.returncode != 0:
            raise UnavailableError(copied.stderr.decode("utf-8", errors="replace").strip() or "wl-copy failed")
        return {"ok": True, "action": action, "copied_bytes": len(payload)}

    if action == "run_command":
        argv = meta.get("argv") or shlex.split(target)
        if not argv:
            raise UnavailableError("Empty command.")
        if meta.get("builtin"):
            proc = run_cmd([str(a) for a in argv], timeout=15.0)
            return {
                "ok": proc.returncode == 0,
                "action": action,
                "returncode": proc.returncode,
                "stdout": proc.stdout.strip(),
                "stderr": proc.stderr.strip(),
            }
        subprocess.Popen(
            [str(a) for a in argv],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
        )
        return {"ok": True, "action": action, "launched": argv}

    raise ValueError(f"Unsupported search action: {action!r}")
