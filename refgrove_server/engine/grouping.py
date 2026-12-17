"""The clustering behind topics.group: balanced topics inside fields, which stay put when papers arrive.

Papers are compared after taking away what the whole library has in common (the mean vector): embeddings of papers from one
area are all alike, and without that step one topic swallows half of them. Ward's method cuts the library into topics of about
TOPIC_SIZE, then each paper moves to the topic it is closest to on average. A later run starts from the topics there are.
"""
from __future__ import annotations

import numpy as np

TOPIC_SIZE = 10         # papers in a topic of a larger library
SPLIT_AT = 2.6          # a topic this many times that size is cut in two
LINK_PULL = 0.2         # how far a paper leans towards the papers it cites or is cited by
KEEP_SHARE = 0.85       # start from the old topics while they cover this share of the papers
STAY = 0.02             # a paper changes topic only for a clearly better one
FIELD_LIKE = 0.25       # topics at least this alike share a field (less in a small library); one like no other is a field of its own


def centred(v, ids, links):
    """Unit vectors without the library's common part, each leaning a little towards its citation neighbours."""
    v = np.asarray(v, dtype=np.float64)
    if len(v) < 4:
        return v
    c = _unit(v - v.mean(axis=0))
    pos = {i: k for k, i in enumerate(ids)}
    pull, count = np.zeros_like(c), np.zeros(len(c))
    for a, b in links or ():
        if a in pos and b in pos and a != b:
            i, j = pos[a], pos[b]
            pull[i] += c[j]
            pull[j] += c[i]
            count[[i, j]] += 1
    return _unit(c + LINK_PULL * pull / np.maximum(count, 1)[:, None])


def _unit(x):
    return x / np.maximum(np.linalg.norm(x, axis=1, keepdims=True), 1e-9)


def ward(c, k):
    from sklearn.cluster import AgglomerativeClustering
    n = len(c)
    k = max(1, min(k, n))
    if k == 1 or n < 2:
        return np.zeros(n, dtype=int)
    return AgglomerativeClustering(n_clusters=k, linkage="ward").fit_predict(c)


def refine(labels, s, min_size, passes=8):
    """Move each paper to the topic it is most similar to on average, until little changes."""
    labels, s = labels.copy(), s.copy()
    np.fill_diagonal(s, 0)
    rows = np.arange(len(labels))
    for _ in range(passes):
        h = np.eye(labels.max() + 1)[labels]
        mean = (s @ h) / np.maximum(h.sum(axis=0)[None] - h, 1)
        mean[:, h.sum(axis=0) == 0] = -9
        mean[rows, labels] += STAY
        new, moved = mean.argmax(axis=1), 0
        for i in np.where(new != labels)[0]:
            if np.sum(labels == labels[i]) > min_size:
                labels[i] = new[i]
                moved += 1
        if not moved:
            break
    return labels


def absorb_small(labels, s, min_size, keep_far=0.0):
    """Papers in groups smaller than min_size join the group they are most similar to on average."""
    labels = labels.copy()
    while True:
        sizes = np.bincount(labels)
        small = [c for c in range(len(sizes)) if 0 < sizes[c] < min_size]
        if not small or len([c for c in range(len(sizes)) if sizes[c] > 0]) <= 1:
            break
        c = min(small, key=lambda c: sizes[c])
        members = np.where(labels == c)[0]
        best, best_s = None, -9
        for o in range(len(sizes)):
            if o == c or sizes[o] == 0:
                continue
            m = s[np.ix_(members, np.where(labels == o)[0])].mean()
            if m > best_s:
                best, best_s = o, m
        if best_s < keep_far:
            break
        labels[members] = best
    _, labels = np.unique(labels, return_inverse=True)
    return labels


def two_levels(v, ids, links, min_size=3, previous=None):
    """(topic label per paper, {topic label: field label})."""
    n = len(ids)
    c = centred(v, ids, links)
    s = c @ c.T
    target = min(TOPIC_SIZE, 4 + n / 12)                    # smaller topics in a small library
    seed, old_field = _from_previous(ids, s, previous)
    if seed is None:
        topic = absorb_small(ward(c, max(1, int(round(n / target)))), s, min_size)
    else:
        topic = seed
    if topic.max() > 0:
        topic = refine(topic, s, min_size)
    before, old_field = _split_large(topic, c, SPLIT_AT * target, old_field)
    topic = absorb_small(before, s, min_size)
    k = topic.max() + 1
    sizes = np.bincount(topic)
    alike, enough = _alike(c, topic), FIELD_LIKE * min(1, n / 200)
    if old_field:
        field = {t: old_field.get(int(np.bincount(before[topic == t]).argmax())) for t in range(k)}
        for t in [t for t in range(k) if field[t] is None]:
            near = max((o for o in range(k) if field[o] is not None), key=lambda o: alike[t, o], default=None)
            new = max([f for f in field.values() if f is not None], default=-1) + 1
            field[t] = field[near] if near is not None and (alike[t, near] >= enough or sizes[t] < 5) else new
        return topic, {t: int(f) for t, f in field.items()}
    return topic, dict(enumerate(_fields(alike, sizes, n, enough)))


