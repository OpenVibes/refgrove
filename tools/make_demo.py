#!/usr/bin/env python
"""Rebuilds refgrove_server/demo_data/vectors.npz from library.json: the SPECTER3 vectors and the map positions.

    .venv-demo/bin/python tools/make_demo.py [--plot map.png] [--check]

Vectors come from Ollama (`/api/embed`, "Title: …\\n\\nAbstract: …" per paper). Positions are UMAP (cosine, 15 neighbours,
spread 3, minimum distance 1.5, fixed seed) scaled into [-1, 1]. Needs umap-learn; --plot needs matplotlib. Run it again after any
change to a title or abstract in library.json, because the demo's cache key includes the vectors file.
"""
from __future__ import annotations

import argparse
import json
import sys
import urllib.request
from pathlib import Path

import warnings

import numpy as np

warnings.filterwarnings("ignore")

DATA = Path(__file__).resolve().parent.parent / "refgrove_server" / "demo_data"
MODEL = "hf.co/mradermacher/specter3-base-GGUF:F16"
OLLAMA = "http://127.0.0.1:11434"
SEED, NEIGHBOURS, SPREAD, MIN_DIST = 7, 15, 3.0, 1.5   # min_dist is relative to spread: with 0.25 the 150 dots set in tight knots


def embed(texts: list[str]) -> np.ndarray:
    out = []
    for i in range(0, len(texts), 16):
        req = urllib.request.Request(f"{OLLAMA}/api/embed", json.dumps({"model": MODEL, "input": texts[i:i + 16]}).encode(),
                                     {"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=600) as r:
            out += json.load(r)["embeddings"]
    m = np.array(out, dtype=np.float32)
    return m / np.linalg.norm(m, axis=1, keepdims=True)


def layout(vectors: np.ndarray, dims: int) -> np.ndarray:
    import umap

    xy = umap.UMAP(n_components=dims, n_neighbors=NEIGHBOURS, min_dist=MIN_DIST, spread=SPREAD, metric="cosine", random_state=SEED).fit_transform(vectors)
    xy = xy - (xy.max(axis=0) + xy.min(axis=0)) / 2
    return (xy / np.abs(xy).max()).astype(np.float32)


def report(papers: list[dict], vectors: np.ndarray, xy: np.ndarray) -> None:
    """How well the map separates fields: the share of each paper's 6 nearest dots (on the map) that share its field and topic."""
    d = np.linalg.norm(xy[:, None] - xy[None], axis=2)
    np.fill_diagonal(d, 9)
    near = np.argsort(d, axis=1)[:, :6]
    field = np.array([p["field"] for p in papers])
    topic = np.array([p["topic"] for p in papers])
    print(f"nearest 6 on the map: same field {np.mean(field[near] == field[:, None]):.2f}, same topic {np.mean(topic[near] == topic[:, None]):.2f}")
    for f in dict.fromkeys(field):
        k = field == f
        print(f"  {f:34s} centre ({xy[k, 0].mean():+.2f}, {xy[k, 1].mean():+.2f}) spread {xy[k].std(axis=0).mean():.2f} "
              f"same-field neighbours {np.mean(field[near[k]] == f):.2f}")
    odd = [(np.mean(field[near[i]] == field[i]), papers[i]["id"]) for i in range(len(papers))]
    print("loneliest:", ", ".join(f"{i} ({s:.2f})" for s, i in sorted(odd)[:8]))


def plot(papers: list[dict], xy: np.ndarray, path: str) -> None:
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    colours = "#FF9DB0 #7FC8F8 #F2C14E #8FD694 #C9A6FF #FF9F6B #5FD6C4 #E6E08A".split()
    fields = list(dict.fromkeys(p["field"] for p in papers))
    fig, ax = plt.subplots(figsize=(11, 8), facecolor="#0D110E")
    ax.set_facecolor("#0D110E")
    for k, f in enumerate(fields):
        idx = [i for i, p in enumerate(papers) if p["field"] == f]
        ax.scatter(xy[idx, 0], xy[idx, 1], s=[26 + 6 * len(papers[i]["references"]) / 3 for i in idx], c=colours[k % 8], label=f, alpha=0.9, linewidths=0)
    for i, p in enumerate(papers):
        if p.get("mine"):
            ax.scatter(xy[i, 0], xy[i, 1], s=90, facecolors="none", edgecolors="#EEF1EA", linewidths=1)
    ax.set_xlim(-1.05, 1.05)
    ax.set_ylim(-1.05, 1.05)
    ax.set_aspect("equal")
    ax.legend(loc="lower center", ncol=4, fontsize=8, facecolor="#141A16", labelcolor="#EEF1EA", framealpha=0.9, bbox_to_anchor=(0.5, -0.12))
    ax.tick_params(colors="#93A096")
    fig.savefig(path, dpi=110, bbox_inches="tight", facecolor="#0D110E")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--plot", metavar="PNG", help="also draw the map, coloured by field")
    ap.add_argument("--reuse", action="store_true", help="keep the vectors already in vectors.npz and only redo the map")
    ap.add_argument("--dry", action="store_true", help="print the report but do not write vectors.npz")
    a = ap.parse_args()
    lib = json.loads((DATA / "library.json").read_text())
    papers = lib["papers"]
    ids = [p["id"] for p in papers]
    if a.reuse:
        z = np.load(DATA / "vectors.npz", allow_pickle=False)
        if [str(i) for i in z["ids"]] != ids:
            sys.exit("vectors.npz does not match library.json; run without --reuse")
        vectors = z["vectors"].astype(np.float32)
    else:
        vectors = embed([f"Title: {p['title']}\n\nAbstract: {p['abstract']}" for p in papers])
    vectors = vectors.astype(np.float16).astype(np.float32)   # what the demo will load
    xy, xyz = layout(vectors, 2), layout(vectors, 3)
    report(papers, vectors, xy)
    if a.plot:
        plot(papers, xy, a.plot)
    if not a.dry:
        np.savez_compressed(DATA / "vectors.npz", ids=np.array(ids), vectors=vectors.astype(np.float16), map2=xy, map3=xyz, model=np.array(MODEL))
        print(f"wrote {DATA / 'vectors.npz'}: {len(ids)} papers")
    return 0


if __name__ == "__main__":
    sys.exit(main())
