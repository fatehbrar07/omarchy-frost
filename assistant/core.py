"""Shared review gate, secret scanning, theme loading, and safe subprocess helpers."""
from __future__ import annotations

from dataclasses import dataclass, field
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tomllib

REPO_ROOT = Path(__file__).resolve().parents[1]
THEME_PATH = REPO_ROOT / "theme" / "colors.toml"

DEFAULT_COLORS = {
    "background": "#201c2b",
    "dark_background": "#181523",
    "darker_background": "#100f1b",
    "lighter_background": "#30293e",
    "selection": "#49405e",
    "muted": "#635975",
    "foreground": "#eee8fc",
    "dark_foreground": "#aea2bd",
    "light_foreground": "#fff4e8",
    "accent": "#efc4a6",
    "magenta": "#d3aff7",
    "green": "#acdabd",
    "yellow": "#f5d49e",
    "red": "#fa939c",
    "cyan": "#95d7dd",
    "blue": "#adbef8",
}

SECRET_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("private key block", re.compile(r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----[\s\S]*?-----END [A-Z0-9 ]*PRIVATE KEY-----")),
    ("OpenAI-style key", re.compile(r"\bsk-[A-Za-z0-9_-]{16,}\b")),
    ("AWS access key", re.compile(r"\bAKIA[0-9A-Z]{16}\b")),
    ("GitHub token", re.compile(r"\b(?:gh[pousr]|github_pat)_[A-Za-z0-9_]{20,}\b")),
    ("Slack token", re.compile(r"\bxox[baprs]-[A-Za-z0-9-]{16,}\b")),
    ("Google API key", re.compile(r"\bAIza[0-9A-Za-z_-]{20,}\b")),
    ("Bearer token", re.compile(r"(?i)\bBearer\s+[A-Za-z0-9._~+/=-]{16,}")),
    ("secret assignment", re.compile(r"(?i)\b(?:api[_-]?key|client[_-]?secret|secret|password|passwd|(?:access|auth|refresh|bot|api)?[_-]?token)\s*[:=]\s*['\"]?[^\s'\"]{8,}")),
]

MAX_TEXT_PREVIEW_BYTES = 16_384


class ReviewRequiredError(RuntimeError):
    """Raised when code tries to send context without explicit user review."""


@dataclass
class Attachment:
    """Explicitly selected text snippet or local image staged for user review."""

    kind: str  # "text" | "image" | "file"
    source: str
    content: str = ""
    path: str = ""

    @property
    def byte_size(self) -> int:
        if self.kind == "image" and self.path:
            try:
                return Path(self.path).stat().st_size
            except OSError:
                return 0
        return len(self.content.encode("utf-8", errors="replace"))


@dataclass
class ContextBundle:
    """Everything that would be sent to Hermes; requires approved=True to transmit."""

    feature: str
    prompt: str
    attachments: list[Attachment] = field(default_factory=list)
    approved: bool = False
    allow_secret_warnings: bool = False

    def render_payload(self) -> str:
        sections: list[str] = [self.prompt.strip()]
        text_items = [a for a in self.attachments if a.kind in {"text", "file"} and a.content.strip()]
        if text_items:
            sections.append("\n---\nReviewed context attached by user:")
            for idx, item in enumerate(text_items, 1):
                sections.append(f"\n[{idx}] Source: {item.source}\n{item.content.rstrip()}")
        return "\n".join(sections).strip() + "\n"

    def image_paths(self) -> list[str]:
        return [a.path for a in self.attachments if a.kind == "image" and a.path]

    def total_bytes(self) -> int:
        return len(self.render_payload().encode("utf-8", errors="replace")) + sum(
            a.byte_size for a in self.attachments if a.kind == "image"
        )

    def secret_warnings(self) -> list[str]:
        return find_secret_warnings(self.render_payload())

    def redact_secrets(self) -> int:
        total = 0
        self.prompt, count = redact_secrets(self.prompt)
        total += count
        for att in self.attachments:
            if att.content:
                att.content, count = redact_secrets(att.content)
                total += count
        return total


def find_secret_warnings(text: str) -> list[str]:
    """Return human-readable secret pattern labels detected in text."""
    hits: list[str] = []
    for label, pattern in SECRET_PATTERNS:
        if pattern.search(text):
            hits.append(label)
    return hits


def redact_secrets(text: str) -> tuple[str, int]:
    """Replace matched secret-like substrings with [REDACTED] and return hit count."""
    count = 0
    out = text
    for _label, pattern in SECRET_PATTERNS:
        out, n = pattern.subn("[REDACTED]", out)
        count += n
    return out, count


def load_theme_colors(path: Path | None = None) -> dict[str, str]:
    """Load Omarchy Frost palette colors from theme/colors.toml with safe defaults."""
    colors = dict(DEFAULT_COLORS)
    target = path or THEME_PATH
    try:
        if target.is_file() and not target.is_symlink():
            data = tomllib.loads(target.read_text(encoding="utf-8"))
            for key, value in data.items():
                if isinstance(value, str) and value.startswith("#"):
                    colors[key] = value
    except (OSError, tomllib.TOMLDecodeError):
        pass
    return colors


def run_tool(
    args: list[str],
    *,
    input_text: str | None = None,
    timeout: int = 30,
    check: bool = True,
) -> subprocess.CompletedProcess[str]:
    """Execute a local CLI tool with shell=False and explicit timeout."""
    result = subprocess.run(
        args,
        input=input_text,
        text=True,
        capture_output=True,
        timeout=timeout,
        shell=False,
    )
    if check and result.returncode != 0:
        detail = result.stderr.strip() or result.stdout.strip() or f"{args[0]} exited {result.returncode}"
        raise RuntimeError(detail)
    return result


def copy_to_clipboard(text: str) -> bool:
    """Copy text via wl-copy only when explicitly requested by the user."""
    binary = shutil.which("wl-copy")
    if not binary:
        return False
    run_tool([binary], input_text=text, timeout=10)
    return True


def read_clipboard() -> str:
    """Read clipboard text via wl-paste only when explicitly requested by the user."""
    binary = shutil.which("wl-paste")
    if not binary:
        raise RuntimeError("wl-paste is not installed.")
    return run_tool([binary, "--no-newline"], timeout=10).stdout


def format_review_report(bundle: ContextBundle, command: list[str]) -> str:
    """Render a plain-text review sheet showing every byte before sending."""
    payload = bundle.render_payload()
    warnings = bundle.secret_warnings()
    lines = [
        f"=== Review Before Sending ({bundle.feature}) ===",
        f"Command: {' '.join(command)}",
        f"Total payload: {len(payload.encode('utf-8'))} bytes text",
    ]
    if bundle.attachments:
        lines.append("Attachments:")
        for att in bundle.attachments:
            detail = att.path if att.kind == "image" else f"{att.byte_size} bytes"
            lines.append(f"  - [{att.kind}] {att.source} ({detail})")
    if warnings:
        lines.append("WARNING: Possible secret patterns detected: " + ", ".join(warnings))
        lines.append("Use --redact to mask matches before sending.")
    lines.extend(["--- Payload preview ---", payload.rstrip(), "--- End preview ---"])
    return "\n".join(lines)


def confirm_bundle_cli(
    bundle: ContextBundle,
    command: list[str],
    *,
    dry_run: bool = False,
    assume_yes: bool = False,
    redact: bool = False,
    allow_secrets: bool = False,
    input_fn=None,
    out=None,
) -> bool:
    """Enforce explicit user review in CLI mode. Returns True only when approved to send."""
    stream = out if out is not None else sys.stderr
    if redact:
        replaced = bundle.redact_secrets()
        if replaced:
            print(f"Redacted {replaced} secret-like match(es).", file=stream)
    print(format_review_report(bundle, command), file=stream)

    if dry_run:
        bundle.approved = False
        return False

    warnings = bundle.secret_warnings()
    if warnings and not allow_secrets:
        print(
            "Blocked: secret-like patterns detected. Re-run with --redact (recommended) or --allow-secrets after review.",
            file=stream,
        )
        bundle.approved = False
        return False

    if assume_yes:
        bundle.allow_secret_warnings = allow_secrets
        bundle.approved = True
        return True

    if input_fn is None and not sys.stdin.isatty():
        print(
            "Review required: refusing to send without interactive confirmation. "
            "Pass --dry-run to inspect or --yes after reviewing.",
            file=stream,
        )
        bundle.approved = False
        return False

    reader = input_fn or input
    try:
        answer = reader("Send this exact context to Hermes? [type 'send' to confirm]: ").strip().lower()
    except EOFError:
        answer = ""
    if answer in {"send", "yes", "y"}:
        bundle.allow_secret_warnings = allow_secrets
        bundle.approved = True
        return True
    print("Cancelled. Nothing was sent.", file=stream)
    bundle.approved = False
    return False
