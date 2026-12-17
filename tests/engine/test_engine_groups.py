"""Topics and fields: balanced, about one thing each, and still there when papers arrive."""
import numpy as np

from refgrove_server.engine import topics

SUBJECTS = 8


def library(per=14, seed=5, dim=96):
    """Made-up papers on SUBJECTS subjects that all share a strong common direction, as embeddings of one area do."""
    rng = np.random.default_rng(seed)
    common = rng.normal(size=dim) * 3
    centres = rng.normal(size=(SUBJECTS, dim)) * 0.9
    centres[1] = centres[0] + rng.normal(size=dim) * 0.35              # two close subjects: one field
    v, of = [], []
    for k in range(SUBJECTS):
        for _ in range(per):
            v.append(common + centres[k] + rng.normal(size=dim) * 0.45)
            of.append(k)
    order = rng.permutation(len(v))
    v = np.array(v)[order]
    return (v / np.linalg.norm(v, axis=1, keepdims=True)).astype(np.float32), np.array(of)[order]


def test_no_topic_swallows_the_library_and_each_is_about_one_subject():
    v, of = library()
    g = topics.group(v, list(range(len(v))))
    assert sum(len(t["ids"]) for t in g["topics"]) == len(v)
    assert max(len(t["ids"]) for t in g["topics"]) <= 28
    mixed = [t for t in g["topics"] if np.bincount(of[t["ids"]]).max() < 0.8 * len(t["ids"])]
    assert not mixed
    field_of = {tk: f["key"] for f in g["fields"] for tk in f["topics"]}
    home = {k: {field_of[g["assign"][i]] for i in np.where(of == k)[0]} for k in range(SUBJECTS)}
    assert home[0] & home[1]                                            # the two close subjects
    assert len({f for k in range(2, SUBJECTS) for f in home[k]}) >= 5   # the unrelated ones aren't thrown together


def test_topics_stay_when_papers_arrive():
    v, _ = library()
    first = topics.group(v[:104], list(range(104)))
    second = topics.group(v, list(range(len(v))), previous=first)
    moved = sum(first["assign"][i] != second["assign"][i] for i in range(104))
    assert moved <= 4
    old_field = {tk: f["key"] for f in first["fields"] for tk in f["topics"]}
    new_field = {tk: f["key"] for f in second["fields"] for tk in f["topics"]}
    assert all(new_field[t] == old_field[t] for t in new_field if t in old_field)


def test_a_new_subject_gets_its_own_field():
    v, of = library()
    old = [int(i) for i in np.where(of != 7)[0]]
    first = topics.group(v[old], old)
    second = topics.group(v, list(range(len(v))), previous={**first, "topics": first["topics"]})
    again = topics.group(v, list(range(len(v))), previous=second, fresh=True)
    field_of = {tk: f["key"] for f in again["fields"] for tk in f["topics"]}
    new = {field_of[again["assign"][int(i)]] for i in np.where(of == 7)[0]}
    rest = {field_of[again["assign"][i]] for i in old}
    assert new and not new & rest


def test_names_are_written_the_way_the_papers_write_them():
    titles = ["Federated Learning for IoT Networks", "PatchCore for Defect Detection"]
    texts = ["We study federated learning for IoT intrusion detection in networks, and defect detection with PatchCore."]

    def ask(prompt, schema):
        assert "We study federated" not in prompt                       # abstracts only show how words are written
        return {"G1": {"name": "FederatedIot Intrusion Detection", "about": "This group of papers focuses on learning across devices."},
                "G2": {"name": "patchcore-defect-detection", "about": "Cover glass defects found without labels."}}

    out = topics.name({"a": {"titles": titles, "texts": texts, "keywords": ["iot"], "siblings": ["b"]},
                       "b": {"titles": titles, "texts": texts, "keywords": ["defect"], "siblings": ["a"]}}, ask=ask)
    assert out["a"] == {"name": "Federated IoT intrusion detection", "about": "Learning across devices.", "by": "ai"}
    assert out["b"]["name"] == "PatchCore defect detection"
    assert out["b"]["about"] == "Cover glass defects found without labels."
