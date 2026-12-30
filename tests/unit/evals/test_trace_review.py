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


# -- tags, per-criterion verdicts, the drill-down and the split by length ---------------------

from agent_system.evals.trace_review import (  # noqa: E402
    FAILURE_KINDS,
    clean_diagnosis,
    clean_tags,
    criterion_names,
    length_bucket,
    load_rubrics,
    reconcile_criteria,
)

KNOWN = ("bad_search_query", "map_shows_too_little")


def test_every_criterion_has_a_complete_rubric() -> None:
    rubrics = load_rubrics()
    assert rubrics["version"] >= 1
    assert {"question", "pass_when", "fail_when", "decision_rules", "tiebreaker", "examples"} <= set(rubrics["session"])
    for criterion in rubrics["criteria"]:
        assert criterion["name"] == normalise_mode(criterion["name"])
        assert criterion["evaluator"] in ("judge", "code")
        assert criterion["question"].endswith("?")
        assert criterion["tiebreaker"]
        assert criterion["pass_when"]
        assert criterion["fail_when"]
        assert criterion["decision_rules"]
        verdicts = [e["verdict"] for e in criterion["examples"]]
        assert verdicts.count("pass") >= 2
        assert verdicts.count("fail") >= 2
    assert len(set(criterion_names())) == len(criterion_names()) > 0


def test_a_tag_only_stays_with_the_verdict_it_goes_with() -> None:
    assert clean_tags(True, ["needed_correction", "not_the_model", "made up"]) == ["needed_correction"]
    assert clean_tags(False, ["needed_correction", "Not_The_Model "]) == ["not_the_model"]
    assert clean_tags(None, ["needed_correction", "not_the_model"]) == []


def test_a_passing_conversation_can_carry_a_failed_criterion_and_no_chips() -> None:
    modes, verdicts = reconcile_criteria(True, [], {"bad_search_query": "fail", "map_shows_too_little": "pass"}, known=KNOWN)
    assert modes == []
    assert verdicts == {"bad_search_query": "fail", "map_shows_too_little": "pass"}


def test_on_a_failed_conversation_chips_and_failed_criteria_agree() -> None:
    modes, verdicts = reconcile_criteria(False, ["wrong tool", "map_shows_too_little"],
                                         {"bad_search_query": "fail", "map_shows_too_little": "pass"}, known=KNOWN)
    assert modes == ["wrong tool", "map_shows_too_little", "bad_search_query"]   # the failed criterion gets its chip
    assert verdicts == {"bad_search_query": "fail", "map_shows_too_little": "fail"}  # a chip means it failed


def test_a_save_that_knows_nothing_of_criteria_keeps_them_and_lets_the_chips_win() -> None:
    stored = {"bad_search_query": "fail", "map_shows_too_little": "pass"}
    modes, verdicts = reconcile_criteria(False, ["wrong tool"], None, stored=stored, known=KNOWN)
    assert modes == ["wrong tool"]                       # the chip was removed in a list view
    assert verdicts == {"map_shows_too_little": "pass"}  # so its failed verdict goes; the pass stays
    assert reconcile_criteria(True, [], None, stored=stored, known=KNOWN) == ([], stored)


def test_unknown_criteria_and_verdicts_are_dropped() -> None:
    assert reconcile_criteria(None, [], {"nonsense": "fail", "bad_search_query": "maybe"}, known=KNOWN) == ([], {})


def test_the_drill_down_is_only_for_a_failed_conversation_of_several_turns() -> None:
    assert clean_diagnosis(True, 5, None, cannot_tell=True, kind="anchoring") is None
    assert clean_diagnosis(False, 1, None, cannot_tell=True, kind="anchoring") is None
    assert clean_diagnosis(False, 3, None) is None
    assert clean_diagnosis(False, 3, None, cannot_tell=True) == {"cannot_tell": True, "kind": None, "decided_by": "reading"}
    # marking a turn and saying "cannot tell" exclude each other, and the turn wins
    assert clean_diagnosis(False, 3, "t-2", cannot_tell=True, kind="truncation", decided_by="replay") == {
        "cannot_tell": False, "kind": "truncation", "decided_by": "replay"}
    assert clean_diagnosis(False, 3, "t-2", kind="made up") is None
    assert "single_turn" in FAILURE_KINDS
    assert "unknown" in FAILURE_KINDS


