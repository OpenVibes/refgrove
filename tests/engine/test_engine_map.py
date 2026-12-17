import numpy as np

from refgrove_server.engine import layout, topics


def clusters(sizes, dim=24, spread=0.15, seed=3):
    rng = np.random.default_rng(seed)
    centres = rng.normal(size=(len(sizes), dim))
    v = np.vstack([c + spread * rng.normal(size=(n, dim)) for c, n in zip(centres, sizes)])
    labels = np.repeat(np.arange(len(sizes)), sizes)
    return (v / np.linalg.norm(v, axis=1, keepdims=True)).astype(np.float32), labels


def test_fit_is_deterministic_and_bounded():
    v, _ = clusters([15, 15, 10])
    a = layout.fit(v, None, list(range(40)))
    b = layout.fit(v, None, list(range(40)))
    assert a.shape == (40, 2) and np.array_equal(a, b) and np.abs(a).max() <= 1
    assert layout.fit(v, None, list(range(40)), dims=3).shape == (40, 3)


def test_fit_small_libraries():
    v, _ = clusters([3, 2])
    for n in (1, 2, 5):
        y = layout.fit(v[:n], None, list(range(n)))
        assert y.shape == (n, 2) and np.abs(y).max() <= 1 and np.isfinite(y).all()
    assert layout.fit(v[:0], None, []).shape == (0, 2)


def test_fit_keeps_old_places():
    v, _ = clusters([20, 20, 20], seed=5)
    ids = list(range(60))
    first = layout.fit(v[:50], None, ids[:50])
    prev = {i: tuple(first[i]) for i in range(50)}
    second = layout.fit(v, prev, ids)
    moved = np.linalg.norm(second[:50] - first, axis=1)
    assert np.median(moved) < 0.25


def test_place_neighbours_between_hull():
    v, _ = clusters([10, 10])
    y = layout.fit(v, None, list(range(20)))
    p = layout.place(v[0], v[1:], y[1:])
    assert p.shape == (2,) and np.min(np.linalg.norm(y[1:] - p, axis=1)) > 0
    nb = layout.neighbours(v, k=3)
    assert all(i < j for i, j, _ in nb) and len(nb) >= 20
    path = layout.between(0, 15, v, limit=4)
    assert path[0] == 0 and path[-1] == 15 and len(path) <= 6
    h = layout.hull(y[:10])
    assert len(h) >= 3 and all(len(pt) == 2 for pt in h)
    assert len(layout.hull(y[:1])) >= 3
    tight = [[0.5 + 0.02 * np.cos(a), 0.5 + 0.02 * np.sin(a)] for a in range(6)]
    assert len(layout.hull(tight + [[-0.9, -0.9]])) >= 3                           # a stray paper doesn't stretch the outline
    assert max(abs(x) for x, _ in [(q[0] - 0.5, 0) for q in layout.hull(tight + [[-0.9, -0.9]])]) < 0.2
    assert layout.hull([[-0.6, 0.1], [0.0, 0.5], [0.4, -0.3]]) == []               # three papers far apart aren't a group


def test_group_two_levels_and_stable_keys():
    v, labels = clusters([12, 12, 12, 12, 12], seed=8)
    ids = [100 + i for i in range(len(v))]
    g = topics.group(v, ids, links=[])
    assert set(g["assign"]) == set(ids)
    assert sorted(i for t in g["topics"] for i in t["ids"]) == ids
    assert {t for f in g["fields"] for t in f["topics"]} == {t["key"] for t in g["topics"]}
    assert max(len(t["ids"]) for t in g["topics"]) < len(ids) / 2
    again = topics.group(v[:-3], ids[:-3], links=[], previous=g)
    assert {t["key"] for t in again["topics"]} <= {t["key"] for t in g["topics"]}
    kept = sum(1 for i in ids[:-3] if again["assign"][i] == g["assign"][i])
    assert kept >= 0.9 * len(ids[:-3])
    pin_key = g["assign"][ids[0]]
    moved = topics.group(v, ids, links=[], pinned={ids[-1]: pin_key}, previous=g)
    assert moved["assign"][ids[-1]] == pin_key


def test_keywords_and_names():
    texts = ["moss light growth"] * 3 + ["fern shade soil"] * 3
    groups = {"t1": [0, 1, 2], "t2": [3, 4, 5]}
    kw = topics.keywords(groups, texts)
    assert "moss" in " ".join(kw["t1"]) and "fern" in " ".join(kw["t2"])
    info = {"t1": {"keywords": kw["t1"], "titles": ["Moss A"], "siblings": ["t2"]},
            "t2": {"keywords": kw["t2"], "titles": ["Fern B"], "siblings": ["t1"]}}
    names = topics.name(info)
    assert names["t1"]["name"] != names["t2"]["name"] and "Misc" not in names["t1"]["name"]
    asked = []

    def ask(prompt, schema):
        asked.append(prompt)
        return {"G1": {"name": "Moss growth", "about": "Moss and light."}, "G2": {"name": "Miscellaneous", "about": "x"}}

    named = topics.name(info, ask=ask)
    assert len(asked) == 1 and named["t1"]["name"] == "Moss growth"
    assert named["t2"]["name"] != "Miscellaneous"
