"""Where a memory question went right or wrong: retrieval, selection for the prompt, or use."""

from __future__ import annotations

from agent_system.evals.schema import EvalCase, Expect
from agent_system.evals.scorers import MEMORY_STAGES, score_agent_case, score_memory_stage

CASE = EvalCase(id="c", turns=["What does Rach do for work?"],
                expect=Expect(must_recall=["pediatric nurse"], must_mention=["nurse"]))
GOOD, BAD = "Rachel works as a pediatric nurse.", "I'm not sure what Rach does."


def trace(*hits: dict) -> dict:
    return {"path": ["ChatLoop"], "tool_calls": [],
            "retrievals": [{"source": "entity_lookup", "query": "Rach", "hits": list(hits)}] if hits else []}


def hit(content: str, used: bool = True) -> dict:
    return {"type": "person", "name": "Rachel", "content": content, "used_in_prompt": used}


def stage(case: EvalCase, t: dict, reply: str) -> str:
    score = score_memory_stage(case, t, reply)
    assert score is not None
    assert score.passed is True                      # diagnosis only: it never fails a case
    assert score.detail["stage"] in MEMORY_STAGES
    return score.detail["stage"]


def test_the_five_stages() -> None:
    notes = "spouse | Loves tacos; works as a pediatric nurse"
    assert stage(CASE, trace(hit(notes)), GOOD) == "used"
    assert stage(CASE, trace(hit(notes)), BAD) == "in_prompt_not_used"
    assert stage(CASE, trace(hit(notes, used=False)), BAD) == "retrieved_not_in_prompt"
    assert stage(CASE, trace(hit("spouse")), BAD) == "not_retrieved"
    assert stage(CASE, trace(), GOOD) == "answered_without_retrieval"


def test_a_tool_result_counts_as_retrieved_and_in_the_prompt() -> None:
    t = {"path": ["ChatLoop"], "retrievals": [],
         "tool_calls": [{"tool": "recall_about_topic", "arguments": {"topic": "Rachel"},
                         "result": "Rachel: spouse. Works as a pediatric nurse."}]}
    assert stage(CASE, t, GOOD) == "used"


def test_every_named_fact_must_be_there() -> None:
    both = EvalCase(id="c", turns=["Rachel and Zane are coming, what should I avoid?"],
                    expect=Expect(should_recall=["cilantro", "shellfish"], must_mention=["cilantro", "shellfish"]))
    only_one = trace(hit("hates cilantro"))
    assert stage(both, only_one, "Skip the cilantro and the shellfish.") == "answered_without_retrieval"
    assert stage(both, only_one, "Skip the cilantro.") == "not_retrieved"


def test_should_recall_diagnoses_without_failing_the_case() -> None:
    lenient = EvalCase(id="c", turns=["Where's that bar I like?"],
                       expect=Expect(should_recall=["Winnie"], must_mention=["Winnie"]))
    scores = {s.name: s for s in score_agent_case(lenient, trace(), "That would be Winnie's.", None)}
    assert "recall" not in scores                            # must_recall would have failed the case here
    assert scores["memory_stage"].detail["stage"] == "answered_without_retrieval"
    assert all(s.passed for s in scores.values())


def test_no_stage_without_a_named_fact_or_without_a_wording_check() -> None:
    assert score_memory_stage(EvalCase(id="c", turns=["hi"], expect=Expect(must_mention=["hello"])), trace(), "hello") is None
    assert score_memory_stage(EvalCase(id="c", turns=["hi"], expect=Expect(must_recall=["x"])), trace(), "x") is None


def test_the_memory_suite_names_a_fact_wherever_an_answer_depends_on_one() -> None:
    from agent_system.evals.schema import load_suite

    cases = load_suite("memory_retrieval").cases
    staged = [c.id for c in cases if (c.expect.must_recall or c.expect.should_recall)
              and (c.expect.must_mention or c.expect.must_mention_any)]
    assert len(staged) == 12, staged
    # The rest: three honesty cases where nothing should be recalled, one whose fact ("Bo") is too
    # short to match safely, and one that checks the tool call instead of the reply's wording.
    assert {c.id for c in cases} - set(staged) == {
        "nickname_pet", "semantic_no_false_link", "unknown_entity_no_fabrication", "empty_memory_honesty",
        "standing_instruction_reaches_router"}
