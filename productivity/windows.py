"""Real Hyprland window overview, thumbnail capture, activation, and smart tiling."""

from __future__ import annotations

import math


import os
from pathlib import Path
import shutil
import subprocess
from typing import Any

from system import (
    UnavailableError,
    cache_dir,
    digest_key,
    hyprctl_dispatch,
    hyprctl_json,
    run_cmd,
    validate_window_address,
)

LAYOUTS = (
    "auto",
    "master-stack",
    "grid",
    "columns",
    "rows",
    "bsp",
    "focus",
    "split-h",
    "split-v",
    "restore-tiled",
)


def uses_lua():
    config = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config")
    return (config / "hypr/hyprland.lua").is_file()


def _rect_intersects(
    a: tuple[int, int, int, int], b: tuple[int, int, int, int]
) -> bool:
    ax, ay, aw, ah = a
    bx, by, bw, bh = b
    return ax < bx + bw and ax + aw > bx and ay < by + bh and ay + ah > by


def _usable_monitor_rect(monitor: dict[str, Any]) -> tuple[int, int, int, int]:
    """Return usable logical (x, y, width, height) inside reserved bar/dock insets."""
    x = int(monitor.get("x", 0))
    y = int(monitor.get("y", 0))
    raw_w = float(monitor.get("width", 1920))
    raw_h = float(monitor.get("height", 1080))
    scale = float(monitor.get("scale", 1.0) or 1.0)
    transform = int(monitor.get("transform", 0) or 0)
    if transform in (1, 3, 5, 7):
        raw_w, raw_h = raw_h, raw_w
    logical_w = max(1, round(raw_w / scale))
    logical_h = max(1, round(raw_h / scale))
    reserved = monitor.get("reserved") or [0, 0, 0, 0]
    if len(reserved) == 4:
        left, top, right, bottom = (int(v) for v in reserved)
    else:
        left = top = right = bottom = 0
    return (
        x + left,
        y + top,
        max(1, logical_w - left - right),
        max(1, logical_h - top - bottom),
    )


def _normalize_window(
    client: dict[str, Any],
    active_ws_by_monitor: dict[int, int],
    monitors_by_id: dict[int, dict[str, Any]],
    active_address: str,
) -> dict[str, Any]:
    at = client.get("at") or [0, 0]
    size = client.get("size") or [0, 0]
    ws = client.get("workspace") or {}
    ws_id = int(ws.get("id", -1))
    mon_id = int(client.get("monitor", 0))
    monitor = monitors_by_id.get(mon_id)
    on_active_ws = active_ws_by_monitor.get(mon_id) == ws_id
    return {
        "address": str(client.get("address", "")),
        "title": str(
            client.get("title", "") or client.get("initialTitle", "") or "(untitled)"
        ),
        "class": str(client.get("class", "") or client.get("initialClass", "")),
        "workspace_id": ws_id,
        "workspace_name": str(ws.get("name", ws_id)),
        "monitor_id": mon_id,
        "monitor_name": str(monitor.get("name", "")) if monitor else "",
        "at": [int(at[0]), int(at[1])],
        "size": [int(size[0]), int(size[1])],
        "floating": bool(client.get("floating", False)),
        "fullscreen": int(client.get("fullscreen", 0) or 0),
        "pinned": bool(client.get("pinned", False)),
        "mapped": bool(client.get("mapped", True)),
        "hidden": bool(client.get("hidden", False)),
        "focus_history_id": int(client.get("focusHistoryID", 9999)),
        "focused": str(client.get("address", "")) == active_address,
        "on_active_workspace": on_active_ws,
    }


