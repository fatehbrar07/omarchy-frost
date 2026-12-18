"""Opt-in desktop tool wrappers for screen capture/OCR, voice recording/transcription, and wofi."""
from __future__ import annotations

from dataclasses import dataclass
import os
from pathlib import Path
import shutil
import tempfile

from assistant.core import run_tool


@dataclass
class ScreenCaptureResult:
    """Output of a single user-triggered screenshot and optional OCR pass."""

    image_path: str
    ocr_text: str = ""
    ocr_available: bool = False
    warning: str = ""


@dataclass
class VoiceDraftResult:
    """Output of a single user-triggered recording or audio transcription."""

    audio_path: str
    transcript: str
    transcribed_by: str = "manual"
    warning: str = ""


def _capture_dir() -> Path:
    base = Path(tempfile.gettempdir()) / "omarchy-frost-assistant"
    base.mkdir(parents=True, exist_ok=True, mode=0o700)
    return base


def _reserve_temp_file(prefix: str, suffix: str) -> Path:
    fd, raw_path = tempfile.mkstemp(prefix=prefix, suffix=suffix, dir=_capture_dir())
    os.close(fd)
    path = Path(raw_path)
    os.chmod(path, 0o600)
    return path


def capture_screen(
    *,
    region: bool = False,
    output_path: Path | None = None,
    run_ocr: bool = True,
) -> ScreenCaptureResult:
    """Capture a single screenshot via grim (+ optional slurp) and run local tesseract OCR."""
    grim = shutil.which("grim")
    if not grim:
        raise RuntimeError("grim is not installed.")
    target = Path(output_path) if output_path else _reserve_temp_file("screen-", ".png")
    target.parent.mkdir(parents=True, exist_ok=True)
    cmd = [grim]
    if region:
        slurp = shutil.which("slurp")
        if not slurp:
            raise RuntimeError("slurp is not installed (required for --region).")
        geom = run_tool([slurp], timeout=60).stdout.strip()
        if not geom:
            raise RuntimeError("Region selection cancelled.")
        cmd.extend(["-g", geom])
    cmd.append(str(target))
    run_tool(cmd, timeout=30)

    ocr_text = ""
    warning = ""
    tesseract = shutil.which("tesseract")
    if run_ocr and tesseract:
        res = run_tool([tesseract, str(target), "stdout"], timeout=30, check=False)
        if res.returncode == 0:
            ocr_text = res.stdout.strip()
        else:
            warning = f"OCR failed: {res.stderr.strip() or 'tesseract exited non-zero'}"
    elif run_ocr:
        warning = "tesseract not installed; image captured without OCR text."
    return ScreenCaptureResult(
        image_path=str(target),
        ocr_text=ocr_text,
        ocr_available=bool(tesseract),
        warning=warning,
    )


def ocr_image(image_path: Path) -> ScreenCaptureResult:
    """Run local tesseract OCR on an existing image file without capturing the screen."""
    path = Path(image_path).expanduser()
    if path.is_symlink() or not path.is_file():
        raise FileNotFoundError(f"Image file not found (or symlink refused): {image_path}")
    tesseract = shutil.which("tesseract")
    if not tesseract:
        return ScreenCaptureResult(
            image_path=str(path.resolve()),
            ocr_text="",
            ocr_available=False,
            warning="tesseract not installed; you can still attach the image for review.",
        )
    res = run_tool([tesseract, str(path.resolve()), "stdout"], timeout=30, check=False)
    if res.returncode != 0:
        return ScreenCaptureResult(
            image_path=str(path.resolve()),
            ocr_text="",
            ocr_available=True,
            warning=f"OCR failed: {res.stderr.strip() or 'tesseract exited non-zero'}",
        )
    return ScreenCaptureResult(
        image_path=str(path.resolve()),
        ocr_text=res.stdout.strip(),
        ocr_available=True,
    )


def record_audio_once(*, duration_sec: int = 8, output_path: Path | None = None) -> Path:
    """Record a single bounded audio clip on explicit user action (never continuous listening)."""
    seconds = max(1, min(int(duration_sec), 120))
    target = Path(output_path) if output_path else _reserve_temp_file("voice-", ".wav")
    target.parent.mkdir(parents=True, exist_ok=True)

    parecord = shutil.which("parecord")
    arecord = shutil.which("arecord")
    ffmpeg = shutil.which("ffmpeg")
    if parecord:
        cmd = [parecord, "--file-format=wav", "--rate=16000", "--channels=1", str(target)]
        # Stop cleanly after bounded seconds via timeout command if available, else ffmpeg.
        timeout_bin = shutil.which("timeout")
        if timeout_bin:
            res = run_tool([timeout_bin, "--signal=INT", str(seconds), *cmd], timeout=seconds + 10, check=False)
            if res.returncode not in {0, 124, 130}:
                raise RuntimeError(res.stderr.strip() or f"parecord exited {res.returncode}")
            return target
    if arecord:
        run_tool([arecord, "-d", str(seconds), "-f", "S16_LE", "-r", "16000", "-c", "1", str(target)], timeout=seconds + 10)
        return target
    if ffmpeg:
        run_tool([ffmpeg, "-y", "-f", "pulse", "-i", "default", "-t", str(seconds), str(target)], timeout=seconds + 15)
        return target
    raise RuntimeError("No audio recorder found (need parecord, arecord, or ffmpeg).")


def transcribe_audio_local(audio_path: Path) -> VoiceDraftResult:
    """Transcribe a local audio clip via local whisper CLI if installed (no cloud calls)."""
    path = Path(audio_path).expanduser()
    if path.is_symlink() or not path.is_file():
        raise FileNotFoundError(f"Audio file not found (or symlink refused): {audio_path}")
    whisper = shutil.which("whisper")
    if not whisper:
        return VoiceDraftResult(
            audio_path=str(path.resolve()),
            transcript="",
            transcribed_by="none",
            warning="Local whisper CLI not installed; paste or type your transcript to review before sending.",
        )
    out_dir = _capture_dir()
    run_tool(
        [whisper, str(path.resolve()), "--output_format", "txt", "--output_dir", str(out_dir)],
        timeout=180,
    )
    txt_file = out_dir / f"{path.stem}.txt"
    text = txt_file.read_text(encoding="utf-8", errors="replace").strip() if txt_file.is_file() else ""
    return VoiceDraftResult(
        audio_path=str(path.resolve()),
        transcript=text,
        transcribed_by="whisper",
    )


def prompt_with_wofi(prompt: str = "Frost Assistant") -> str | None:
    """Optional Omarchy/Wayland wofi single-line prompt picker (returns None on cancel)."""
    wofi = shutil.which("wofi")
    if not wofi:
        raise RuntimeError("wofi is not installed.")
    res = run_tool([wofi, "--dmenu", "--prompt", prompt, "--lines", "1"], input_text="", timeout=120, check=False)
    if res.returncode != 0:
        return None
    text = res.stdout.strip()
    return text or None
