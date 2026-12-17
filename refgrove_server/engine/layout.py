"""The map: 2D/3D coordinates from the vectors that stay put between regroups."""
from __future__ import annotations

import warnings

import numpy as np
from scipy.sparse import csr_matrix
from scipy.sparse.csgraph import dijkstra
from scipy.spatial import ConvexHull, QhullError, cKDTree

SPAN = 0.95  # points fill [-SPAN, SPAN]; the rest of [-1, 1] is margin
KEEP = 0.3   # how far a regroup pulls old dots back towards their last place when only a few papers are new


def params(n: int) -> dict:
    """UMAP settings that scale with the library size."""
    return {"n_neighbors": int(np.clip(round(2 * np.sqrt(n)), 5, 30)), "min_dist": 0.1, "spread": 1.0,
            "n_epochs": 500 if n < 2000 else 300}


def fit(vectors, previous=None, ids=None, dims=2, seed=7) -> np.ndarray:
    """Coordinates in [-1, 1]^dims. With `previous` ({id: (x, y[, z])}), starts from the old places and is rotated onto them."""
    v = np.asarray(vectors, dtype=np.float32)
    n = len(v)
    ids = list(ids) if ids is not None else list(range(n))
    if n == 0:
        return np.zeros((0, dims), dtype=np.float32)
    if n == 1:
        return np.zeros((1, dims), dtype=np.float32)
    prev = {i: np.asarray(p, dtype=np.float64)[:dims] for i, p in (previous or {}).items() if len(p) >= dims}
    if n < 8:
        y = _small(v, dims)
    else:
        init = _init(v, ids, prev, dims)
        y = _umap(v, dims, seed, init)
    old = [k for k, i in enumerate(ids) if i in prev]
    if len(old) >= max(3, dims + 1):
        target = np.array([prev[ids[k]] for k in old])
        y = _procrustes(y, old, target)
        if n >= 8 and n - len(old) <= 0.05 * n:
            y[old] = (1 - KEEP) * y[old] + KEEP * target
    else:
        y = _scale(y)
    y = spread_out(y, min_gap(n, dims))
    if np.abs(y).max() > 1:
        y = y / np.abs(y).max()
    return y.astype(np.float32)


def _umap(v, dims, seed, init):
    import umap
    p = params(len(v))
    if init is not None:  # settle from the old map instead of redrawing it: as good a map, and dots move far less
        p.update(n_epochs=100, learning_rate=0.1)
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        reducer = umap.UMAP(n_components=dims, metric="cosine", random_state=seed, init=init if init is not None else "spectral",
                            n_jobs=1, **p)
        return np.asarray(reducer.fit_transform(v), dtype=np.float64)


