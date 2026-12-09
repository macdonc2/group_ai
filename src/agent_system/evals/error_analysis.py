"""Error analysis after the first read: grouping the notes into failure modes, then counting.

`trace_review` covers the first pass, where a person reads a trace and writes what felt wrong.
This module covers the two passes that follow:

* **Grouping** (axial coding). The notes are sorted into named failure modes, each with a
  one-line definition and a few reference examples. `cluster_notes` lays the notes out by the
  similarity of their wording, as a starting arrangement to correct by hand. Embeddings group
  notes that *read* alike; a failure mode groups traces that share a *cause and a fix*. The two
  overlap but are not the same thing, so a cluster is a suggestion and never a label.
* **Counting** (recoding). Every reviewed trace is marked yes or no for every mode, and
  `mode_table` turns the marks into how often each mode occurs.

No model reads a trace or names a failure mode here. The only model call in the feature is the
embedding of the reader's own notes, made by the API route, not by this module.
"""

from __future__ import annotations

import hashlib
from array import array
from collections import Counter
from collections.abc import Sequence
from typing import Any

MAX_DEFINITION_CHARS = 500
MAX_EXAMPLES = 5
MIN_NOTES_TO_CLUSTER = 4
MAX_CLUSTERS = 12
# Below this the groups overlap about as much as they separate; the screen says so.
WEAK_SILHOUETTE = 0.1


def note_hash(text: str) -> str:
    """Identifies a note's text, so an embedding is reused until the note is edited."""
    return hashlib.sha256(" ".join(text.split()).encode()).hexdigest()


def pack_vector(values: Sequence[float]) -> bytes:
    return array("f", values).tobytes()


def unpack_vector(blob: bytes) -> list[float]:
    out = array("f")
    out.frombytes(blob)
    return out.tolist()


def mode_table(reviews: Sequence[dict[str, Any]], definitions: dict[str, dict[str, Any]]) -> list[dict[str, Any]]:
    """Every failure mode with its definition, examples and how often it occurs.

    `reviews` are `{unit_id, passed, failure_modes, source}`; `definitions` maps a mode name to
    `{definition, examples}`. A mode appears if it is defined or if any review carries it.

    `share_of_reviewed` is the mode's count over every trace read, pass or fail: the rate to
    quote ("one conversation in eight"). `share_of_failed` is over failed traces only: where the
    failures concentrate. Both describe the traces this person chose to read. The marks follow
    the first thing that went wrong in each trace, so a mode that usually comes second is
    undercounted.
    """
    counts: Counter[str] = Counter()
    by_source: dict[str, Counter[str]] = {}
    for r in reviews:
        for mode in r.get("failure_modes") or []:
            counts[mode] += 1
            by_source.setdefault(mode, Counter())[r.get("source") or "?"] += 1
    reviewed = len(reviews)
    failed = sum(1 for r in reviews if r.get("passed") is False)
    known = {r["unit_id"] for r in reviews}
    rows = []
    for name in sorted(set(counts) | set(definitions), key=lambda m: (-counts[m], m)):
        d = definitions.get(name) or {}
        rows.append({
            "mode": name,
            "definition": d.get("definition") or "",
            # an example whose review was since removed is dropped from the answer, not from storage
            "examples": [e for e in d.get("examples") or [] if e in known],
            "defined": name in definitions,
            "count": counts[name],
            "share_of_reviewed": round(counts[name] / reviewed, 4) if reviewed else None,
            "share_of_failed": round(counts[name] / failed, 4) if failed else None,
            "sources": dict(by_source.get(name, {})),
        })
    return rows


