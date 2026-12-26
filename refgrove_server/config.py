"""Settings from environment variables (prefix REFGROVE_). Generic defaults; personal values live only in server/.env."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path


def _on(name: str, default: str) -> bool:
    return os.environ.get(name, default).strip().lower() in ("1", "on", "true", "yes")


@dataclass
class Settings:
    data: Path = Path("/data")                      # SQLite, covers, thumbnails
    store_dir: Path = Path("/storage")              # the owner's folder: papers/ topics/ inbox/ trash/
    bind: str = "0.0.0.0"
    port: int = 8960
    registration: str = "closed"                    # closed | open
    session_days: int = 30
    ollama: str = "http://127.0.0.1:11434"
    model: str = "qwen2.5:7b"
    embed_model: str = "hf.co/mradermacher/specter3-base-GGUF:F16"
    grobid: str = "http://127.0.0.1:8070"
    online: bool = False                            # first-run default for online lookups; the owner's switch wins
    openalex_key: str | None = None
    contact: str | None = None
    tz: str = "UTC"                                 # what `today` means in lists, searches and `changes`
    notify_url: str = ""                            # alerts to Pingdesk; off unless both are set
    notify_key: str = ""
    ocr_lang: str = "eng"
    max_upload_mb: int = 200
    regroup_after_s: int = 45
    run_background: bool = True                     # workers, inbox watcher, regroup timer; tests turn this off
    inbox_stable_s: float = 3.0
    retry_s: float = 30.0

    @classmethod
    def from_env(cls) -> "Settings":
        e = os.environ.get
        return cls(
            data=Path(e("REFGROVE_DATA", "/data")),
            store_dir=Path(e("REFGROVE_STORE_DIR", "/storage")),
            bind=e("REFGROVE_BIND", "0.0.0.0"),
            port=int(e("REFGROVE_PORT", "8960")),
            registration=e("REFGROVE_REGISTRATION", "closed").strip().lower(),
            session_days=int(e("REFGROVE_SESSION_DAYS", "30")),
            ollama=e("REFGROVE_OLLAMA", "http://127.0.0.1:11434").rstrip("/"),
            model=e("REFGROVE_MODEL", "qwen2.5:7b"),
            embed_model=e("REFGROVE_EMBED_MODEL", "hf.co/mradermacher/specter3-base-GGUF:F16"),
            grobid=e("REFGROVE_GROBID", "http://127.0.0.1:8070").rstrip("/"),
            online=_on("REFGROVE_ONLINE", "off"),
            openalex_key=e("REFGROVE_OPENALEX_KEY") or None,
            contact=e("REFGROVE_CONTACT") or None,
            tz=e("REFGROVE_TZ", "UTC").strip() or "UTC",
            notify_url=e("NOTIFY_URL", "").strip(),
            notify_key=e("NOTIFY_KEY", "").strip(),
            ocr_lang=e("REFGROVE_LANG_OCR", "eng"),
            max_upload_mb=int(e("REFGROVE_MAX_UPLOAD_MB", "200")),
            regroup_after_s=int(e("REFGROVE_REGROUP_AFTER_S", "45")),
        )
