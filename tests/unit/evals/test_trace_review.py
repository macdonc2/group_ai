"""Error analysis bookkeeping: failure-mode names, the fixed shuffle and the summary."""

from __future__ import annotations

from datetime import datetime, timedelta

from agent_system.evals.trace_review import (
    SETTLED_AFTER,
    Review,
    normalise_mode,
    normalise_modes,
    rename_mode,
    shuffled,
    summarise,
)

T0 = datetime(2026, 11, 1)


def review(n: int, passed: bool | None, *modes: str, source: str = "chat") -> Review:
    return Review(passed=passed, modes=tuple(modes), at=T0 + timedelta(minutes=n), source=source)


def test_a_failure_mode_has_one_spelling() -> None:
    assert normalise_mode("  Made-up   Address. ") == "made-up address"
    assert normalise_modes(["Wrong tool", "wrong  tool", "", "  ", "ignored memory"]) == ["wrong tool", "ignored memory"]
    assert len(normalise_mode("x" * 200)) == 60


def test_renaming_onto_an_existing_name_merges() -> None:
    assert rename_mode(["wrong tool", "slow"], "Wrong Tool", "bad tool choice") == ["bad tool choice", "slow"]
    assert rename_mode(["wrong tool", "bad tool choice"], "wrong tool", "bad tool choice") == ["bad tool choice"]
    assert rename_mode(["slow"], "wrong tool", "x") == ["slow"]


def test_the_shuffle_is_fixed_and_not_the_input_order() -> None:
    ids = [f"trace-{i:03d}" for i in range(50)]
    first = shuffled(ids)
    assert first == shuffled(reversed(ids))
    assert sorted(first) == ids
    assert first != ids


def test_summary_counts_verdicts_and_ranks_modes() -> None:
    out = summarise([
        review(1, True),
        review(2, False, "wrong tool", "made-up address"),
        review(3, False, "wrong tool", source="journal"),
        review(4, False),                # failed, not yet named
        review(5, None),                 # a note only
    ], {"chat": 40, "journal": 10, "recipes": 3})
    assert (out["reviewed"], out["passed"], out["failed"], out["undecided"]) == (5, 1, 3, 1)
    assert out["failed_without_mode"] == 1
    assert [(m["mode"], m["count"]) for m in out["modes"]] == [("wrong tool", 2), ("made-up address", 1)]
    assert out["modes"][0]["share_of_failed"] == 0.667
    assert out["modes"][0]["sources"] == {"chat": 1, "journal": 1}
    assert {"source": "recipes", "traces": 3, "reviewed": 0} in out["sources"]
    assert {"source": "chat", "traces": 40, "reviewed": 4} in out["sources"]


def test_settled_only_after_a_run_of_reviews_with_nothing_new() -> None:
    start = [review(0, False, "wrong tool")]
    quiet = [review(i + 1, i % 2 == 0, *(["wrong tool"] if i % 3 == 0 else [])) for i in range(SETTLED_AFTER)]
    assert summarise(start + quiet[:-1])["settled"] is False
    settled = summarise(start + quiet)
    assert settled["settled"] is True
    assert settled["reviews_since_new_mode"] == SETTLED_AFTER
    # A new name resets the count, whatever order the rows arrive in.
    again = summarise([review(999, False, "ignored memory")] + start + quiet)
    assert again["reviews_since_new_mode"] == 0
    assert again["settled"] is False


def test_nothing_named_is_never_settled() -> None:
    out = summarise([review(i, True) for i in range(SETTLED_AFTER * 2)])
    assert out["settled"] is False
    assert out["modes"] == []
    assert summarise([])["reviewed"] == 0


# -- units: a conversation is reviewed whole, a one-shot turn alone ----------------------


def test_chat_group_and_journal_turns_belong_to_their_conversation() -> None:
    from agent_system.evals.trace_review import parse_unit, unit_for

    chat = unit_for("chat", "abc", "t1")
    assert (chat.kind, chat.id) == ("conversation", "c:chat:abc")
    assert unit_for("chat", "abc", "t2").id == chat.id
    journal = unit_for("journal", "journal:2026-11-29", "t3")
    assert journal.id == "c:journal:journal:2026-11-29"
    assert parse_unit(journal.id) == journal                     # the id's own colons survive


def test_recipe_and_graph_turns_stand_alone() -> None:
    from agent_system.evals.trace_review import parse_unit, unit_for

    a, b = unit_for("recipes", "recipes", "t1"), unit_for("recipes", "recipes", "t2")
    assert (a.kind, a.id, b.id) == ("turn", "t:t1", "t:t2")
    assert parse_unit("t:t1").trace_id == "t1"
    assert unit_for("graph", "graph-explorer", "t9").kind == "turn"


def test_malformed_unit_ids_parse_to_none() -> None:
    from agent_system.evals.trace_review import parse_unit

    for bad in ("", "x", "t:", "c:", "c:chat", "c:chat:", "c::abc", "c:recipes:recipes", "q:chat:abc"):
        assert parse_unit(bad) is None, bad


def test_merging_turn_reviews_fails_on_any_failure_and_marks_the_first() -> None:
    from agent_system.evals.trace_review import merge_turn_reviews

    merged = merge_turn_reviews([
        {"trace_id": "t1", "passed": True, "note": "ok", "failure_modes": []},
        {"trace_id": "t2", "passed": False, "note": "wrong tool", "failure_modes": ["Wrong Tool"]},
        {"trace_id": "t3", "passed": False, "note": "", "failure_modes": ["wrong tool", "slow"]},
    ])
    assert merged == {"passed": False, "note": "ok\n\nwrong tool", "failure_modes": ["wrong tool", "slow"],
                      "first_bad_trace_id": "t2"}


def test_merging_without_a_failure_passes_or_stays_undecided() -> None:
    from agent_system.evals.trace_review import merge_turn_reviews

    passed = merge_turn_reviews([{"trace_id": "t1", "passed": None, "note": "hm", "failure_modes": ["odd"]},
                                 {"trace_id": "t2", "passed": True, "note": "", "failure_modes": []}])
    assert (passed["passed"], passed["failure_modes"], passed["first_bad_trace_id"]) == (True, [], None)
    noted = merge_turn_reviews([{"trace_id": "t1", "passed": None, "note": "hm", "failure_modes": ["odd"]}])
    assert (noted["passed"], noted["failure_modes"]) == (None, ["odd"])


def test_a_conversation_read_in_part_carries_over_without_a_verdict() -> None:
    from agent_system.evals.trace_review import merge_turn_reviews

    two_of_five = [{"trace_id": "t1", "passed": True, "note": "fine", "failure_modes": []},
                   {"trace_id": "t3", "passed": True, "note": "", "failure_modes": []}]
    partial = merge_turn_reviews(two_of_five, traced_turns=5)
    assert partial["passed"] is None
    assert partial["note"].startswith("Carried over from single-turn reviews of 2 of 5 turns")
    assert partial["note"].endswith("fine")
    assert merge_turn_reviews(two_of_five, traced_turns=2)["passed"] is True       # every turn was read
    assert merge_turn_reviews(two_of_five, traced_turns=2)["note"] == "fine"


def test_one_failed_turn_fails_the_conversation_however_little_was_read() -> None:
    from agent_system.evals.trace_review import merge_turn_reviews

    merged = merge_turn_reviews([{"trace_id": "t4", "passed": False, "note": "wrong", "failure_modes": ["wrong tool"]}],
                                traced_turns=9)
    assert (merged["passed"], merged["first_bad_trace_id"], merged["note"]) == (False, "t4", "wrong")