def _annotate_occlusion(windows: list[dict[str, Any]]) -> None:
    """Mark visible windows that may be occluded by higher-priority floating/fullscreen windows."""
    by_ws: dict[tuple[int, int], list[dict[str, Any]]] = {}
    for win in windows:
        if win["on_active_workspace"] and win["mapped"] and not win["hidden"]:
            by_ws.setdefault((win["monitor_id"], win["workspace_id"]), []).append(win)
    for ws_wins in by_ws.values():
        fullscreen_wins = [w for w in ws_wins if w["fullscreen"]]
        floating_wins = [w for w in ws_wins if w["floating"] and not w["fullscreen"]]
        for win in ws_wins:
            rect = (win["at"][0], win["at"][1], win["size"][0], win["size"][1])
            occluded = False
            if not win["fullscreen"]:
                if any(f["address"] != win["address"] for f in fullscreen_wins):
                    occluded = True
                elif not win["floating"]:
                    for fl in floating_wins:
                        frect = (fl["at"][0], fl["at"][1], fl["size"][0], fl["size"][1])
                        if _rect_intersects(rect, frect):
                            occluded = True
                            break
                else:
                    for other in floating_wins:
                        if other["address"] == win["address"]:
                            continue
                        if other["focus_history_id"] < win["focus_history_id"]:
                            orect = (
                                other["at"][0],
                                other["at"][1],
                                other["size"][0],
                                other["size"][1],
                            )
                            if _rect_intersects(rect, orect):
                                occluded = True
                                break
            win["occluded"] = occluded
    for win in windows:
        win.setdefault("occluded", False)


def snapshot_hyprland() -> dict[str, Any]:
    clients = hyprctl_json("clients")
    monitors = hyprctl_json("monitors")
    workspaces = hyprctl_json("workspaces")
    try:
        active_ws = hyprctl_json("activeworkspace")
    except UnavailableError:
        active_ws = {}
    try:
        active_win = hyprctl_json("activewindow")
    except UnavailableError:
        active_win = {}

    monitors_by_id = {int(m.get("id", idx)): m for idx, m in enumerate(monitors)}
    active_ws_by_monitor = {
        int(m.get("id", idx)): int((m.get("activeWorkspace") or {}).get("id", -1))
        for idx, m in enumerate(monitors)
    }
    active_address = (
        str(active_win.get("address", "")) if isinstance(active_win, dict) else ""
    )

    normalized = [
        _normalize_window(c, active_ws_by_monitor, monitors_by_id, active_address)
        for c in clients
        if c.get("mapped", True) and not c.get("hidden", False) and c.get("address")
    ]
    _annotate_occlusion(normalized)
    normalized.sort(
        key=lambda w: (
            0 if w["on_active_workspace"] else 1,
            w["workspace_id"],
            w["focus_history_id"],
            w["address"],
        )
    )
    return {
        "windows": normalized,
        "monitors": monitors,
        "workspaces": workspaces,
        "active_workspace_id": int(active_ws.get("id", -1))
        if isinstance(active_ws, dict)
        else -1,
        "active_window_address": active_address,
    }


def capture_window_thumbnail(
    window: dict[str, Any],
    *,
    force: bool = False,
) -> dict[str, Any]:
    """Capture real visible pixels for an active-workspace Hyprland window using grim."""
    addr = window.get("address", "")
    w, h = window.get("size", [0, 0])
    x, y = window.get("at", [0, 0])

    if not window.get("on_active_workspace"):
        return {
            "thumbnail_path": None,
            "thumbnail_status": "unavailable",
            "thumbnail_reason": (
                f"Window is on inactive workspace {window.get('workspace_name')}; "
                "Hyprland grim capture only sees active workspaces."
            ),
        }
    if (
        w <= 0
        or h <= 0
        or not window.get("mapped", True)
        or window.get("hidden", False)
    ):
        return {
            "thumbnail_path": None,
            "thumbnail_status": "unavailable",
            "thumbnail_reason": "Window is hidden, unmapped, or has zero size.",
        }
    if not shutil.which("grim"):
        return {
            "thumbnail_path": None,
            "thumbnail_status": "unavailable",
            "thumbnail_reason": "grim is not installed.",
        }
    if not (
        os.environ.get("WAYLAND_DISPLAY")
        and os.environ.get("HYPRLAND_INSTANCE_SIGNATURE")
    ):
        return {
            "thumbnail_path": None,
            "thumbnail_status": "unavailable",
            "thumbnail_reason": "Active Wayland/Hyprland session required for grim capture.",
        }

    key = digest_key(addr, x, y, w, h, window.get("workspace_id"), window.get("title"))
    out_path = cache_dir("thumbnails") / f"{key}.png"
    if not force and out_path.is_file() and out_path.stat().st_size > 0:
        status = "occluded_region" if window.get("occluded") else "captured"
        return {
            "thumbnail_path": str(out_path),
            "thumbnail_status": status,
            "thumbnail_reason": "Overlapped by another window on this workspace."
            if window.get("occluded")
            else "",
        }

    geometry = f"{x},{y} {w}x{h}"
    tmp_path = out_path.with_suffix(".tmp.png")
    try:
        proc = run_cmd(["grim", "-g", geometry, str(tmp_path)], timeout=4.0)
    except (OSError, subprocess.TimeoutExpired) as exc:
        tmp_path.unlink(missing_ok=True)
        return {
            "thumbnail_path": None,
            "thumbnail_status": "unavailable",
            "thumbnail_reason": f"grim failed: {exc}",
        }
    if proc.returncode != 0 or not tmp_path.is_file() or tmp_path.stat().st_size == 0:
        tmp_path.unlink(missing_ok=True)
        detail = (proc.stderr or proc.stdout).strip() or f"exit {proc.returncode}"
        return {
            "thumbnail_path": None,
            "thumbnail_status": "unavailable",
            "thumbnail_reason": f"grim failed: {detail}",
        }
    os.replace(tmp_path, out_path)
    status = "occluded_region" if window.get("occluded") else "captured"
    return {
        "thumbnail_path": str(out_path),
        "thumbnail_status": status,
        "thumbnail_reason": "Overlapped by another window on this workspace."
        if window.get("occluded")
        else "",
    }


