"""Opens PDFs in a process of their own. PDFium isn't thread-safe and a damaged file can crash it; here that costs one
paper a message instead of taking the server down.

    python -m refgrove_server.pdfjob read|cover|page <path> [page dpi|width]      (pickled result on stdout)
"""

from __future__ import annotations

import pickle
import subprocess
import sys
from typing import Any

TIMEOUT = 300


class PdfCrash(RuntimeError):
    pass


def run(what: str, path: str, *args: int, timeout: float = TIMEOUT) -> Any:
    cmd = [sys.executable, "-m", "refgrove_server.pdfjob", what, str(path), *map(str, args)]
    try:
        p = subprocess.run(cmd, capture_output=True, timeout=timeout)
    except subprocess.TimeoutExpired as e:
        raise PdfCrash("This PDF took too long to read.") from e
    if p.returncode != 0:
        raise PdfCrash("This PDF is damaged: the reader stopped on it.")
    return pickle.loads(p.stdout)               # our own process wrote it


def main() -> None:
    from .engine import pdf

    what, path, args = sys.argv[1], sys.argv[2], [int(a) for a in sys.argv[3:]]
    if what == "read":
        out: Any = pdf.read(path)
    elif what == "cover":
        out = pdf.cover(path, width=args[0])
    else:
        out = pdf.page_image(path, args[0], dpi=args[1])
    sys.stdout.buffer.write(pickle.dumps(out))


if __name__ == "__main__":
    main()
