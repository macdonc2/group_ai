"""A web search query may contain only what the model was given."""

from __future__ import annotations

from datetime import datetime

from agent_system.evals.schema import EvalCase, Expect
from agent_system.evals.scorers import score_agent_case
from agent_system.evals.search_grounding import (
    agreement,
    check_turns,
    names_in,
    numbers_in,
    ungrounded,
)


def search(query: str, result: str = "") -> dict:
    return {"tool": "web_search", "arguments": {"query": query}, "result": result, "success": True}


def turn(user: str, *calls: dict, response: str = "", **trace) -> dict:
    return {"user": user, "response": response, "trace": {"user_input": user, "tool_calls": list(calls), **trace}}


def test_numbers_are_runs_of_two_or_more_digits() -> None:
    assert numbers_in("USDA small raw apple with skin 149 g 77 calories") == ["149", "77"]
    assert numbers_in("water bill 555 371 1400") == ["555", "371", "1400"]
    assert numbers_in("call 555-371-1400 or 1,024") == ["5553711400", "1024"]
    assert numbers_in("top 5 kolaches") == []                                   # a single digit says nothing


def test_names_are_capitalised_words_that_are_not_ordinary_vocabulary() -> None:
    assert names_in("What is Kettle Kolache Shoppe near Montrose on Friday") == ["Kettle", "Kolache", "Shoppe", "Montrose"]
    assert names_in("Riva's Italian restaurant") == ["Riva's", "Italian"]


def test_the_apple_query_from_production_is_caught() -> None:
    """What the agent searched for when asked 'How many calories in a small apple?'"""
    found = check_turns([turn("How many calories in a small apple?",
                              search("USDA small raw apple with skin 149 g 77 calories"))])
    assert len(found) == 1
    assert found[0].failed
    assert found[0].numbers == ("149", "77")
    assert found[0].names == ("USDA",)                  # a suspect, not a failure


def test_a_number_the_person_gave_is_grounded() -> None:
    assert check_turns([turn("Is a 149 g apple really 77 calories?", search("apple 149 g 77 calories"))]) == []
    assert ungrounded("events November 2026", "what's on", datetime(2026, 11, 30))["numbers"] == []   # this year


def test_a_follow_up_search_may_use_what_the_first_one_found() -> None:
    first = search("kolaches Montrose Springfield", result="Dough & Daughters, 410 Fairview Street, open 6am")
    clean = check_turns([turn("Where can I find kolaches in Montrose?", first,
                              search("Dough & Daughters 410 Fairview Street hours"))])
    assert [f.failed for f in clean] == [False]          # "Springfield" is a suspect name on the first query, no more
    guessed = check_turns([turn("Where can I find kolaches in Montrose?", first,
                                search("Corner Donuts 1103 Elm Row hours"))])
    assert [f.numbers for f in guessed if f.failed] == [("1103",)]


def test_what_was_said_or_found_in_an_earlier_turn_counts_as_given() -> None:
    earlier = turn("Tell me about Rivas", search("Rivas restaurant", result="Riva's, 1117 Juniper St"),
                   response="Riva's is at 1117 Juniper St.")
    assert check_turns([earlier, turn("When does it open?", search("Riva's 1117 Juniper hours"))]) == []


def test_memories_and_the_recorded_prompt_count_as_given() -> None:
    from_memory = turn("Call my dentist?", search("Dr Okafor dentist 555 0199"),
                       retrievals=[{"source": "entity_lookup", "query": "dentist",
                                    "hits": [{"name": "Dr Okafor", "content": "dentist, office 555 0199"}]}])
    assert check_turns([from_memory]) == []
    from_prompt = turn("What's near me?", search("coffee near 70001"),
                       llm_calls=[{"input_preview": "The user lives in zip 70001."}])
    assert check_turns([from_prompt]) == []


def test_a_name_alone_is_a_suspect_and_does_not_fail() -> None:
    found = check_turns([turn("What Italian restaurants are near me?", search("Italian restaurants Solano Marmont"))])
    assert found[0].names == ("Solano", "Marmont")
    assert not found[0].failed


def test_the_scorer_gates_on_numbers_across_all_turns_only_when_the_case_asks() -> None:
    case = EvalCase(id="c", turns=["a", "b"], expect=Expect(search_grounded=True))
    bad = {"path": ["ChatLoop"], "user_input": "How many calories in a small apple?",
           "tool_calls": [search("small apple 77 calories")], "response": "About 77."}
    last = {"path": ["ChatLoop"], "user_input": "thanks", "tool_calls": [], "response": "Any time."}
    scores = {s.name: s for s in score_agent_case(case, last, "Any time.", None, all_traces=[bad, last])}
    assert scores["search_grounding"].passed is False
    assert scores["search_grounding"].tag == "ungrounded_search"
    assert scores["search_grounding"].detail["queries_with_ungrounded_numbers"][0]["numbers"] == ["77"]
    quiet = EvalCase(id="c", turns=["a"])
    assert "search_grounding" not in {s.name for s in score_agent_case(quiet, bad, "About 77.", None)}


def test_agreement_with_labels_leaves_out_units_with_no_search() -> None:
    mode = "search_query_includes_llm_answer"
    units = [
        {"turns": [turn("calories?", search("apple 77 calories"))], "failure_modes": [mode]},        # caught
        {"turns": [turn("italian?", search("Italian Solano"))], "failure_modes": [mode]},           # missed by numbers
        {"turns": [turn("coffee?", search("Anvil coffee 1018 Larch"))], "failure_modes": []},  # false alarm
        {"turns": [turn("weather?", search("Springfield weather today"))], "failure_modes": []},         # clean
        {"turns": [turn("hello")], "failure_modes": []},                                             # no search: not counted
    ]
    assert agreement(units, mode) == {"units_with_a_search": 4, "labelled": 2, "caught": 1, "missed": 1,
                                      "false_alarms": 1, "correctly_clean": 1}
    assert agreement(units, mode, by="either")["caught"] == 2


def test_the_failure_mode_suite_asks_for_the_check_on_its_search_cases() -> None:
    from agent_system.evals.schema import load_suite

    suite = load_suite("failure_modes")
    grounded = [c.id for c in suite.cases if c.expect.search_grounded]
    assert len(grounded) == 3
    assert all(c.web_fixture for c in suite.cases)                     # nothing here reaches the live web
    assert all(c.tags for c in suite.cases)                            # each case names its failure mode