def test_conversation_lengths_fall_into_four_buckets() -> None:
    assert [length_bucket(n) for n in (0, 1, 2, 4, 5, 9, 10, 40)] == ["1", "1", "2-4", "2-4", "5-9", "5-9", "10+", "10+"]


def test_the_summary_splits_verdicts_by_length_and_withholds_a_rate_from_a_thin_bucket() -> None:
    short = [Review(passed=i < 6, modes=(), at=T0 + timedelta(minutes=i), turns=1) for i in range(8)]
    long = [Review(passed=False, modes=(), at=T0 + timedelta(hours=1, minutes=i), turns=6) for i in range(3)]
    rows = {row["turns"]: row for row in summarise(short + long, criteria=KNOWN)["by_length"]}
    assert (rows["1"]["reviewed"], rows["1"]["passed"], rows["1"]["failed"], rows["1"]["pass_rate"]) == (8, 6, 2, 0.75)
    assert rows["1"]["low"] < 0.75 < rows["1"]["high"]
    assert (rows["5-9"]["failed"], rows["5-9"]["too_few"], rows["5-9"]["pass_rate"]) == (3, True, None)
    assert rows["10+"]["reviewed"] == 0


def test_the_summary_counts_tags_criteria_and_how_far_failures_are_diagnosed() -> None:
    reviews = [
        Review(passed=True, modes=(), at=T0, turns=3, tags=("needed_correction",), criteria={"bad_search_query": "fail"}),
        Review(passed=True, modes=(), at=T0 + timedelta(minutes=1), criteria={"bad_search_query": "pass"}),
        Review(passed=False, modes=("bad_search_query",), at=T0 + timedelta(minutes=2), turns=4,
               criteria={"bad_search_query": "fail"}, first_bad_marked=True, kind="anchoring"),
        Review(passed=False, modes=(), at=T0 + timedelta(minutes=3), turns=2, cannot_tell=True),
        Review(passed=False, modes=(), at=T0 + timedelta(minutes=4), turns=7, tags=("not_the_model",)),
        Review(passed=False, modes=(), at=T0 + timedelta(minutes=5), turns=1),      # one turn: nothing to drill into
    ]
    out = summarise(reviews, criteria=KNOWN)
    assert out["tags"] == {"needed_correction": 1, "not_the_model": 1}
    assert out["criteria"][0] == {"criterion": "bad_search_query", "checked": 3, "passed": 1, "failed": 2, "failed_on_passing": 1}
    assert out["criteria"][1]["checked"] == 0
    assert out["drilldown"] == {"failed_multi_turn": 3, "first_bad_marked": 1, "cannot_tell": 1, "missing_first_bad": 1,
                                "missing_kind": 2, "kinds": {"anchoring": 1}}


def test_stored_fails_survive_a_verdict_given_by_a_save_that_knows_nothing_of_criteria() -> None:
    stored = {"bad_search_query": "fail", "map_shows_too_little": "pass"}
    modes, verdicts = reconcile_criteria(False, [], None, stored=stored, known=KNOWN, was_failed=False)
    assert modes == ["bad_search_query"]
    assert verdicts == stored


def test_with_no_verdict_a_failed_criterion_adds_no_chip_but_a_chip_still_means_fail() -> None:
    modes, verdicts = reconcile_criteria(None, [], {"bad_search_query": "fail"}, known=KNOWN)
    assert (modes, verdicts) == ([], {"bad_search_query": "fail"})
    modes, verdicts = reconcile_criteria(None, ["map_shows_too_little"], {}, known=KNOWN)
    assert (modes, verdicts) == (["map_shows_too_little"], {"map_shows_too_little": "fail"})
    modes, verdicts = reconcile_criteria(None, [], None, stored={"bad_search_query": "fail"}, known=KNOWN)
    assert verdicts == {"bad_search_query": "fail"}
