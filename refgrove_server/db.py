"""SQLite storage: one file in REFGROVE_DATA, WAL mode, a connection per thread, a schema version row with migrations.

Timestamps are REAL Unix seconds inside; the API shows ISO-8601 UTC. JSON columns hold lists and dicts.
"""

from __future__ import annotations

import json
import sqlite3
import threading
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Iterator

from .notify import init_outbox

SCHEMA_VERSION = 1

SCHEMA = """
CREATE TABLE IF NOT EXISTS schema_version(version INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS meta(key TEXT PRIMARY KEY, value TEXT);

CREATE TABLE IF NOT EXISTS users(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  email TEXT UNIQUE NOT NULL,
  name TEXT NOT NULL DEFAULT '',
  password TEXT,
  created_at REAL NOT NULL,
  last_seen_at REAL
);

CREATE TABLE IF NOT EXISTS tokens(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  kind TEXT NOT NULL,                             -- session | key
  name TEXT NOT NULL DEFAULT '',
  prefix TEXT NOT NULL,
  hash TEXT UNIQUE NOT NULL,
  scope TEXT NOT NULL DEFAULT 'full',             -- full | read | add
  created_at REAL NOT NULL, last_used_at REAL, expires_at REAL
);

CREATE TABLE IF NOT EXISTS fields(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  key TEXT UNIQUE NOT NULL,
  name TEXT NOT NULL, color TEXT NOT NULL,
  named_by TEXT NOT NULL DEFAULT 'words',         -- ai | words | you
  x REAL NOT NULL DEFAULT 0, y REAL NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS topics(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  field_id INTEGER NOT NULL REFERENCES fields(id),
  key TEXT UNIQUE NOT NULL,
  name TEXT NOT NULL,
  color TEXT,                                     -- your colour; null = the field's
  about TEXT,
  keywords TEXT NOT NULL DEFAULT '[]',
  named_by TEXT NOT NULL DEFAULT 'words',
  locked INTEGER NOT NULL DEFAULT 0,
  x REAL NOT NULL DEFAULT 0, y REAL NOT NULL DEFAULT 0,
  hull TEXT NOT NULL DEFAULT '[]'
);

CREATE TABLE IF NOT EXISTS papers(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  title TEXT NOT NULL DEFAULT '',
  title_source TEXT NOT NULL DEFAULT 'filename',
  title_confidence REAL NOT NULL DEFAULT 0,
  needs_check INTEGER NOT NULL DEFAULT 0,
  title_options TEXT NOT NULL DEFAULT '[]',
  authors TEXT NOT NULL DEFAULT '[]',
  year INTEGER, venue TEXT,
  kind TEXT NOT NULL DEFAULT 'other',
  doi TEXT, arxiv_id TEXT,
  published TEXT NOT NULL DEFAULT 'unknown',
  published_version TEXT,
  links TEXT NOT NULL DEFAULT '[]',
  abstract TEXT, tldr TEXT,
  keywords TEXT NOT NULL DEFAULT '[]',
  language TEXT,
  pages INTEGER NOT NULL DEFAULT 0,
  words INTEGER NOT NULL DEFAULT 0,
  starred INTEGER NOT NULL DEFAULT 0,
  status TEXT NOT NULL DEFAULT 'none',
  tags TEXT NOT NULL DEFAULT '[]',
  note TEXT NOT NULL DEFAULT '',
  mine INTEGER NOT NULL DEFAULT 0,
  references_n INTEGER NOT NULL DEFAULT 0,
  world_citations INTEGER,
  x REAL, y REAL, x3 REAL, y3 REAL, z3 REAL,
  field_id INTEGER REFERENCES fields(id) ON DELETE SET NULL,
  topic_id INTEGER REFERENCES topics(id) ON DELETE SET NULL,
  pinned INTEGER NOT NULL DEFAULT 0,              -- moved to its topic by hand
  summary TEXT, summary_model TEXT, summary_key TEXT,
  sections TEXT NOT NULL DEFAULT '[]',
  header TEXT,                                    -- what GROBID read (without references)
  edited TEXT NOT NULL DEFAULT '[]',              -- fields you set: never overwritten by a stage
  stage TEXT NOT NULL DEFAULT 'queued',
  stage_at REAL NOT NULL,
  problem TEXT,
  embed_key TEXT, lookup_key TEXT,
  added_at REAL NOT NULL, added_by TEXT NOT NULL DEFAULT '', updated_at REAL NOT NULL,
  deleted_at REAL,
  merged_into INTEGER REFERENCES papers(id) ON DELETE SET NULL
);
CREATE INDEX IF NOT EXISTS papers_live ON papers(deleted_at, merged_into);
CREATE INDEX IF NOT EXISTS papers_doi ON papers(doi);
CREATE INDEX IF NOT EXISTS papers_arxiv ON papers(arxiv_id);
CREATE INDEX IF NOT EXISTS papers_topic ON papers(topic_id);

CREATE TABLE IF NOT EXISTS files(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  paper_id INTEGER NOT NULL REFERENCES papers(id) ON DELETE CASCADE,
  sha TEXT UNIQUE NOT NULL,
  name TEXT NOT NULL,                             -- the name it came with, for display
  path TEXT NOT NULL,                             -- relative to the store folder, e.g. papers/Title (Zhang 2025).pdf
  bytes INTEGER NOT NULL DEFAULT 0,
  pages INTEGER NOT NULL DEFAULT 0,
  main INTEGER NOT NULL DEFAULT 0,
  found TEXT NOT NULL DEFAULT '[]',
  meta TEXT NOT NULL DEFAULT '{}',
  read_at REAL,
  added_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS files_paper ON files(paper_id);

CREATE TABLE IF NOT EXISTS pagetext(
  file_id INTEGER NOT NULL REFERENCES files(id) ON DELETE CASCADE,
  page INTEGER NOT NULL, text TEXT NOT NULL,
  PRIMARY KEY(file_id, page)
);

CREATE TABLE IF NOT EXISTS passages(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  file_id INTEGER NOT NULL REFERENCES files(id) ON DELETE CASCADE,
  page INTEGER NOT NULL, text TEXT NOT NULL,
  vec BLOB, model TEXT
);
CREATE INDEX IF NOT EXISTS passages_file ON passages(file_id);

CREATE TABLE IF NOT EXISTS vec(
  paper_id INTEGER PRIMARY KEY REFERENCES papers(id) ON DELETE CASCADE,
  model TEXT NOT NULL, dim INTEGER NOT NULL, blob BLOB NOT NULL
);

CREATE TABLE IF NOT EXISTS refs(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  paper_id INTEGER NOT NULL REFERENCES papers(id) ON DELETE CASCADE,
  n INTEGER NOT NULL, raw TEXT NOT NULL DEFAULT '',
  title TEXT, authors TEXT NOT NULL DEFAULT '[]', year INTEGER, venue TEXT,
  doi TEXT, arxiv TEXT, pages_cited TEXT NOT NULL DEFAULT '[]',
  matched_id INTEGER REFERENCES papers(id) ON DELETE SET NULL,
  matched_by TEXT,
  UNIQUE(paper_id, n)
);
CREATE INDEX IF NOT EXISTS refs_matched ON refs(matched_id);

CREATE TABLE IF NOT EXISTS dismissed(key TEXT PRIMARY KEY, at REAL NOT NULL);

CREATE TABLE IF NOT EXISTS removed(sha TEXT PRIMARY KEY, at REAL NOT NULL);   -- files deleted for good: the gatherer and inbox don't bring them back

CREATE TABLE IF NOT EXISTS sources(               -- what the open catalogues know about a cited work, under each of its names
  key TEXT PRIMARY KEY,                           -- doi:… | arxiv:… | t:…
  record TEXT,                                    -- JSON, or null: asked, nothing found
  main INTEGER NOT NULL DEFAULT 1,                -- one row per work counts
  at REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS apart(                 -- you said these two are different works: never joined again
  a INTEGER NOT NULL REFERENCES papers(id) ON DELETE CASCADE,
  b INTEGER NOT NULL REFERENCES papers(id) ON DELETE CASCADE,
  PRIMARY KEY(a, b)
);

CREATE TABLE IF NOT EXISTS jobs(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  paper_id INTEGER REFERENCES papers(id) ON DELETE CASCADE,
  stage TEXT NOT NULL,
  state TEXT NOT NULL DEFAULT 'waiting',          -- waiting | running | done | failed | skipped
  note TEXT,
  name TEXT NOT NULL DEFAULT '',
  not_before REAL NOT NULL DEFAULT 0,
  attempts INTEGER NOT NULL DEFAULT 0,
  force INTEGER NOT NULL DEFAULT 0,               -- run even when the inputs look unchanged
  created_at REAL NOT NULL, at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS jobs_state ON jobs(state, stage);
CREATE INDEX IF NOT EXISTS jobs_paper ON jobs(paper_id, stage);

CREATE TABLE IF NOT EXISTS activity(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  at REAL NOT NULL, who TEXT NOT NULL, via TEXT NOT NULL,
  action TEXT NOT NULL, label TEXT NOT NULL DEFAULT '',
  paper_id INTEGER, topic_id INTEGER, detail TEXT NOT NULL DEFAULT '{}',
  undo TEXT, undone_at REAL
);
CREATE INDEX IF NOT EXISTS activity_paper ON activity(paper_id, id);

CREATE VIEW IF NOT EXISTS links_v AS      -- paper A cites paper B, both live and not merged away
  SELECT DISTINCT r.paper_id AS src, COALESCE(m.merged_into, m.id) AS dst
  FROM refs r
  JOIN papers s ON s.id=r.paper_id AND s.deleted_at IS NULL AND s.merged_into IS NULL
  JOIN papers m ON m.id=r.matched_id
  JOIN papers d ON d.id=COALESCE(m.merged_into, m.id) AND d.deleted_at IS NULL AND d.merged_into IS NULL
  WHERE COALESCE(m.merged_into, m.id) != r.paper_id;

CREATE VIRTUAL TABLE IF NOT EXISTS paper_fts USING fts5(title, authors, abstract, note, extra, pid UNINDEXED,
  tokenize='unicode61 remove_diacritics 2');
CREATE VIRTUAL TABLE IF NOT EXISTS page_fts USING fts5(text, file_id UNINDEXED, page UNINDEXED,
  tokenize='unicode61 remove_diacritics 2');
"""

