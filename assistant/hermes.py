"""Real Hermes CLI integration (explicit opt-in only, no background polling)."""
from __future__ import annotations

from dataclasses import dataclass, field
import json
import os
from pathlib import Path
import shutil

from assistant.core import ContextBundle, ReviewRequiredError, redact_secrets, run_tool


@dataclass
class HermesResponse:
    """Result from a single reviewed Hermes CLI invocation."""

    ok: bool
    output: str
    command: list[str]
    error: str = ""


@dataclass
class AgentSnapshot:
    """Read-only point-in-time snapshot of local Hermes status, crons, and kanban."""

    available: bool
    hermes_path: str
    status_text: str = ""
    cron_text: str = ""
    kanban_text: str = ""
    warnings: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    source: str = "cli"


def find_hermes() -> str | None:
    """Locate the Hermes CLI binary without assuming a single hardcoded install path."""
    override = os.environ.get("OMARCHY_FROST_HERMES_BIN", "").strip()
    if override:
        return override if Path(override).is_file() or shutil.which(override) else None
    return shutil.which("hermes")


def build_chat_command(
    hermes_bin: str | None = None,
    *,
    model: str | None = None,
    safe_mode: bool = True,
    max_turns: int | None = None,
    image_paths: list[str] | None = None,
) -> list[str]:
    """Build a safe oneshot Hermes chat argv using stdin (--query-file -)."""
    exe = hermes_bin or find_hermes() or "hermes"
    cmd = [exe, "chat", "--query-file", "-", "--oneshot", "--quiet", "--format", "text"]
    if safe_mode:
        cmd.append("--safe-mode")
    if model:
        cmd.extend(["--model", model])
    if max_turns is not None and max_turns > 0:
        cmd.extend(["--max-turns", str(max_turns)])
    for image_path in image_paths or []:
        cmd.extend(["--image", image_path])
    return cmd


def send_reviewed(
    bundle: ContextBundle,
    *,
    model: str | None = None,
    safe_mode: bool = True,
    max_turns: int | None = None,
    timeout: int = 120,
    hermes_bin: str | None = None,
) -> HermesResponse:
    """Send an explicitly approved ContextBundle to Hermes via stdin."""
    if not bundle.approved:
        raise ReviewRequiredError("Context must be explicitly reviewed and approved before sending to Hermes.")
    warnings = bundle.secret_warnings()
    if warnings and not bundle.allow_secret_warnings:
        raise ReviewRequiredError(
            "Secret-like patterns detected (" + ", ".join(warnings) + "); redact or acknowledge before sending."
        )
    exe = hermes_bin or find_hermes()
    cmd = build_chat_command(
        exe or "hermes",
        model=model,
        safe_mode=safe_mode,
        max_turns=max_turns,
        image_paths=bundle.image_paths(),
    )
    if not exe:
        return HermesResponse(
            ok=False,
            output="",
            command=cmd,
            error="Hermes CLI was not found in PATH (set OMARCHY_FROST_HERMES_BIN to override).",
        )
    result = run_tool(cmd, input_text=bundle.render_payload(), timeout=timeout, check=False)
    if result.returncode != 0:
        err = result.stderr.strip() or result.stdout.strip() or f"hermes exited {result.returncode}"
        return HermesResponse(ok=False, output=result.stdout.strip(), command=cmd, error=err)
    return HermesResponse(ok=True, output=result.stdout.strip(), command=cmd)


def _sanitize_section(text: str) -> tuple[str, int]:
    cleaned, count = redact_secrets(text.strip())
    return cleaned, count


def load_snapshot_file(path: Path) -> AgentSnapshot:
    """Load an offline JSON snapshot for inspection or tests without calling Hermes."""
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError("Snapshot JSON must be an object.")
    status_text, c1 = _sanitize_section(str(data.get("status", "")))
    cron_text, c2 = _sanitize_section(str(data.get("cron", "")))
    kanban_text, c3 = _sanitize_section(str(data.get("kanban", "")))
    warnings = list(data.get("warnings", [])) if isinstance(data.get("warnings"), list) else []
    if c1 + c2 + c3:
        warnings.append(f"Redacted {c1 + c2 + c3} secret-like value(s) from snapshot output.")
    errors = list(data.get("errors", [])) if isinstance(data.get("errors"), list) else []
    return AgentSnapshot(
        available=bool(data.get("available", True)),
        hermes_path=str(data.get("hermes_path", str(path))),
        status_text=status_text,
        cron_text=cron_text,
        kanban_text=kanban_text,
        warnings=[str(w) for w in warnings],
        errors=[str(e) for e in errors],
        source=f"snapshot:{path}",
    )


def fetch_agents_snapshot(
    *,
    timeout: int = 15,
    hermes_bin: str | None = None,
    probe: bool = True,
) -> AgentSnapshot:
    """Collect a single read-only Hermes dashboard snapshot (no polling or auto-actions)."""
    exe = hermes_bin or find_hermes()
    if not probe:
        return AgentSnapshot(
            available=bool(exe),
            hermes_path=exe or "",
            status_text="Live probe skipped. Click Refresh or omit --no-probe to query local Hermes CLI.",
            source="none",
        )
    if not exe:
        return AgentSnapshot(
            available=False,
            hermes_path="",
            errors=["Hermes CLI was not found in PATH."],
            source="cli",
        )

    sections: dict[str, str] = {}
    errors: list[str] = []
    redacted_total = 0
    for key, subcmd in (
        ("status", [exe, "status"]),
        ("cron", [exe, "cron", "list"]),
        ("kanban", [exe, "kanban", "list"]),
    ):
        try:
            res = run_tool(subcmd, timeout=timeout, check=False)
            text = res.stdout if res.returncode == 0 else (res.stderr or res.stdout)
            cleaned, count = _sanitize_section(text)
            redacted_total += count
            sections[key] = cleaned
            if res.returncode != 0:
                errors.append(f"{' '.join(subcmd[1:])}: exited {res.returncode}")
        except (OSError, RuntimeError, TimeoutError) as exc:
            sections[key] = ""
            errors.append(f"{' '.join(subcmd[1:])}: {exc}")

    warnings = []
    if redacted_total:
        warnings.append(f"Redacted {redacted_total} secret-like value(s) from CLI output.")

    return AgentSnapshot(
        available=True,
        hermes_path=exe,
        status_text=sections.get("status", ""),
        cron_text=sections.get("cron", ""),
        kanban_text=sections.get("kanban", ""),
        warnings=warnings,
        errors=errors,
        source="cli",
    )


def format_snapshot_text(snapshot: AgentSnapshot) -> str:
    """Format an AgentSnapshot as readable plain text."""
    lines = [
        f"Hermes available: {'yes' if snapshot.available else 'no'}",
        f"Source: {snapshot.source}",
    ]
    if snapshot.hermes_path:
        lines.append(f"Path: {snapshot.hermes_path}")
    for w in snapshot.warnings:
        lines.append(f"Warning: {w}")
    for e in snapshot.errors:
        lines.append(f"Error: {e}")
    for title, body in (
        ("Status", snapshot.status_text),
        ("Cron Jobs", snapshot.cron_text),
        ("Kanban Tasks", snapshot.kanban_text),
    ):
        lines.append(f"\n== {title} ==")
        lines.append(body or "(empty)")
    return "\n".join(lines)