def cluster_notes(vectors: Sequence[Sequence[float]], k: int | None = None, seed: int = 0) -> dict[str, Any]:
    """Group note embeddings and lay them out in two dimensions.

    Returns `{k, labels, xy, silhouette, weak, representatives}`: `labels[i]` is the cluster of
    note `i` (clusters numbered from the largest), `xy[i]` its position on the first two
    principal components scaled into [-1, 1], and `representatives[c]` the indices of the three
    notes nearest the centre of cluster `c`.

    With `k=None` the number of clusters is the one with the best mean silhouette. The result
    is the same for the same input: the starting centres come from a fixed seed.
    """
    import numpy as np

    x = np.asarray(vectors, dtype=np.float64)
    n = len(x)
    if n < MIN_NOTES_TO_CLUSTER:
        raise ValueError(f"need at least {MIN_NOTES_TO_CLUSTER} notes to group")
    norms = np.linalg.norm(x, axis=1, keepdims=True)
    x = x / np.where(norms == 0, 1.0, norms)  # unit length: distance then follows cosine similarity
    top = min(MAX_CLUSTERS, n - 1)
    if k is None:
        scored = [(_silhouette(x, labels), kk, labels)
                  for kk in range(2, top + 1)
                  for labels in [_kmeans(x, kk, seed)]]
        score, k, labels = max(scored, key=lambda s: (s[0], -s[1]))
    else:
        k = max(2, min(int(k), top))
        labels = _kmeans(x, k, seed)
        score = _silhouette(x, labels)

    # number the clusters from the largest, so cluster 0 is where most notes are
    order = [c for c, _ in Counter(labels.tolist()).most_common()]
    relabel = {old: new for new, old in enumerate(order)}
    labels = np.array([relabel[c] for c in labels.tolist()])

    representatives = []
    for c in range(len(order)):
        members = np.flatnonzero(labels == c)
        centre = x[members].mean(axis=0)
        nearest = members[np.argsort(((x[members] - centre) ** 2).sum(axis=1))[:3]]
        representatives.append(nearest.tolist())

    return {"k": len(order), "labels": labels.tolist(), "xy": _project(x), "silhouette": round(float(score), 3),
            "weak": bool(score < WEAK_SILHOUETTE), "representatives": representatives}


def _kmeans(x: Any, k: int, seed: int, restarts: int = 5, iterations: int = 50) -> Any:
    """Lloyd's algorithm with k-means++ starts; the best of a few restarts."""
    import numpy as np

    rng = np.random.default_rng(seed)
    best_labels, best_cost = None, float("inf")
    for _ in range(restarts):
        centres = [x[rng.integers(len(x))]]
        for _ in range(1, k):
            d2 = np.min([((x - c) ** 2).sum(axis=1) for c in centres], axis=0)
            total = d2.sum()
            centres.append(x[rng.choice(len(x), p=d2 / total) if total > 0 else rng.integers(len(x))])
        c = np.array(centres)
        labels = np.zeros(len(x), dtype=int)
        for step in range(iterations):
            d2 = ((x[:, None, :] - c[None, :, :]) ** 2).sum(axis=2)
            new = d2.argmin(axis=1)
            if step and (new == labels).all():
                break
            labels = new
            for j in range(k):
                members = x[labels == j]
                if len(members):
                    c[j] = members.mean(axis=0)
        cost = float(((x - c[labels]) ** 2).sum())
        if cost < best_cost:
            best_labels, best_cost = labels.copy(), cost
    return best_labels


def _silhouette(x: Any, labels: Any) -> float:
    """Mean silhouette: near 1 the groups are tight and apart, near 0 they overlap."""
    import numpy as np

    clusters = np.unique(labels)
    if len(clusters) < 2:
        return 0.0
    d = np.sqrt(np.maximum(((x[:, None, :] - x[None, :, :]) ** 2).sum(axis=2), 0.0))
    scores = np.zeros(len(x))
    for i in range(len(x)):
        own = labels == labels[i]
        if own.sum() < 2:
            continue  # a note alone in its cluster scores 0 by convention
        a = d[i, own].sum() / (own.sum() - 1)
        b = min(d[i, labels == c].mean() for c in clusters if c != labels[i])
        scores[i] = (b - a) / max(a, b) if max(a, b) > 0 else 0.0
    return float(scores.mean())


def _project(x: Any) -> list[list[float]]:
    """The first two principal components, scaled so the larger axis spans [-1, 1]."""
    import numpy as np

    centred = x - x.mean(axis=0)
    _, _, vt = np.linalg.svd(centred, full_matrices=False)
    xy = centred @ vt[:2].T
    if xy.shape[1] < 2:
        xy = np.hstack([xy, np.zeros((len(xy), 2 - xy.shape[1]))])
    scale = float(np.abs(xy).max()) or 1.0
    return [[round(float(a), 4), round(float(b), 4)] for a, b in xy / scale]