# Columns that came after 0.1.0: (table, column, type). They may be null, so an older version can still open the file.
ADDED = [("topics", "created_at", "REAL"), ("topics", "updated_at", "REAL"),
         ("fields", "created_at", "REAL"), ("fields", "updated_at", "REAL"),
         ("activity", "actor_type", "TEXT"), ("activity", "title", "TEXT"),
         ("activity", "quiet", "INTEGER")]          # 1: only `changes` shows the line, GET /activity stays as it was
# What the log knows about the topics from before they had times.
TOPIC_TIMES = """UPDATE topics SET
  created_at=(SELECT MIN(at) FROM activity WHERE topic_id=topics.id AND action='topic.create'),
  updated_at=(SELECT MAX(at) FROM activity WHERE topic_id=topics.id)"""

# version -> statements that bring a database at that version one step up
MIGRATIONS: dict[int, list[str]] = {}


class RefError(Exception):
    status = 400

    def __init__(self, detail: str, code: str | None = None, **extra: Any):
        super().__init__(detail)
        self.detail, self.code, self.extra = detail, code, extra

    def body(self) -> dict[str, Any]:
        out: dict[str, Any] = {"detail": self.detail}
        if self.code:
            out["code"] = self.code
        out.update(self.extra)
        return out


class Invalid(RefError):
    status = 422


