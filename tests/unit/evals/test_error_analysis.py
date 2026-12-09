"""Grouping notes and counting failure modes: plain functions, no database and no model."""

import pytest

from agent_system.evals.error_analysis import (
    MIN_NOTES_TO_CLUSTER,
    cluster_notes,
    mode_table,
    note_hash,
    pack_vector,
    unpack_vector,
)


def _blobs() -> list[list[float]]:
    """Three well-separated groups of sizes 5, 3 and 2 in eight dimensions."""
    centres = {0: (5, 0), 1: (3, 3), 2: (2, 6)}
    points = []
    for size, axis in centres.values():
        for i in range(size):
            v = [0.0] * 8
            v[axis] = 1.0
            v[axis + 1] = 0.02 * (i + 1)   # a little spread inside the group
            points.append(v)
    return points


def test_well_separated_notes_fall_into_their_groups_largest_first():
    out = cluster_notes(_blobs())
    assert out["k"] == 3
    assert out["labels"] == [0] * 5 + [1] * 3 + [2] * 2      # numbered from the largest
    assert out["silhouette"] > 0.8
    assert out["weak"] is False
    assert all(-1 <= x <= 1 and -1 <= y <= 1 for x, y in out["xy"])
    assert [set(r) <= set(range(a, b)) for r, (a, b) in zip(out["representatives"], [(0, 5), (5, 8), (8, 10)], strict=True)] == [True] * 3


def test_the_same_notes_group_the_same_way_every_time():
    assert cluster_notes(_blobs()) == cluster_notes(_blobs())


def test_a_requested_number_of_groups_is_honoured_and_bounded():
    assert cluster_notes(_blobs(), k=2)["k"] == 2
    assert cluster_notes(_blobs(), k=50)["k"] <= 9            # never more groups than notes allow


def test_notes_with_no_structure_are_reported_as_weak_groups():
    # ten points evenly round a circle: any split is arbitrary
    import math
    ring = [[math.cos(2 * math.pi * i / 10), math.sin(2 * math.pi * i / 10)] for i in range(10)]
    out = cluster_notes(ring, k=3)
    assert out["silhouette"] < 0.5


def test_too_few_notes_is_an_error_not_a_guess():
    with pytest.raises(ValueError, match="at least"):
        cluster_notes([[1.0, 0.0]] * (MIN_NOTES_TO_CLUSTER - 1))


def test_a_vector_survives_storage_and_a_note_hash_ignores_spacing():
    assert unpack_vector(pack_vector([0.5, -1.25, 3.0])) == [0.5, -1.25, 3.0]
    assert note_hash("dropped  the pet filter\n") == note_hash("dropped the pet filter")
    assert note_hash("dropped the pet filter") != note_hash("dropped the budget cap")


def test_mode_table_counts_over_everything_read_and_over_failures():
    reviews = [
        {"unit_id": "a", "passed": False, "failure_modes": ["missing constraint"], "source": "chat"},
        {"unit_id": "b", "passed": False, "failure_modes": ["missing constraint", "wrong tone"], "source": "journal"},
        {"unit_id": "c", "passed": True, "failure_modes": [], "source": "chat"},
        {"unit_id": "d", "passed": True, "failure_modes": [], "source": "chat"},
    ]
    defs = {"missing constraint": {"definition": "left out something the person asked for", "examples": ["a", "gone"]},
            "never used": {"definition": "defined, not yet seen", "examples": []}}
    rows = {r["mode"]: r for r in mode_table(reviews, defs)}
    assert list(rows) == ["missing constraint", "wrong tone", "never used"]      # most frequent first
    top = rows["missing constraint"]
    assert (top["count"], top["share_of_reviewed"], top["share_of_failed"]) == (2, 0.5, 1.0)
    assert top["sources"] == {"chat": 1, "journal": 1}
    assert top["examples"] == ["a"]                       # an example whose review is gone is not shown
    assert rows["wrong tone"]["defined"] is False
    assert rows["wrong tone"]["definition"] == ""
    assert rows["never used"]["count"] == 0
    assert rows["never used"]["defined"] is True


def test_mode_table_with_nothing_reviewed_has_no_rates():
    assert mode_table([], {"x": {"definition": "", "examples": []}})[0]["share_of_reviewed"] is None
