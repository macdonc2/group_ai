"""Run fingerprints: what changed between two runs' rulebooks, and which cases have stopped moving."""

from __future__ import annotations

from agent_system.evals import provenance
from agent_system.evals.schema import EvalCase, Expect, Suite


def suite(**case_kw) -> Suite:
    base = {"id": "a", "turns": ["hi"], "expect": Expect(must_mention=["hello"])}
    return Suite(name="t", rubrics=["agent_flow"], cases=[EvalCase(**{**base, **case_kw}),
                                                          EvalCase(id="b", turns=["bye"])])


def test_notes_for_people_do_not_change_a_case_hash() -> None:
    plain = provenance.fingerprint(suite())
    noted = provenance.fingerprint(suite(description="x", reference_reply="hello there", allow_do_nothing="y",
                                         incident="z", tags=["t"]))
    assert plain == noted
    assert set(plain["cases"]) == {"a", "b"}
    assert plain["rubrics"]["agent_flow"]


def test_a_changed_expectation_or_turn_changes_only_that_case() -> None:
    before = provenance.fingerprint(suite())
    after = provenance.fingerprint(suite(expect=Expect(must_mention=["hi"])))
    assert before["cases"]["a"] != after["cases"]["a"]
    assert before["cases"]["b"] == after["cases"]["b"]
    out = provenance.compare(before, after)
    assert out["comparable"] is False
    assert out["changed_cases"] == ["a"]
    assert "1 shared case changed (a)" in out["note"]


def test_suite_settings_count_as_scoring() -> None:
    a = provenance.fingerprint(suite())
    stricter = suite().model_copy(update={"pass_threshold": 4.0})
    out = provenance.compare(a, provenance.fingerprint(stricter))
    assert out["scoring_changed"] is True
    assert out["changed_cases"] == []
    assert out["comparable"] is False


def test_same_rulebook_is_comparable_and_a_missing_one_is_unknown() -> None:
    a = provenance.fingerprint(suite())
    assert provenance.compare(a, provenance.fingerprint(suite()))["comparable"] is True
    unknown = provenance.compare(None, a)
    assert unknown["comparable"] is None
    assert unknown["known"] is False


def test_a_reworded_tool_is_named_but_does_not_make_runs_incomparable() -> None:
    a = provenance.fingerprint(suite())
    assert a["tools"]["loop/add_to_calendar"]
    b = {**a, "tools": {**a["tools"], "loop/add_to_calendar": "different", "loop/new_tool": "x"}}
    out = provenance.compare(a, b)
    assert out["comparable"] is True          # the rulebook is the same; the app changed
    assert out["changed_tools"] == ["loop/add_to_calendar", "loop/new_tool"]
    assert "2 tools" in out["note"]
    assert provenance.compare(a, provenance.fingerprint(suite()))["changed_tools"] == []
    before_tools_were_recorded = {k: v for k, v in a.items() if k != "tools"}
    assert provenance.compare(before_tools_were_recorded, a)["changed_tools"] is None   # unknown, not unchanged


def test_only_shared_cases_are_reported_as_changed() -> None:
    a = {"cases": {"a": "1", "gone": "2"}, "scoring": "s", "rubrics": {}}
    b = {"cases": {"a": "1", "new": "3"}, "scoring": "s", "rubrics": {}}
    assert provenance.compare(a, b)["comparable"] is True


def run(attempts: dict[str, list[bool]], hashes: dict[str, str] | None = None) -> dict:
    return {"attempts": attempts, "fingerprint": {"cases": hashes} if hashes else None}


def test_case_history_sorts_cases_after_enough_runs() -> None:
    runs = [run({"solid": [True], "broken": [False], "flaky": [True, False], "new": [True]}),
            run({"solid": [True], "broken": [False], "flaky": [True]}),
            run({"solid": [True, True], "broken": [False], "flaky": [True]})]
    out = provenance.case_history(runs, min_runs=3)
    assert out["always_pass"] == ["solid"]
    assert out["always_fail"] == ["broken"]
    assert out["mixed"] == ["flaky"]
    assert out["too_few_runs"] == ["new"]


def test_an_edited_case_starts_a_fresh_history() -> None:
    newest_first = [run({"a": [True]}, {"a": "v2"}), run({"a": [True]}, {"a": "v2"}),
                    run({"a": [False]}, {"a": "v1"}), run({"a": [True]}, {"a": "v2"})]
    out = provenance.case_history(newest_first, min_runs=2)
    assert out["runs_counted"] == {"a": 2}          # stops at the first older run where the case differed
    assert out["always_pass"] == ["a"]


def test_a_reworded_system_prompt_is_named_and_does_not_make_the_runs_unfair():
    a = provenance.fingerprint(suite())
    b = {**a, "prompts": {**a["prompts"], "loop/chat": "000000000000"}}
    out = provenance.compare(a, b)
    assert out["changed_prompts"] == ["loop/chat"]
    assert out["comparable"] is True
    assert "1 system prompt differed (loop/chat)" in out["note"]
    assert provenance.compare(a, a)["changed_prompts"] == []
    before = {k: v for k, v in a.items() if k != "prompts"}
    assert provenance.compare(before, a)["changed_prompts"] is None            # unknown, not unchanged


def test_a_saved_turn_is_stamped_with_the_prompt_wording():
    from agent_system.adapters.outbound.llm import prompt_contracts
    from agent_system.adapters.outbound.persistence.trace_repository import build_stamp

    assert build_stamp()["prompts"] == prompt_contracts.digest()