class Unauthorized(RefError):
    status = 401


class Forbidden(RefError):
    status = 403


class NotFound(RefError):
    status = 404


class Conflict(RefError):
    status = 409


class TooLarge(RefError):
    status = 413


class TooMany(RefError):
    status = 429


class Unavailable(RefError):
    """A needed model or service is off."""
    status = 503

    def __init__(self, detail: str, code: str = "engine_off", **extra: Any):
        super().__init__(detail, code, **extra)


@dataclass(frozen=True)
class Actor:
    """Who made a change: a person's or key's name and how (web, app, api, mcp, gather, inbox)."""

    who: str
    via: str
    kind: str | None = None                         # me (signed in) | agent (an API key) | app (Refgrove itself)


SYSTEM = Actor("Refgrove", "web", "app")


def iso(ts: float | None) -> str | None:
    if ts is None:
        return None
    return datetime.fromtimestamp(ts, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def jload(v: Any, default: Any = None) -> Any:
    if v is None or v == "":
        return default
    try:
        return json.loads(v)
    except (TypeError, ValueError):
        return default


def jdump(v: Any) -> str:
    return json.dumps(v, ensure_ascii=False, separators=(",", ":"))


class DB:
    def __init__(self, path: Path | str):
        self.path = str(path)
        self._local = threading.local()
        c = sqlite3.connect(self.path, timeout=30)
        c.execute("PRAGMA journal_mode=WAL")
        c.executescript(SCHEMA)
        init_outbox(c)
        c.execute("BEGIN IMMEDIATE")
        row = c.execute("SELECT version FROM schema_version").fetchone()
        if row is None:
            c.execute("INSERT INTO schema_version(version) VALUES(?)", (SCHEMA_VERSION,))
        else:
            v = row[0]
            while v < SCHEMA_VERSION:
                for sql in MIGRATIONS[v]:
                    c.execute(sql)
                v += 1
            c.execute("UPDATE schema_version SET version=?", (v,))
        for table, column, kind in ADDED:
            if column not in {r[1] for r in c.execute(f"PRAGMA table_info({table})")}:
                c.execute(f"ALTER TABLE {table} ADD COLUMN {column} {kind}")
                if (table, column) == ("topics", "updated_at"):
                    c.execute(TOPIC_TIMES)
        c.commit()
        c.close()

    def conn(self) -> sqlite3.Connection:
        c = getattr(self._local, "c", None)
        if c is None:
            c = sqlite3.connect(self.path, timeout=30, isolation_level=None, check_same_thread=False)
            c.row_factory = sqlite3.Row
            c.execute("PRAGMA foreign_keys=ON")
            c.execute("PRAGMA synchronous=NORMAL")
            c.execute("PRAGMA busy_timeout=30000")
            self._local.c, self._local.after = c, []
        return c

    def after(self, fn: Callable[[], Any]) -> None:
        """Run `fn` once the open transaction is saved (never, if it fails); at once when there is none."""
        if self.conn().in_transaction:
            self._local.after.append(fn)
        else:
            fn()

    def close(self) -> None:
        """Fold the write-ahead log into the file and close this thread's connection."""
        self.conn().execute("PRAGMA wal_checkpoint(TRUNCATE)")
        self.conn().close()
        self._local.c = None

    def q(self, sql: str, args: tuple | list | dict = ()) -> list[dict[str, Any]]:
        return [dict(r) for r in self.conn().execute(sql, args).fetchall()]

    def one(self, sql: str, args: tuple | list | dict = ()) -> dict[str, Any] | None:
        r = self.conn().execute(sql, args).fetchone()
        return dict(r) if r else None

    def val(self, sql: str, args: tuple | list | dict = (), default: Any = None) -> Any:
        r = self.conn().execute(sql, args).fetchone()
        return r[0] if r and r[0] is not None else default

    def col(self, sql: str, args: tuple | list | dict = ()) -> list[Any]:
        return [r[0] for r in self.conn().execute(sql, args).fetchall()]

    def x(self, sql: str, args: tuple | list | dict = ()) -> sqlite3.Cursor:
        return self.conn().execute(sql, args)

    @contextmanager
    def tx(self) -> Iterator[sqlite3.Connection]:
        c = self.conn()
        if c.in_transaction:
            yield c
            return
        c.execute("BEGIN IMMEDIATE")
        try:
            yield c
            c.execute("COMMIT")
        except BaseException:
            self._local.after = []
            c.execute("ROLLBACK")
            raise
        done, self._local.after = self._local.after, []
        for fn in done:
            fn()

    def meta(self, key: str, default: Any = None) -> Any:
        return jload(self.val("SELECT value FROM meta WHERE key=?", (key,)), default)

    def set_meta(self, key: str, value: Any) -> None:
        self.x("INSERT INTO meta(key,value) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
               (key, jdump(value)))

    def bump(self, key: str) -> int:
        """Add one to a counter in meta and return it."""
        with self.tx():
            n = int(self.meta(key, 0) or 0) + 1
            self.set_meta(key, n)
        return n


def marks(n: int) -> str:
    """`?,?,?` for an IN clause of n values (at least one, so `IN ()` never happens)."""
    return ",".join("?" * max(1, n))