def overview_data(
    *,
    workspace_id: int | None = None,
    thumbnails: bool = True,
    force_thumbnails: bool = False,
) -> dict[str, Any]:
    snap = snapshot_hyprland()
    windows = snap["windows"]
    if workspace_id is not None:
        windows = [w for w in windows if w["workspace_id"] == workspace_id]
    enriched: list[dict[str, Any]] = []
    for win in windows:
        item = dict(win)
        if thumbnails:
            item.update(capture_window_thumbnail(item, force=force_thumbnails))
        else:
            item.update(
                {
                    "thumbnail_path": None,
                    "thumbnail_status": "skipped",
                    "thumbnail_reason": "Thumbnails skipped by caller.",
                }
            )
        enriched.append(item)
    return {
        "active_workspace_id": snap["active_workspace_id"],
        "active_window_address": snap["active_window_address"],
        "workspace_filter": workspace_id,
        "windows": enriched,
        "workspaces": snap["workspaces"],
        "monitors": snap["monitors"],
    }


def activate_window(address: str) -> dict[str, Any]:
    valid = validate_window_address(address)
    if uses_lua():
        output = hyprctl_dispatch(
            "dispatch", f'hl.dsp.focus({{ window = "address:{valid}" }})'
        )
    else:
        output = hyprctl_dispatch("dispatch", "focuswindow", f"address:{valid}")
    return {"ok": True, "address": valid, "output": output}


def resolve_auto_layout(count: int) -> str:
    if count <= 1:
        return "focus"
    if count == 2:
        return "split-h"
    if count == 3:
        return "master-stack"
    if count == 4:
        return "grid"
    return "bsp"


def _apply_gap(rect: tuple[int, int, int, int], gap: int) -> tuple[int, int, int, int]:
    x, y, w, h = rect
    half = gap // 2
    nw = max(120, w - gap)
    nh = max(80, h - gap)
    return (x + half, y + half, nw, nh)


def _bsp_rects(
    count: int, rect: tuple[int, int, int, int], ratio: float
) -> list[tuple[int, int, int, int]]:
    if count <= 0:
        return []
    if count == 1:
        return [rect]
    x, y, w, h = rect
    left_count = (count + 1) // 2
    right_count = count - left_count
    if w >= h:
        split = max(1, round(w * ratio))
        return _bsp_rects(left_count, (x, y, split, h), 0.5) + _bsp_rects(
            right_count, (x + split, y, w - split, h), 0.5
        )
    split = max(1, round(h * ratio))
    return _bsp_rects(left_count, (x, y, w, split), 0.5) + _bsp_rects(
        right_count, (x, y + split, w, h - split), 0.5
    )


