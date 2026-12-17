"""Embeddings in memory: one float32 matrix per kind (papers, passages), loaded lazily, searched by brute force.

Rows are L2-normalised, so a dot product is the cosine. Vectors live in SQLite as float32 blobs next to the name of the
model that made them; only rows of the current model are loaded (a model change re-embeds the library).
"""

from __future__ import annotations

import threading
from typing import Callable

import numpy as np

from .db import DB


def pack(v: np.ndarray) -> bytes:
    return np.asarray(v, dtype=np.float32).tobytes()


def unpack(b: bytes) -> np.ndarray:
    return np.frombuffer(b, dtype=np.float32)


def unit(v: np.ndarray) -> np.ndarray:
    v = np.asarray(v, dtype=np.float32)
    n = float(np.linalg.norm(v))
    return v / n if n else v


class Index:
    """Row ids, an optional owner per row (a passage's paper), and the matrix. `load()` returns (ids, owners, matrix)."""

    def __init__(self, load: Callable[[], tuple[list[int], list[int], np.ndarray]]):
        self._load = load
        self._lock = threading.RLock()
        self.ids: list[int] = []
        self.owner = np.zeros(0, dtype=np.int64)
        self.M = np.zeros((0, 0), dtype=np.float32)
        self.n = 0
        self.pos: dict[int, int] = {}
        self.ready = False

    def _ensure(self) -> None:
        if self.ready:
            return
        ids, owners, M = self._load()
        self._set(ids, owners, M)
        self.ready = True

    def _set(self, ids: list[int], owners: list[int], M: np.ndarray) -> None:
        self.ids = list(ids)
        self.n = len(ids)
        self.M = np.array(M, dtype=np.float32).reshape(self.n, -1) if self.n else np.zeros((0, 0), dtype=np.float32)
        self.owner = np.array(owners, dtype=np.int64)
        self.pos = {i: k for k, i in enumerate(self.ids)}

    def reset(self) -> None:
        with self._lock:
            self.ready = False

    def put(self, id: int, vec: np.ndarray, owner: int = 0) -> None:
        with self._lock:
            self._ensure()
            v = np.asarray(vec, dtype=np.float32)
            if self.n and v.shape[0] != self.M.shape[1]:        # another model's size: start over with this one
                self._set([], [], np.zeros((0, v.shape[0]), dtype=np.float32))
            k = self.pos.get(id)
            if k is not None:
                self.M[k] = v
                self.owner[k] = owner
                return
            if self.n == len(self.M):
                grow = max(64, self.n)
                dim = v.shape[0]
                self.M = np.vstack([self.M.reshape(self.n, -1) if self.n else np.zeros((0, dim), np.float32),
                                    np.zeros((grow, dim), np.float32)])
                self.owner = np.concatenate([self.owner, np.zeros(grow, np.int64)])
            self.M[self.n] = v
            self.owner[self.n] = owner
            self.ids.append(id)
            self.pos[id] = self.n
            self.n += 1

    def drop(self, ids: list[int]) -> None:
        with self._lock:
            self._ensure()
            gone = {self.pos[i] for i in ids if i in self.pos}
            if not gone:
                return
            keep = [k for k in range(self.n) if k not in gone]
            self._set([self.ids[k] for k in keep], self.owner[keep].tolist(), self.M[keep])

    def get(self, id: int) -> np.ndarray | None:
        with self._lock:
            self._ensure()
            k = self.pos.get(id)
            return None if k is None else self.M[k].copy()

    def snapshot(self) -> tuple[list[int], np.ndarray]:
        """Ids and a copy of the matrix, safe to use while others keep adding."""
        with self._lock:
            self._ensure()
            return list(self.ids), self.M[:self.n].copy()

    def search(self, q: np.ndarray, k: int = 10, owners: set[int] | None = None) -> list[tuple[int, float]]:
        with self._lock:
            self._ensure()
            qv = np.asarray(q, dtype=np.float32)
            if not self.n or self.M.shape[1] != qv.shape[0]:
                return []
            sims = self.M[:self.n] @ qv
            if owners is not None:
                sims = np.where(np.isin(self.owner[:self.n], list(owners)), sims, -2.0)
            k = min(k, self.n)
            top = np.argpartition(-sims, k - 1)[:k]
            top = top[np.argsort(-sims[top])]
            return [(self.ids[i], float(sims[i])) for i in top if sims[i] > -1.5]


def paper_index(db: DB, model: Callable[[], str]) -> Index:
    def load() -> tuple[list[int], list[int], np.ndarray]:
        rows = db.q("SELECT v.paper_id, v.blob FROM vec v JOIN papers p ON p.id=v.paper_id "
                    "WHERE v.model=? AND p.deleted_at IS NULL AND p.merged_into IS NULL", (model(),))
        ids = [r["paper_id"] for r in rows]
        return ids, ids, (np.stack([unpack(r["blob"]) for r in rows]) if rows else np.zeros((0, 0), np.float32))
    return Index(load)


def passage_index(db: DB, model: Callable[[], str]) -> Index:
    def load() -> tuple[list[int], list[int], np.ndarray]:
        rows = db.q(
            "SELECT ps.id, f.paper_id, ps.vec FROM passages ps "
            "JOIN files f ON f.id=ps.file_id AND f.main=1 "
            "JOIN papers p ON p.id=f.paper_id AND p.deleted_at IS NULL AND p.merged_into IS NULL "
            "WHERE ps.vec IS NOT NULL AND ps.model=?",
            (model(),),
        )
        return ([r["id"] for r in rows], [r["paper_id"] for r in rows],
                np.stack([unpack(r["vec"]) for r in rows]) if rows else np.zeros((0, 0), np.float32))
    return Index(load)
