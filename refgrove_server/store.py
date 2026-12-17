"""The owner's folder: papers/ (files named by title), topics/ (relative symlinks), inbox/ (watched), trash/.

Files are only ever moved inside this folder; nothing here is written outside it. File names come from titles and are
safe on ext4, APFS and Windows. A name that arrives from outside (an upload, an inbox file) is only ever shown, never
used as a path.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import threading
import time
import unicodedata
import uuid
from pathlib import Path
from typing import Any, Iterable

MAX_NAME_BYTES = 150
STEM_BYTES = MAX_NAME_BYTES - len(" (999).pdf")          # room for the extension and a collision suffix
FORBIDDEN = re.compile(r'[\x00-\x1f\x7f/\\:*?"<>|]')
RESERVED = re.compile(r"^(con|prn|aux|nul|com[0-9]|lpt[0-9])(\..*)?$", re.I)
TMP = ".refgrove-tmp"
PARTIAL = (".part", ".crdownload", ".tmp", ".download", ".partial", ".opdownload")
FILE_MODE, DIR_MODE = 0o644, 0o755


def clip(text: str, max_bytes: int) -> str:
    """Cut `text` to at most `max_bytes` of UTF-8 without splitting a character, preferring a word boundary."""
    raw = text.encode("utf-8")
    if len(raw) <= max_bytes:
        return text
    cut = raw[:max_bytes].decode("utf-8", "ignore")
    if " " in cut[-30:]:
        cut = cut[:cut.rstrip().rfind(" ")] or cut
    return cut.rstrip(" .-_,;:")


def safe_component(text: str, max_bytes: int = MAX_NAME_BYTES, fallback: str = "Untitled") -> str:
    """One path component that is safe everywhere: no separators or reserved characters, no leading or trailing
    dots/spaces, no Windows device names, at most `max_bytes` bytes."""
    s = unicodedata.normalize("NFC", text or "")
    s = FORBIDDEN.sub(" ", s)
    s = re.sub(r"\s+", " ", s).strip(" .")
    s = clip(s, max_bytes).strip(" .")
    if not s or set(s) <= {"_", "-", " "}:
        return fallback
    if RESERVED.match(s):
        s = "_" + s
    return s


def surname(name: str) -> str:
    name = (name or "").strip()
    if "," in name:
        return name.split(",")[0].strip()
    parts = name.split()
    return parts[-1] if parts else ""


def file_base(title: str, authors: list[dict[str, Any]] | None, year: int | None) -> str:
    """`Title (Zhang 2025)`, cut so that with the extension it stays inside MAX_NAME_BYTES."""
    first = surname(authors[0]["name"]) if authors else ""
    tail = " ".join(x for x in (safe_component(first, 40, "") if first else "", str(year) if year else "") if x)
    tail = f" ({tail})" if tail else ""
    room = STEM_BYTES - len(tail.encode("utf-8"))
    return safe_component(title, room) + tail


def sha256_file(path: Path, block: int = 1 << 20) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while chunk := f.read(block):
            h.update(chunk)
    return h.hexdigest()


class StoreError(Exception):
    pass


class Store:
    def __init__(self, root: Path | str):
        self.root = Path(root)
        self.lock = threading.RLock()

    # ------------------------------------------------------------------ layout

    def ensure(self) -> None:
        for d in ("papers", "topics", "inbox", "trash", TMP):
            p = self.root / d
            p.mkdir(parents=True, exist_ok=True)
            os.chmod(p, DIR_MODE)

    def abs(self, rel: str) -> Path:
        """The file for a relative path, which must lie inside papers/ or trash/ of this folder."""
        parts = Path(rel).parts
        if not parts or parts[0] not in ("papers", "trash") or ".." in parts or Path(rel).is_absolute():
            raise StoreError("That path is outside the paper folders.")
        p = self.root / rel
        if self.root.resolve() not in p.resolve().parents:
            raise StoreError("That path is outside the paper folders.")
        return p

    def exists(self, rel: str) -> bool:
        try:
            return self.abs(rel).is_file()
        except StoreError:
            return False

    def free_bytes(self) -> int:
        try:
            return shutil.disk_usage(self.root).free
        except OSError:
            return 0

    def tmp_file(self) -> Path:
        """A fresh, empty file in the temp folder (same filesystem as papers/, so moves are atomic)."""
        d = self.root / TMP
        d.mkdir(parents=True, exist_ok=True)
        p = d / f"{uuid.uuid4().hex}.part"
        fd = os.open(p, os.O_CREAT | os.O_EXCL | os.O_WRONLY, FILE_MODE)
        os.close(fd)
        return p

    def clean_tmp(self, older_than_s: float = 3600) -> None:
        d = self.root / TMP
        if not d.is_dir():
            return
        for p in d.iterdir():
            try:
                if p.is_file() and time.time() - p.stat().st_mtime > older_than_s:
                    p.unlink()
            except OSError:
                pass

    # ------------------------------------------------------------------ names

    def _taken(self, folder: Path) -> set[str]:
        try:
            return {unicodedata.normalize("NFC", n).casefold() for n in os.listdir(folder)}
        except FileNotFoundError:
            return set()

    def unique(self, folder: Path, base: str, ext: str = ".pdf", ignore: str | None = None) -> str:
        """`base.ext`, or `base (2).ext`… when the name is taken (case-insensitively, as on macOS and Windows)."""
        taken = self._taken(folder)
        if ignore:
            taken.discard(unicodedata.normalize("NFC", ignore).casefold())
        name, n = f"{base}{ext}", 1
        while unicodedata.normalize("NFC", name).casefold() in taken:
            n += 1
            name = f"{base} ({n}){ext}"
        return name

    # ------------------------------------------------------------------ moving files

    def _put(self, src: Path, folder: str, base: str) -> str:
        with self.lock:
            d = self.root / folder
            d.mkdir(parents=True, exist_ok=True)
            name = self.unique(d, base)
            os.replace(src, d / name)
            os.chmod(d / name, FILE_MODE)
            return f"{folder}/{name}"

    def take_in(self, src: Path, base: str) -> str:
        """Move a finished file (from the temp folder or the inbox) into papers/ under a safe name; the relative path."""
        return self._put(src, "papers", safe_component(base, STEM_BYTES))

    def rename(self, rel: str, base: str) -> str:
        """Give a file in papers/ a new name (no change when it already has it); the relative path."""
        with self.lock:
            src = self.abs(rel)
            d = src.parent
            want = safe_component(base, STEM_BYTES)
            if src.name == f"{want}.pdf" or re.fullmatch(re.escape(want) + r" \(\d+\)\.pdf", src.name):
                return rel
            name = self.unique(d, want, ignore=src.name)
            if name == src.name:
                return rel
            os.replace(src, d / name)
            return f"{Path(rel).parts[0]}/{name}"

    def to_trash(self, rel: str, tag: str) -> str:
        src = self.abs(rel)
        return self._put(src, "trash", safe_component(f"{tag} {src.stem}", STEM_BYTES))

    def from_trash(self, rel: str, base: str) -> str:
        return self._put(self.abs(rel), "papers", safe_component(base, STEM_BYTES))

    def purge(self, rel: str) -> None:
        try:
            self.abs(rel).unlink()
        except (FileNotFoundError, StoreError):
            pass

    def keep_duplicate(self, src: Path) -> None:
        """An inbox file that is already in the library: kept 30 days in trash/_duplicates, then swept."""
        with self.lock:
            d = self.root / "trash" / "_duplicates"
            d.mkdir(parents=True, exist_ok=True)
            os.replace(src, d / self.unique(d, safe_component(src.stem, STEM_BYTES)))

    def sweep_duplicates(self, days: float = 30) -> int:
        d = self.root / "trash" / "_duplicates"
        n = 0
        if d.is_dir():
            for p in d.iterdir():
                try:
                    if p.is_file() and time.time() - p.stat().st_mtime > days * 86400:
                        p.unlink()
                        n += 1
                except OSError:
                    pass
        return n

    # ------------------------------------------------------------------ topics/

    def rebuild_topics(self, tree: dict[str, dict[str, list[str]]]) -> None:
        """Rebuild topics/ as `Field/Topic/<file>` relative symlinks to ../../../papers/<file>. `tree` maps field name
        → topic name → paper file paths (relative to the folder). The new tree is built aside and swapped in."""
        with self.lock:
            tmp = self.root / TMP
            tmp.mkdir(parents=True, exist_ok=True)
            new = tmp / f"topics-{uuid.uuid4().hex[:8]}"
            new.mkdir()
            used_f: dict[str, str] = {}
            for fname, topics in tree.items():
                fdir = self._child(new, used_f, fname)
                used_t: dict[str, str] = {}
                for tname, rels in topics.items():
                    tdir = self._child(fdir, used_t, tname)
                    for rel in rels:
                        name = Path(rel).name
                        if (tdir / name).exists() or (tdir / name).is_symlink():
                            continue
                        os.symlink(f"../../../papers/{name}", tdir / name)
            old = self.root / "topics"
            gone = None
            if old.exists() or old.is_symlink():
                gone = tmp / f"topics-old-{uuid.uuid4().hex[:8]}"
                os.replace(old, gone)
            os.replace(new, old)
            os.chmod(old, DIR_MODE)
            if gone:
                self._drop_links(gone)

    def _child(self, parent: Path, used: dict[str, str], name: str) -> Path:
        base = safe_component(name, 80)
        key, n = base.casefold(), 1
        while key in used:
            n += 1
            key = f"{base} ({n})".casefold()
        used[key] = base
        p = parent / (base if n == 1 else f"{base} ({n})")
        p.mkdir()
        os.chmod(p, DIR_MODE)
        return p

    def _drop_links(self, folder: Path) -> None:
        """Remove an old topics tree: links and empty folders. Anything else in it is kept in trash/."""
        stray = False
        for dp, dirs, files in os.walk(folder, topdown=False):
            for f in files:
                p = Path(dp) / f
                if p.is_symlink():
                    p.unlink()
                else:
                    stray = True
            for d in dirs:
                p = Path(dp) / d
                if p.is_symlink():
                    p.unlink()
                else:
                    try:
                        p.rmdir()
                    except OSError:
                        stray = True
        if stray:
            os.replace(folder, self.root / "trash" / f"_topics-old-{int(time.time())}")
        else:
            folder.rmdir()

    # ------------------------------------------------------------------ inbox

    def origins(self) -> dict[str, Any]:
        try:
            data = json.loads((self.root / "inbox" / "origins.json").read_text(encoding="utf-8"))
            return data if isinstance(data, dict) else {}
        except (OSError, ValueError):
            return {}

    def drop_origin(self, key: str) -> None:
        with self.lock:
            data = self.origins()
            if data.pop(key, None) is None:
                return
            p = self.root / "inbox" / "origins.json"
            t = self.tmp_file()
            t.write_text(json.dumps(data, indent=1), encoding="utf-8")
            os.replace(t, p)
            os.chmod(p, FILE_MODE)


class InboxWatcher:
    """Polls inbox/ and reports a PDF once its size and time have not changed for `stable_s` seconds."""

    def __init__(self, store: Store, stable_s: float = 3.0):
        self.store, self.stable_s = store, stable_s
        self.seen: dict[str, tuple[int, int, float]] = {}

    def candidates(self) -> Iterable[Path]:
        base = self.store.root / "inbox"
        for dp, dirs, files in os.walk(base, followlinks=False):
            dirs[:] = [d for d in dirs if not d.startswith(".")]
            for f in files:
                if f.startswith((".", "~$")) or f.lower().endswith(PARTIAL) or not f.lower().endswith(".pdf"):
                    continue
                p = Path(dp) / f
                if not p.is_symlink() and p.is_file():
                    yield p

    def poll(self, now: float | None = None) -> list[Path]:
        now = time.time() if now is None else now
        ready, alive = [], set()
        for p in self.candidates():
            try:
                st = p.stat()
            except OSError:
                continue
            key = str(p)
            alive.add(key)
            sig = (st.st_size, st.st_mtime_ns)
            old = self.seen.get(key)
            if old is None or old[:2] != sig:
                self.seen[key] = (*sig, now)
            elif now - old[2] >= self.stable_s and st.st_size > 0:
                ready.append(p)
        for k in set(self.seen) - alive:
            del self.seen[k]
        return ready

    def forget(self, p: Path) -> None:
        self.seen.pop(str(p), None)

    def origin_key(self, p: Path) -> str:
        return p.relative_to(self.store.root / "inbox").as_posix()