def compute_tile_rects(
    count: int,
    area: tuple[int, int, int, int],
    layout: str,
    *,
    ratio: float = 0.58,
    gap: int = 12,
) -> tuple[str, list[tuple[int, int, int, int]]]:
    """Compute exact (x, y, w, h) rectangles inside `area` for `count` windows."""
    if layout not in LAYOUTS:
        raise ValueError(
            f"Unknown layout {layout!r}; expected one of {', '.join(LAYOUTS)}"
        )
    if count <= 0:
        return (layout, [])
    ratio = max(0.3, min(0.8, float(ratio)))
    gap = max(0, min(64, int(gap)))
    resolved = resolve_auto_layout(count) if layout == "auto" else layout
    if resolved == "restore-tiled":
        return (resolved, [])

    x0, y0, w0, h0 = area
    outer = gap
    inner_x = x0 + outer // 2
    inner_y = y0 + outer // 2
    inner_w = max(120, w0 - outer)
    inner_h = max(80, h0 - outer)

    raw_rects: list[tuple[int, int, int, int]] = []
    if resolved == "focus":
        if count == 1:
            fw = max(120, round(inner_w * 0.84))
            fh = max(80, round(inner_h * 0.90))
            fx = inner_x + (inner_w - fw) // 2
            fy = inner_y + (inner_h - fh) // 2
            return (resolved, [(fx, fy, fw, fh)])
        resolved = "master-stack"

    if resolved == "split-h":
        cols = count
        col_w = inner_w // cols
        for i in range(cols):
            rw = col_w if i < cols - 1 else inner_w - col_w * (cols - 1)
            raw_rects.append((inner_x + i * col_w, inner_y, rw, inner_h))
    elif resolved == "split-v":
        rows = count
        row_h = inner_h // rows
        for i in range(rows):
            rh = row_h if i < rows - 1 else inner_h - row_h * (rows - 1)
            raw_rects.append((inner_x, inner_y + i * row_h, inner_w, rh))
    elif resolved == "columns":
        col_w = inner_w // count
        for i in range(count):
            rw = col_w if i < count - 1 else inner_w - col_w * (count - 1)
            raw_rects.append((inner_x + i * col_w, inner_y, rw, inner_h))
    elif resolved == "rows":
        row_h = inner_h // count
        for i in range(count):
            rh = row_h if i < count - 1 else inner_h - row_h * (count - 1)
            raw_rects.append((inner_x, inner_y + i * row_h, inner_w, rh))
    elif resolved == "master-stack":
        if count == 1:
            raw_rects.append((inner_x, inner_y, inner_w, inner_h))
        else:
            mw = round(inner_w * ratio)
            sw = inner_w - mw
            raw_rects.append((inner_x, inner_y, mw, inner_h))
            stack_n = count - 1
            sh = inner_h // stack_n
            for i in range(stack_n):
                rh = sh if i < stack_n - 1 else inner_h - sh * (stack_n - 1)
                raw_rects.append((inner_x + mw, inner_y + i * sh, sw, rh))
    elif resolved == "grid":
        cols = max(1, math.ceil(math.sqrt(count)))
        rows = max(1, math.ceil(count / cols))
        row_h = inner_h // rows
        idx = 0
        for r in range(rows):
            remaining = count - idx
            row_cols = cols if r < rows - 1 else remaining
            col_w = inner_w // row_cols
            rh = row_h if r < rows - 1 else inner_h - row_h * (rows - 1)
            for c in range(row_cols):
                rw = col_w if c < row_cols - 1 else inner_w - col_w * (row_cols - 1)
                raw_rects.append((inner_x + c * col_w, inner_y + r * row_h, rw, rh))
                idx += 1
    elif resolved == "bsp":
        raw_rects = _bsp_rects(count, (inner_x, inner_y, inner_w, inner_h), ratio)

    return (resolved, [_apply_gap(rect, gap) for rect in raw_rects])