def _init(v, ids, prev, dims):
    """Old papers start at their old place, new ones between their neighbours; None when there's nothing to start from."""
    known = [k for k, i in enumerate(ids) if i in prev]
    if len(known) < max(8, len(ids) // 3):
        return None
    y = np.zeros((len(ids), dims))
    kv = v[known]
    kc = np.array([prev[ids[k]] for k in known])
    for k, i in enumerate(ids):
        y[k] = prev[i] if i in prev else _between(v[k], kv, kc, 6)
    # UMAP wants an init with some spread and no duplicates
    y += np.random.default_rng(0).normal(0, 1e-3, y.shape)
    return (y - y.mean(0)) / (y.std(0).max() + 1e-9) * 10


def _small(v, dims):
    """Fewer than 8 papers: classical MDS on cosine distance."""
    d = np.clip(1 - v @ v.T, 0, 2)
    n = len(v)
    j = np.eye(n) - 1.0 / n
    b = -0.5 * j @ (d ** 2) @ j
    w, u = np.linalg.eigh(b)
    order = np.argsort(w)[::-1][:dims]
    y = u[:, order] * np.sqrt(np.clip(w[order], 1e-9, None))
    y = y * np.sign(y[np.argmax(np.abs(y), axis=0), range(y.shape[1])] + 1e-12)  # deterministic signs
    return y


def _scale(y):
    y = y - (y.max(0) + y.min(0)) / 2
    m = np.abs(y).max()
    return y / m * SPAN if m > 0 else y


def _procrustes(y, old, target):
    """Rotate/reflect, scale and shift y so its old points land as close as possible to `target`."""
    a = y[old]
    ma, mt = a.mean(0), target.mean(0)
    a0, t0 = a - ma, target - mt
    u, s, vt = np.linalg.svd(a0.T @ t0)
    r = u @ vt
    scale = s.sum() / max((a0 ** 2).sum(), 1e-12)
    out = (y - ma) @ r * scale + mt
    m = np.abs(out).max()
    return out / m * SPAN if m > 1 else out


def min_gap(n, dims=2) -> float:
    """Smallest distance kept between two dots: about a dot's radius at the size the apps draw a library of n."""
    return float(np.clip(0.9 / np.sqrt(max(n, 1)) ** (2 / dims) * (0.35 if dims == 2 else 0.5), 0.004, 0.06))


def spread_out(y, gap, rounds=30):
    """Push apart dots closer than `gap`, moving each as little as possible."""
    y = y.copy()
    for _ in range(rounds):
        pairs = cKDTree(y).query_pairs(gap, output_type="ndarray")
        if len(pairs) == 0:
            break
        d = y[pairs[:, 1]] - y[pairs[:, 0]]
        dist = np.linalg.norm(d, axis=1)
        same = dist < 1e-9
        d[same] = _fixed_dirs(pairs[same], y.shape[1])
        dist[same] = 1e-9
        push = ((gap - dist) / 2 + 1e-6)[:, None] * d / np.maximum(dist, 1e-9)[:, None]
        if same.any():
            push[same] = (gap / 2) * d[same] / np.linalg.norm(d[same], axis=1, keepdims=True)
        move = np.zeros_like(y)
        np.add.at(move, pairs[:, 0], -push)
        np.add.at(move, pairs[:, 1], push)
        y += move * 0.5
    return y


def _fixed_dirs(pairs, dims):
    ang = (pairs[:, 0] * 2.399963 + pairs[:, 1]) % (2 * np.pi)
    out = np.zeros((len(pairs), dims))
    out[:, 0], out[:, 1] = np.cos(ang), np.sin(ang)
    return out


def _between(vec, vectors, coords, k):
    sims = vectors @ vec
    top = np.argsort(-sims)[:k]
    w = np.clip(sims[top], 1e-3, None) ** 4
    return (coords[top] * w[:, None]).sum(0) / w.sum()


def place(vector, vectors, coords, k=6) -> np.ndarray:
    """Where a new paper goes before the next regroup: among its neighbours, nudged off existing dots."""
    coords = np.asarray(coords, dtype=np.float64)
    vectors = np.asarray(vectors, dtype=np.float32)
    if len(coords) == 0:
        return np.zeros(coords.shape[1] if coords.ndim == 2 else 2, dtype=np.float32)
    p = _between(np.asarray(vector, dtype=np.float32), vectors, coords, min(k, len(coords)))
    gap = min_gap(len(coords) + 1, coords.shape[1])
    for step in range(40):
        d = np.linalg.norm(coords - p, axis=1)
        j = int(np.argmin(d))
        if d[j] >= gap:
            break
        away = p - coords[j] if d[j] > 1e-9 else _fixed_dirs(np.array([[step, j]]), coords.shape[1])[0]
        p = coords[j] + away / np.linalg.norm(away) * gap * 1.05
    return np.clip(p, -1, 1).astype(np.float32)


def neighbours(vectors, k=8) -> list:
    """Each paper's k nearest by cosine, as (i, j, cos) with i < j, without repeats."""
    v = np.asarray(vectors, dtype=np.float32)
    n = len(v)
    if n < 2:
        return []
    k = min(k, n - 1)
    out = {}
    for s in range(0, n, 1024):
        sims = v[s:s + 1024] @ v.T
        for r in range(len(sims)):
            sims[r, s + r] = -2
        top = np.argpartition(-sims, k - 1, axis=1)[:, :k]
        for r, row in enumerate(top):
            i = s + r
            for j in row:
                a, b = (i, int(j)) if i < j else (int(j), i)
                out[(a, b)] = float(sims[r, j])
    return sorted(((a, b, c) for (a, b), c in out.items()), key=lambda t: (t[0], -t[2]))


def between(a, b, vectors, limit=6) -> list:
    """Papers leading from a to b: shortest path over the neighbour graph (cost = cosine distance); a and b included."""
    v = np.asarray(vectors, dtype=np.float32)
    n = len(v)
    if a == b:
        return [a]
    edges = neighbours(v, k=min(10, n - 1))
    rows = [i for i, j, c in edges] + [j for i, j, c in edges]
    cols = [j for i, j, c in edges] + [i for i, j, c in edges]
    cost = [max(1e-6, 1 - c) ** 2 for i, j, c in edges] * 2  # squared: many small steps beat one long jump
    g = csr_matrix((cost, (rows, cols)), shape=(n, n))
    _, pred = dijkstra(g, indices=a, return_predecessors=True)
    if pred[b] < 0:
        return [a, b]
    path = [b]
    while path[-1] != a:
        path.append(int(pred[path[-1]]))
    path = path[::-1]
    if len(path) > limit + 2:
        keep = np.linspace(0, len(path) - 1, limit + 2).round().astype(int)
        path = [path[i] for i in keep]
    return path


LOOSE_RADIUS = 0.25      # a topic's core wider than this (the map is 2 wide) is a scatter, not a group: no outline
LOOSE_GAP = 0.2          # nor when its papers are typically this far from their nearest neighbour


def core(points):
    """The topic without its strays: papers more than about twice the typical distance from its middle are left out."""
    p = np.asarray(points, dtype=np.float64)[:, :2]
    if len(p) < 4:
        return p
    d = np.linalg.norm(p - np.median(p, axis=0), axis=1)
    return p[d <= max(2.2 * float(np.median(d)), 0.06)]


def hull(points, pad=0.03) -> list:
    """A smooth, slightly padded outline around a topic's core; none when the topic is scattered over the map."""
    p = core(points)
    if len(p) == 0:
        return []
    if len(p) >= 2:
        gaps = [np.sort(np.linalg.norm(p - x, axis=1))[1] for x in p]
        if float(np.linalg.norm(p - p.mean(0), axis=1).max()) > LOOSE_RADIUS or float(np.median(gaps)) > LOOSE_GAP:
            return []
    c = p.mean(0)
    try:
        ring = p[ConvexHull(p).vertices] if len(p) >= 3 else None
    except QhullError:
        ring = None
    if ring is None:
        r = max(pad, float(np.linalg.norm(p - c, axis=1).max()) + pad)
        ang = np.linspace(0, 2 * np.pi, 16, endpoint=False)
        return np.round(np.c_[c[0] + r * np.cos(ang), c[1] + r * np.sin(ang)], 4).tolist()
    d = ring - c
    norm = np.linalg.norm(d, axis=1, keepdims=True)
    ring = ring + d / np.maximum(norm, 1e-9) * pad
    for _ in range(2):  # Chaikin corner cutting
        nxt = np.roll(ring, -1, axis=0)
        ring = np.stack([0.75 * ring + 0.25 * nxt, 0.25 * ring + 0.75 * nxt], axis=1).reshape(-1, 2)
    return np.round(np.clip(ring, -1, 1), 4).tolist()
