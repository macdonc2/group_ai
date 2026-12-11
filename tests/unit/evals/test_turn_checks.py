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
    for t in (trace("x", search("apple 77 calories", "No results found for it", success=False), error="error"),
              at_home("Where are you right now?")):
        seen.update(check_turn(t)[0])
    assert seen == set(FLAGS)


# -- asking where the person is when their stored home area was in the turn -----------------------


def at_home(response: str, place: str = "Fernwood, Springfield") -> dict:
    t = trace("Where can I get an oil change close by?", response=response)
    if place:
        t["retrievals"] = [{"source": "home_area", "query": "", "hits": [{"place": place}]}]
    return t


@pytest.mark.parametrize("reply", [
    "I have your favourite cafe, but not your starting corner. What's your nearest cross street?",
    "Happy to help!\n\n**What neighborhood or nearby intersection should I search around?**",
    "Where are you right now?",
    "Sure. Which city are you in?",
    "Can you share your current location?",
])
def test_asking_where_the_person_is_when_their_home_area_was_given_is_flagged(reply):
    assert check_turn(at_home(reply))[0] == ["asked_known_location"]


@pytest.mark.parametrize("reply", [
    "I searched around Fernwood. Speedy Lube on Elm Street is closest. Want directions?",
    "Your address is not something I store. Here are three shops near Fernwood.",    # a statement, not a question
    "Which of these three shops should I put on the map?",
    "Here you go.",
])
def test_a_reply_that_uses_the_home_area_is_not_flagged(reply):
    assert check_turn(at_home(reply))[0] == []


def test_asking_is_fine_when_no_home_area_is_stored():
    assert check_turn(at_home("What's your nearest cross street?", place=""))[0] == []
