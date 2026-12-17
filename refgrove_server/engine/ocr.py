"""OCR through the tesseract command line (optional: Refgrove works without it)."""
from __future__ import annotations

import io
import shutil
import subprocess

BINARY = "tesseract"


def ready() -> bool:
    return shutil.which(BINARY) is not None


def command(lang="eng") -> list[str]:
    # image on stdin, text on stdout; --psm 1 = automatic page segmentation with orientation detection
    return [BINARY, "stdin", "stdout", "-l", lang, "--psm", "1"]


def text(image, lang="eng", run=subprocess.run, timeout=120) -> str:
    """Text of one page image (PIL). Empty string when tesseract is missing or fails."""
    if run is subprocess.run and not ready():
        return ""
    buf = io.BytesIO()
    image.convert("L").save(buf, "PNG")
    try:
        done = run(command(lang), input=buf.getvalue(), capture_output=True, timeout=timeout)
    except (OSError, subprocess.SubprocessError):
        return ""
    if done.returncode != 0:
        return ""
    return done.stdout.decode("utf-8", "replace")