def _alike(c, topic):
    """How alike topics are. The library's strongest directions are damped, or two subjects that only share being unlike the rest look alike."""
    u, size, _ = np.linalg.svd(c, full_matrices=False)
    d = max(2, min(60, len(c) // 3, len(size)))
    w = _unit(u[:, :d] * size[:d] ** 0.7)
    centre = _unit(np.array([w[topic == t].mean(axis=0) for t in range(topic.max() + 1)]))
    return centre @ centre.T


def _fields(alike, sizes, n, enough):
    k = len(sizes)
    if k < 2:
        return [0] * k
    from sklearn.cluster import AgglomerativeClustering
    field = AgglomerativeClustering(n_clusters=None, distance_threshold=1 - enough, metric="precomputed", linkage="average").fit_predict(1 - alike)
    while True:                                             # a handful of papers isn't a field when there is one near enough
        papers = np.bincount(field, weights=sizes)
        small = [f for f in np.argsort(papers) if 0 < papers[f] < min(5, n / 10)]
        near = {f: max((o for o in np.unique(field) if o != f), key=lambda o: alike[np.ix_(field == f, field == o)].mean(), default=None) for f in small}
        small = [f for f in small if near[f] is not None and alike[np.ix_(field == f, field == near[f])].mean() > 0]
        if not small:
            return [int(f) for f in np.unique(field, return_inverse=True)[1]]
        field[field == small[0]] = near[small[0]]


def _from_previous(ids, s, previous):
    """Labels from the last run's topics, new papers in their nearest one; None when too little of the library had a topic."""
    topics = [t for t in (previous or {}).get("topics", []) if t["ids"]]
    of = {i: n for n, t in enumerate(topics) for i in t["ids"]}
    known = np.array([i in of for i in ids])
    if not topics or known.mean() < KEEP_SHARE:
        return None, {}
    labels = np.array([of.get(i, -1) for i in ids])
    have = sorted(set(labels[known].tolist()))
    for k in np.where(~known)[0]:
        labels[k] = max(have, key=lambda t: s[k][known & (labels == t)].mean())
    field_keys = {tk: n for n, f in enumerate(previous.get("fields", [])) for tk in f["topics"]}
    field = {new: field_keys.get(topics[t]["key"]) for new, t in enumerate(have)}
    return np.searchsorted(have, labels), field


def _split_large(topic, c, limit, field):
    topic, field = topic.copy(), dict(field)
    while True:
        sizes = np.bincount(topic)
        t = int(sizes.argmax())
        if sizes[t] <= max(limit, 8):
            return topic, field
        members = np.where(topic == t)[0]
        half = ward(_unit(c[members] - c[members].mean(axis=0)), 2)
        topic[members[half == (0 if (half == 0).sum() < (half == 1).sum() else 1)]] = len(sizes)
        field[len(sizes)] = field.get(t)


def finish(ids, topic_of, field_of_topic, previous=None, pinned=None):
    """Turn labels into keyed fields/topics, reusing previous keys where most papers stay, and honouring pinned papers."""
    groups = {}
    for i, t in zip(ids, topic_of):
        groups.setdefault(int(t), []).append(i)
    prev_topics = {t["key"]: set(t["ids"]) for t in (previous or {}).get("topics", [])}
    prev_field_of = {tk: f["key"] for f in (previous or {}).get("fields", []) for tk in f.get("topics", [])}
    used = set()
    counter = [_max_num(list(prev_topics) + list(prev_field_of.values()))]

    def fresh(prefix):
        counter[0] += 1
        return f"{prefix}{counter[0]}"

    topic_key = _match(groups, prev_topics, used)
    for t in groups:
        if t not in topic_key:
            topic_key[t] = fresh("t")
    assign = {i: topic_key[int(t)] for i, t in zip(ids, topic_of)}
    for i, key in (pinned or {}).items():
        if i in assign:
            assign[i] = key
    topics = {}
    for i, key in assign.items():
        topics.setdefault(key, []).append(i)
    # fields: labels -> keys by overlap with the previous fields' papers
    field_members = {}
    for t, f in field_of_topic.items():
        field_members.setdefault(f, []).extend(groups.get(t, []))
    prev_fields = {}
    for tk, fk in prev_field_of.items():
        prev_fields.setdefault(fk, set()).update(prev_topics.get(tk, ()))
    field_key = _match(field_members, prev_fields, set())
    for f in field_members:
        if f not in field_key:
            field_key[f] = fresh("f")
    topic_field = {}
    natural_field = {}
    for t, f in field_of_topic.items():
        natural_field[topic_key[t]] = field_key[f]
    for key, members in topics.items():
        if key in natural_field:
            topic_field[key] = natural_field[key]
        else:  # a pinned topic that no cluster produced: the field most of its papers would be in
            votes = [natural_field[topic_key[int(topic_of[ids.index(i)])]] for i in members]
            topic_field[key] = max(set(votes), key=votes.count)
    fields = {}
    for key in sorted(topics, key=lambda k: -len(topics[k])):
        fields.setdefault(topic_field[key], []).append(key)
    return {"fields": [{"key": f, "topics": ts} for f, ts in fields.items()],
            "topics": [{"key": k, "ids": sorted(m)} for k, m in topics.items()],
            "assign": assign}


def _match(new_groups, old_groups, used):
    """Greedy: the largest overlaps first; an old key is reused when more than half of either side is shared."""
    pairs = []
    for t, members in new_groups.items():
        ms = set(members)
        for key, old in old_groups.items():
            inter = len(ms & old)
            if inter and (inter > 0.5 * len(old) or inter > 0.5 * len(ms)):
                pairs.append((inter, t, key))
    out = {}
    for inter, t, key in sorted(pairs, key=lambda p: (-p[0], str(p[2]))):
        if t in out or key in used:
            continue
        out[t] = key
        used.add(key)
    return out


def _max_num(keys):
    nums = [int(k[1:]) for k in keys if isinstance(k, str) and k[1:].isdigit()]
    return max(nums, default=0)