def plan_smart_tile(
    snap: dict[str, Any],
    layout: str = "auto",
    *,
    workspace_id: int | None = None,
    ratio: float = 0.58,
    gap: int = 12,
) -> dict[str, Any]:
    if layout not in LAYOUTS:
        raise ValueError(
            f"Unknown layout {layout!r}; expected one of {', '.join(LAYOUTS)}"
        )
    target_ws = (
        workspace_id if workspace_id is not None else snap["active_workspace_id"]
    )
    if target_ws < 0:
        raise UnavailableError("Could not determine target workspace ID.")

    eligible = [
        w
        for w in snap["windows"]
        if w["workspace_id"] == target_ws
        and not w["pinned"]
        and not w["fullscreen"]
        and w["address"]
    ]
    # Keep focused window first so it becomes master/primary.
    eligible.sort(
        key=lambda w: (w["focus_history_id"], w["at"][1], w["at"][0], w["address"])
    )

    if not eligible:
        return {
            "workspace_id": target_ws,
            "requested_layout": layout,
            "resolved_layout": resolve_auto_layout(0) if layout == "auto" else layout,
            "monitor_area": None,
            "assignments": [],
            "batch": "",
        }

    if layout == "restore-tiled":
        commands: list[str] = []
        assignments: list[dict[str, Any]] = []
        for win in eligible:
            addr = validate_window_address(win["address"])
            if win["floating"]:
                commands.append(
                    f'dispatch hl.dsp.window.float({{ action = "off", window = "address:{addr}" }})'
                    if uses_lua()
                    else f"dispatch settiled address:{addr}"
                )
            assignments.append(
                {
                    "address": addr,
                    "title": win["title"],
                    "class": win["class"],
                    "action": "settiled" if win["floating"] else "unchanged",
                }
            )
        return {
            "workspace_id": target_ws,
            "requested_layout": layout,
            "resolved_layout": "restore-tiled",
            "monitor_area": None,
            "assignments": assignments,
            "batch": "; ".join(commands),
        }

    mon_id = eligible[0]["monitor_id"]
    monitor = next(
        (m for m in snap["monitors"] if int(m.get("id", -1)) == mon_id),
        snap["monitors"][0] if snap["monitors"] else {"width": 1920, "height": 1080},
    )
    area = _usable_monitor_rect(monitor)
    resolved, rects = compute_tile_rects(
        len(eligible), area, layout, ratio=ratio, gap=gap
    )

    commands = []
    assignments = []
    for win, (x, y, w, h) in zip(eligible, rects):
        addr = validate_window_address(win["address"])
        if not win["floating"]:
            commands.append(
                f'dispatch hl.dsp.window.float({{ action = "on", window = "address:{addr}" }})'
                if uses_lua()
                else f"dispatch setfloating address:{addr}"
            )
        commands.append(
            f'dispatch hl.dsp.window.resize({{ window = "address:{addr}", x = {w}, y = {h} }})'
            if uses_lua()
            else f"dispatch resizewindowpixel exact {w} {h},address:{addr}"
        )
        commands.append(
            f'dispatch hl.dsp.window.move({{ window = "address:{addr}", x = {x}, y = {y} }})'
            if uses_lua()
            else f"dispatch movewindowpixel exact {x} {y},address:{addr}"
        )
        assignments.append(
            {
                "address": addr,
                "title": win["title"],
                "class": win["class"],
                "rect": {"x": x, "y": y, "width": w, "height": h},
            }
        )
    return {
        "workspace_id": target_ws,
        "requested_layout": layout,
        "resolved_layout": resolved,
        "monitor_area": {
            "x": area[0],
            "y": area[1],
            "width": area[2],
            "height": area[3],
        },
        "assignments": assignments,
        "batch": "; ".join(commands),
    }


def apply_smart_tile(
    layout: str = "auto",
    *,
    workspace_id: int | None = None,
    ratio: float = 0.58,
    gap: int = 12,
    dry_run: bool = False,
) -> dict[str, Any]:
    snap = snapshot_hyprland()
    plan = plan_smart_tile(
        snap, layout, workspace_id=workspace_id, ratio=ratio, gap=gap
    )
    plan["dry_run"] = dry_run
    if dry_run or not plan["batch"]:
        plan["applied"] = False
        return plan
    output = hyprctl_dispatch("--batch", plan["batch"])
    plan["applied"] = True
    plan["output"] = output
    return plan
