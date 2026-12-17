"""Embeddings through Ollama's /api/embed: one L2-normalised vector per paper, query or passage."""
from __future__ import annotations

import re

import numpy as np

DEFAULT_MODEL = "hf.co/mradermacher/specter3-base-GGUF:F16"
KEEP_ALIVE = "2m"
MAX_CHARS = 6000


class Embedder:
    def __init__(self, url, model=DEFAULT_MODEL, dim=None, batch=16, post=None, timeout=300):
        self.url = url.rstrip("/")
        self.model = model
        self.dim = dim
        self.batch = batch
        self.timeout = timeout
        self._post = post or self._http_post

    def _http_post(self, path, body):
        import httpx
        r = httpx.post(self.url + path, json=body, timeout=self.timeout)
        r.raise_for_status()
        return r.json()

    def _embed(self, texts) -> np.ndarray:
        out = []
        for i in range(0, len(texts), self.batch):
            chunk = [t[:MAX_CHARS] or " " for t in texts[i:i + self.batch]]
            data = self._post("/api/embed", {"model": self.model, "input": chunk, "keep_alive": KEEP_ALIVE, "truncate": True})
            out.extend(data["embeddings"])
        if not out:
            return np.zeros((0, self.dim or 0), dtype=np.float32)
        v = np.asarray(out, dtype=np.float32)
        if self.dim:
            v = v[:, : self.dim]
        return normalise(v)

    def papers(self, papers) -> np.ndarray:
        return self._embed([paper_text(p) for p in papers])

    def queries(self, texts, kind="paper") -> np.ndarray:
        task = ("Given a short description, find research papers about it" if kind == "paper"
                else "Given a question, find passages of research papers that answer it")
        return self._embed([f"Instruct: {task}\nQuery: {t}" for t in texts])

    def passages(self, texts) -> np.ndarray:
        return self._embed(list(texts))


def paper_text(p) -> str:
    title = (p.get("title") or "").strip()
    abstract = (p.get("abstract") or "").strip()
    if not abstract:
        abstract = " ".join(re.findall(r"\S+", p.get("text") or "")[:300])
    return f"Title: {title}\n\nAbstract: {abstract}" if abstract else f"Title: {title}"


def normalise(v: np.ndarray) -> np.ndarray:
    n = np.linalg.norm(v, axis=1, keepdims=True)
    n[n == 0] = 1
    return (v / n).astype(np.float32)


def calibrate(vectors) -> dict:
    """Cosine levels of this library: a typical pair (median of all pairs) and a close one (median best neighbour)."""
    v = np.asarray(vectors, dtype=np.float32)
    if len(v) < 3:
        return {"typical": 0.5, "close": 0.9}
    rng = np.random.default_rng(0)
    take = v if len(v) <= 1500 else v[rng.choice(len(v), 1500, replace=False)]
    sims = take @ take.T
    iu = np.triu_indices(len(take), 1)
    typical = float(np.median(sims[iu]))
    np.fill_diagonal(sims, -1)
    close = float(np.median(sims.max(axis=1)))
    return {"typical": typical, "close": max(close, typical + 1e-3)}


def score(cos, cal) -> float:
    """0.5 = a typical pair of this library, 1 = the same paper; piecewise linear and clipped to 0-1."""
    t = cal.get("typical", 0.5)
    if cos >= t:
        return float(min(1.0, 0.5 + 0.5 * (cos - t) / max(1e-6, 1 - t)))
    return float(max(0.0, 0.5 * (cos - (2 * t - 1)) / max(1e-6, 1 - t)))
