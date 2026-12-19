"""Validated user preferences shared by the GUI and compositor renderer."""

import json
import os
import re
import tempfile
from pathlib import Path

FILE = (
    Path(os.getenv("XDG_CONFIG_HOME") or Path.home() / ".config")
    / "frost/settings.json"
)
DEFAULT = dict(
    radius=18,
    blur=0,
    opacity=0,
    speed=100,
    shadow=24,
    accent="fff2ec",
    power="balanced",
    spring=False,
    whole_window=False,
    apps={},
)
LIMITS = dict(
    radius=(0, 40), blur=(0, 12), opacity=(0, 100), speed=(50, 200), shadow=(0, 50)
)


def validate(values):
    if not isinstance(values, dict) or set(values) - set(DEFAULT):
        raise ValueError("Invalid Frost preferences")
    p = {**DEFAULT, **values}
    for key, (low, high) in LIMITS.items():
        if type(p[key]) is not int or not low <= p[key] <= high:
            raise ValueError(f"{key} must be between {low} and {high}")
    if (
        p["power"] not in ("balanced", "performance", "battery")
        or type(p["spring"]) is not bool
        or type(p["whole_window"]) is not bool
    ):
        raise ValueError("Invalid power or motion setting")
    if not isinstance(p["accent"], str) or not re.fullmatch(
        "[a-fA-F0-9]{6}", p["accent"]
    ):
        raise ValueError("Use a six-digit hex accent")
    if not isinstance(p["apps"], dict):
        raise ValueError("Expected app class and opacity pairs")
    for name, percent in p["apps"].items():
        if (
            not re.fullmatch(r"[a-zA-Z0-9_.-]{1,128}", name)
            or type(percent) is not int
            or not 20 <= percent <= 100
        ):
            raise ValueError("Use app.class=20 through app.class=100")
    return p


def load():
    return validate(json.loads(FILE.read_text()) if FILE.exists() else {})


def save(values):
    FILE.parent.mkdir(parents=True, exist_ok=True)
    data = json.dumps(validate(values), indent=2)
    with tempfile.NamedTemporaryFile("w", dir=FILE.parent, delete=False) as tmp:
        tmp.write(data)
    os.replace(tmp.name, FILE)


def bg_alpha(profile_name, p):
    """Return background-only opacity for terminals/GTK4, or None when disabled."""
    if p["power"] == "battery" or p["whole_window"] or profile_name == "off":
        return None
    if p["opacity"]:
        return max(0.2, p["opacity"] / 100)
    return {"mist": 0.64, "frost": 0.76, "ink": 0.88}[profile_name]


def customize(body, kind, profile, p):
    active, inactive, size = profile
    if p["opacity"]:
        active = max(0.2, p["opacity"] / 100)
        inactive = max(0.2, active - 0.06)
    size = p["blur"] or size
    if p["power"] != "balanced":
        size = min(size, 3)
        body = body.replace("passes = 3", "passes = 1")
    if p["power"] == "battery":
        body = body.replace("enabled = true", "enabled = false")
        body = body.replace("blur = true", "blur = false")
        active = inactive = 1
    if p["whole_window"]:
        alpha = f"{active:g} override {inactive:g} override 1 override"
        glass_opacity = f"{active:g}"
    else:
        # Keep text, outlines, icons, and images 100% opaque; translucent
        # backgrounds are configured separately via surface_glass.py.
        alpha = "1 override 1 override 1 override"
        glass_opacity = "1"
    hg_enabled = "false" if p["power"] == "battery" else "true"
    hg_passes = "1" if p["power"] != "balanced" else "3"
    hg_chroma = "0.0" if p["power"] != "balanced" else "0.55"
    hg_blur = f"{max(0.5, size * 0.36):.2f}"
    body = (
        body.replace("@ALPHA@", alpha)
        .replace("@SIZE@", str(size))
        .replace("@GLASS_OPACITY@", glass_opacity)
        .replace("@HG_ENABLED@", hg_enabled)
        .replace("@HG_PASSES@", hg_passes)
        .replace("@HG_CHROMA@", hg_chroma)
        .replace("@HG_BLUR@", hg_blur)
    )
    body = body.replace("rounding = 18", f"rounding = {p['radius']}")
    body = body.replace("fff2eccc", p["accent"] + "cc")
    body = body.replace("fff2ecff", p["accent"] + "ff")
    body = body.replace("range = 24", f"range = {p['shadow'] or 1}")
    if not p["shadow"] or p["power"] == "performance":
        body = re.sub(r"(shadow =? ?\{\s*enabled = )true", r"\g<1>false", body)
    if kind == "lua":
        body = body.replace("speed = speed,", f"speed = speed * 100 / {p['speed']},")
        if p["spring"] and p["power"] != "battery":
            body += f'\nhl.curve("frostSpring", {{ type = "spring", stiffness = {220 * (p["speed"] / 100) ** 2:.2f}, damping = {25 * p["speed"] / 100:.2f}, mass = 1 }})\n'
            for leaf in ("windowsMove", "windowsIn"):
                style = ', style = "popin 94%"' if leaf == "windowsIn" else ""
                body += f'hl.animation({{ leaf = "{leaf}", enabled = true, speed = 3, spring = "frostSpring"{style} }})\n'
    else:
        body = re.sub(
            r"(animation = \w+, 1, )([0-9.]+)",
            lambda m: m[1] + f"{float(m[2]) * 100 / p['speed']:.2f}",
            body,
        )
        if p["power"] == "battery":
            body = body.replace("animations {", "animations {\n    enabled = false")
    for name, percent in {"frost-foot": 100, **p["apps"]}.items():
        pattern = "^" + name.replace(".", "[.]") + "$"
        value = 1 if p["power"] == "battery" else percent / 100
        rule = f"{value:g} override {value:g} override 1 override"
        if kind == "lua":
            body += f'hl.window_rule({{ match = {{ class = "{pattern}" }}, opacity = "{rule}" }})\n'
        else:
            body += f"windowrule = opacity {rule}, match:class {pattern}\n"
    return body
