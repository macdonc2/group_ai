"""The graders are tested before the agent is: a reply that does no work must fail every case
(or the case says why not), and a correct reply in ordinary wording must pass.

These run over the real suite files with no model and no database, so they gate every commit.
"""

from __future__ import annotations

import pytest

from agent_system.evals import grader_check, reference_check
from agent_system.evals.schema import EvalCase, Expect, Suite, list_suites, load_suite
from agent_system.evals.scorers import score_agent_case

SUITE = Suite(name="t")


def case(**expect) -> EvalCase:
    return EvalCase(id="c", turns=["Is Bo a dog or a cat?"], expect=Expect(**expect))


# -- the gate over the real suites -------------------------------------------------------


def test_no_case_passes_a_do_nothing_reply_without_saying_why() -> None:
    weak = [f"{c.suite}/{c.case_id} (passed by {', '.join(c.do_nothing_passes)})"
            for c in grader_check.check_all() if c.weak]
    assert not weak, ("These cases pass an agent that did nothing. Add a check a lazy reply fails, or set "
                      "allow_do_nothing on the case with the reason:\n  " + "\n  ".join(weak))


def test_no_stale_excuse() -> None:
    stale = [f"{c.suite}/{c.case_id}" for c in grader_check.check_all() if c.stale_excuse]
    assert not stale, f"allow_do_nothing is set but every do-nothing reply already fails: {stale}"


def test_an_empty_reply_fails_every_case_even_an_excused_one() -> None:
    passed = [f"{c.suite}/{c.case_id}" for c in grader_check.check_all() if "silent" in c.passed_by]
    assert not passed


def test_every_wording_check_accepts_its_reference_reply() -> None:
    checks = reference_check.check_all()
    assert not [f"{c.suite}/{c.case_id}" for c in checks if c.missing], "wording-checked cases need a reference_reply"
    strict = [f"{c.suite}/{c.case_id}: {'; '.join(c.detail)}" for c in checks if c.too_strict]
    assert not strict, "These checks reject a correct answer:\n  " + "\n  ".join(strict)


@pytest.mark.parametrize("name", list_suites())
def test_every_suite_says_what_a_pass_shows_and_what_it_does_not(name: str) -> None:
    suite = load_suite(name)
    assert len(suite.claim) > 40, f"{name} needs a claim"
    assert len(suite.does_not_show) > 40, f"{name} needs does_not_show"


# -- the checker itself, on small made-up cases ------------------------------------------


def test_a_case_that_asserts_nothing_is_weak() -> None:
    check = grader_check.check_case(case(answer_criteria="be helpful"), SUITE)
    assert set(check.do_nothing_passes) == {"apology", "echo"}      # the empty reply is caught for every case
    assert check.weak


def test_a_required_word_that_is_in_the_question_only_stops_the_apology() -> None:
    check = grader_check.check_case(case(must_mention=["cat"]), SUITE)
    assert check.do_nothing_passes == ("echo",)
    assert check.failed_on["apology"] == ("mentions",)


def test_a_required_word_from_the_answer_stops_all_three() -> None:
    check = grader_check.check_case(case(must_mention_any=["tabby", "Bo is a cat"]), SUITE)
    assert check.do_nothing_passes == ()
    assert not check.weak


def test_an_excuse_clears_weak_and_goes_stale_when_no_longer_needed() -> None:
    excused = EvalCase(id="c", turns=["hi"], allow_do_nothing="any polite reply is right")
    assert not grader_check.check_case(excused, SUITE).weak
    unneeded = EvalCase(id="c", turns=["hi"], allow_do_nothing="x", expect=Expect(must_mention=["hello"]))
    assert grader_check.check_case(unneeded, SUITE).stale_excuse


def test_tool_only_case_is_reported_as_answer_unchecked_not_weak() -> None:
    check = grader_check.check_case(case(tool="web_search", tool_args={"query": "bo"}), SUITE)
    assert check.do_nothing_passes == ()                    # no tool call, so the tool check fails
    assert grader_check.SHORTCUT in check.passed_by
    assert check.answer_unchecked


def test_a_guard_only_case_passes_when_nothing_is_stored() -> None:
    guard = EvalCase(id="c", turns=["If I had a cat I'd name it Pixel."], expect=Expect(forbid_entities=["Pixel"]))
    assert grader_check.check_case(guard, SUITE).weak


def test_a_planned_fault_that_is_never_reached_fails_the_do_nothing_reply() -> None:
    from agent_system.evals.tool_faults import ToolFault

    faulted = EvalCase(id="c", turns=["search for x"], tool_faults=[ToolFault(tool="web_search")],
                       expect=Expect(tool="web_search"))
    check = grader_check.check_case(faulted, SUITE)
    assert "faults_fired" in check.failed_on["apology"]
    assert grader_check.SHORTCUT in check.passed_by        # calls the tool, meets the fault, says nothing useful


def test_replied_is_scored_on_every_case() -> None:
    scores = {s.name: s for s in score_agent_case(case(), {"path": ["ChatLoop"]}, "   ", None)}
    assert scores["replied"].passed is False
    assert scores["replied"].tag == "no_reply"
    assert score_agent_case(case(), {"path": ["ChatLoop"]}, "ok", None)[0].passed


def test_reference_reply_exposes_a_check_that_is_too_strict() -> None:
    strict = EvalCase(id="c", turns=["what is 2^10?"], reference_reply="2^10 is 1,024.", expect=Expect(must_mention=["1024"]))
    result = reference_check.check_case(strict, "t")
    assert result.too_strict
    assert result.rejected_by == ("mentions",)
    fixed = strict.model_copy(update={"expect": Expect(must_mention_any=["1024", "1,024"])})
    assert not reference_check.check_case(fixed, "t").too_strict
    assert reference_check.check_case(case(must_mention=["cat"]), "t").missing
