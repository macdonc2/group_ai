"""The checks that run on every stored turn: what they flag and what they count."""

import pytest

from agent_system.evals.turn_checks import FLAGS, check_turn

pytestmark = pytest.mark.unit


def search(query: str, result: str = "Found 3 results for it", success: bool = True) -> dict:
    return {"tool": "web_search", "arguments": {"query": query}, "result": result, "success": success}


def trace(user: str, *calls: dict, error: str | None = None, response: str = "Here you go.") -> dict:
    return {"user_input": user, "response": response, "tool_calls": list(calls), "error": error}


def test_a_clean_turn_has_no_flags_and_is_still_counted():
    flags, stats = check_turn(trace("Find a taco place nearby", search("taco restaurants near me")))
    assert flags == []
    assert stats == {"tool_calls": 1, "tool_failures": 0, "searches": 1, "searches_empty": 0}


def test_a_turn_with_no_tools_is_checked_too():
    assert check_turn(trace("hello")) == ([], {"tool_calls": 0, "tool_failures": 0, "searches": 0, "searches_empty": 0})


@pytest.mark.parametrize("said", [
    "No instant results found for 'taco restaurants'.",
    "No results found for 'taco restaurants'.",
    "Found 0 results",
])
def test_a_search_that_returned_nothing_is_flagged(said):
    flags, stats = check_turn(trace("Find a taco place", search("taco restaurants", said), search("tacos houston")))
    assert flags == ["search_empty"]
    assert (stats["searches"], stats["searches_empty"]) == (2, 1)


def test_a_page_that_mentions_no_results_far_down_is_not_an_empty_search():
    long_page = "Found 2 results. " + "x" * 400 + " the study found no results of note"
    assert check_turn(trace("Any news on the study?", search("study news", long_page)))[0] == []


def test_another_tool_saying_no_results_is_not_a_search():
    call = {"tool": "search_memory", "arguments": {}, "result": "No results found.", "success": True}
    assert check_turn(trace("What did I say about tacos?", call))[0] == []


def test_a_failed_tool_and_a_failed_turn_are_separate_flags():
    broken = {"tool": "get_upcoming_events", "arguments": {}, "result": "database connection lost", "success": False}
    flags, stats = check_turn(trace("What's on tomorrow?", broken, error="timeout"))
    assert flags == ["turn_error", "tool_failed"]
    assert stats["tool_failures"] == 1


def test_a_search_carrying_a_figure_the_model_made_up_is_flagged():
    flags, _ = check_turn(trace("How many calories in a small apple?", search("small apple 149 grams 77 calories")))
    assert flags == ["search_ungrounded"]


def test_a_figure_the_person_gave_earlier_in_the_conversation_is_grounded():
    earlier = [{"user": "My apple weighs 149 grams.", "response": "Noted.", "trace": {}}]
    now = trace("How many calories is that?", search("apple 149 grams calories"))
    assert check_turn(now, earlier)[0] == []
    assert check_turn(now)[0] == ["search_ungrounded"]       # without the earlier turn it is a guess


def test_only_this_turn_is_judged_not_the_earlier_ones():
    earlier = [{"user": "Calories in an apple?", "response": "About 77.",
                "trace": trace("Calories in an apple?", search("apple 77 calories"))}]
    assert check_turn(trace("Thanks, and a banana?", search("banana calories")), earlier)[0] == []


def test_every_flag_has_a_description():
    seen = set()
    for t in (trace("x", search("apple 77 calories", "No results found for it", success=False), error="error"),):
        seen.update(check_turn(t)[0])
    assert seen == set(FLAGS)
