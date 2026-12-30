"""Checks that run on every production turn when its trace is saved.

The review screen used to be the only place a check met real traffic, so a failure waited for
someone to open it. These run in the app as each turn finishes, cost nothing (no model call)
and store their result next to the trace (`turn_checks`). Three things read that table: the
alerts endpoint (rates over a day), the review queue (flagged conversations first) and anyone
asking how often a named failure happens.

A flag is a reason to read a turn, not a verdict. `turn_error`, `tool_failed` and
`search_empty` are facts from the trace. `search_ungrounded` is the search check from
`search_grounding.py`, which has known false flags (today's date) and misses.

`check_turn` is pure. It is handed to the persistence layer at startup
(`trace_repository.set_turn_checker`) because that layer may not import from `evals`.
"""

from __future__ import annotations

import re
from typing import Any

from agent_system.evals.search_grounding import SEARCH_TOOLS, check_turns

# What each flag means, for the review screen.
FLAGS = {
    "turn_error": "The turn ended in an error, a timeout or the step limit.",
    "tool_failed": "A tool call reported failure.",
    "search_empty": "A web search came back with no results.",
    "search_ungrounded": "A search query carried a number the model was not given.",
    "asked_known_location": "The reply asked where the person is, though their stored home area was in the turn.",
    "one_map_for_options": "The person asked for a kind of place and the reply mapped exactly one.",
    "claims_without_lookup": "The reply cited a percentage or research with no web search in the turn.",
    "recent_without_lookup": "The person asked how something stands now or lately, and the turn used no tool.",
    "page_failure_unreported": "A page could not be read and the reply does not link to it or say so.",
}

_NO_RESULTS = re.compile(r"\bno (instant )?results\b|\bfound 0 results\b", re.I)


def search_was_empty(call: dict[str, Any]) -> bool:
    """A search that succeeded and returned nothing, going by what the tool said."""
    return call.get("tool") in SEARCH_TOOLS and bool(_NO_RESULTS.search(str(call.get("result") or "")[:300]))


# A question to the person about where they are. Matched only inside a sentence that ends in "?".
_WHERE_ARE_YOU = re.compile(
    r"\bwhere (are you|do you live|you(?:'| a)re)\b"
    r"|\b(what|which)(?:'s| is| are)? (your )?(nearest |closest )?"
    r"(neighbou?rhood|city|town|area|zip ?code|cross[- ]streets?|intersection|address|location|landmark)\b"
    r"|\byour (current )?(location|address|zip ?code|neighbou?rhood|cross[- ]streets?)\b",
    re.I)
_SENTENCE_END = re.compile(r"[.!?\n]")


def home_area_in_turn(trace: dict[str, Any]) -> str:
    """The stored home area the model was given this turn, or ""."""
    for r in trace.get("retrievals") or []:
        if r.get("source") == "home_area":
            return next((str(h.get("place") or "") for h in r.get("hits") or [] if isinstance(h, dict)), "")
    return ""


def asked_where(response: str) -> bool:
    """Whether the reply asks the person where they are. A pattern match on questions only:
    it misses unusual phrasings and cannot tell a needed question (two homes) from a lazy one."""
    for part in str(response or "").split("?")[:-1]:
        question = _SENTENCE_END.split(part)[-1]
        if _WHERE_ARE_YOU.search(question):
            return True
    return False


# A request for a kind of place, not one named place: "where can I get...", "... near me".
_WANTS_OPTIONS = re.compile(
    r"\bwhere (can|could|do|should) (i|we) (get|find|buy|go|take|eat|rent)\b"
    r"|\b(near me|close by|nearby|around here|around me|in my area|near here)\b"
    r"|\b(some|any|good|best|fun|cool) (places?|spots?|shops?|stores?|restaurants?|bars?|cafes?)\b",
    re.I)
_LOOKUP_TOOLS = frozenset({"web_search", "read_webpage"})
_PERCENT = re.compile(r"\b\d+(?:\.\d+)?\s?(?:%|percent\b)", re.I)
_CITES_RESEARCH = re.compile(
    r"\b(studies|research|surveys?|data|statistics|evidence) (show|shows|suggest|suggests|find|finds|indicate|indicates|found)\b"
    r"|\baccording to (studies|research|surveys?|the data|statistics)\b|\bstatistically\b",
    re.I)


# How something stands now. "today" and "tonight" alone are left out: they are mostly about the
# person's own day, which the calendar and events tools answer.
_ASKS_ABOUT_NOW = re.compile(
    r"\b(these days|nowadays|lately|recently|currently|right now|at the moment|this (year|month|season)|so far this)\b"
    r"|\b(latest|newest|most recent|current|up[- ]to[- ]date)\b"
    r"|\b(of|in|about) \w+(?: \w+)? today\b|\bwhat(?:'s| is| has)(?: been)? (happening|going on|new)\b",
    re.I)


def mapped_one_of_several(trace: dict[str, Any], earlier: list[dict[str, Any]] | None = None) -> bool:
    """The person asked for a kind of place and exactly one map was added. The request may be
    the turn before: the agent asks where they are, and the answer to that is this turn's
    message. A pattern match on the request: it cannot tell whether the results named more
    than one place."""
    maps = [c for c in trace.get("tool_calls") or [] if c.get("tool") == "show_map" and c.get("success") is not False]
    asked = [str(trace.get("user_input") or ""), *(str(t.get("user") or "") for t in (earlier or [])[-1:])]
    return len(maps) == 1 and any(_WANTS_OPTIONS.search(a) for a in asked)


def asked_about_now_without_lookup(trace: dict[str, Any]) -> bool:
    """The person asked how something stands now or lately and the turn called no tool at all.
    A pattern match on the request: "current" in another sense is flagged too."""
    return not (trace.get("tool_calls") or []) and bool(_ASKS_ABOUT_NOW.search(str(trace.get("user_input") or "")))


def cited_without_lookup(trace: dict[str, Any]) -> bool:
    """The reply gives a percentage the person did not give, or says what research shows, in a
    turn with no web search or page read. It sees figures and stock phrases only: a claim made
    in plain words passes, and so does a figure taken from an earlier turn's search."""
    if any(c.get("tool") in _LOOKUP_TOOLS for c in trace.get("tool_calls") or []):
        return False
    response, asked = str(trace.get("response") or ""), str(trace.get("user_input") or "")
    given = {m.group(0).replace(" ", "").lower() for m in _PERCENT.finditer(asked)}
    new_figures = [m.group(0) for m in _PERCENT.finditer(response) if m.group(0).replace(" ", "").lower() not in given]
    return bool(new_figures) or bool(_CITES_RESEARCH.search(response))


def unreported_page_failures(trace: dict[str, Any]) -> list[str]:
    """URLs of pages a read_webpage call failed on that the reply does not contain."""
    response = str(trace.get("response") or "")
    urls = [str((c.get("arguments") or {}).get("url") or "") for c in trace.get("tool_calls") or []
            if c.get("tool") == "read_webpage" and c.get("success") is False]
    return [u for u in dict.fromkeys(urls) if u and u not in response]


def check_turn(trace: dict[str, Any], earlier: list[dict[str, Any]] | None = None) -> tuple[list[str], dict[str, int]]:
    """Flags and counts for one turn.

    `trace` is the stored trace. `earlier` holds the conversation's previous turns, oldest
    first, each `{"user", "response", "trace"}`; the search check needs them to know what the
    model had already been given. The counts are the denominators for rates: a share of empty
    searches needs the number of searches, not the number of turns.
    """
    calls = trace.get("tool_calls") or []
    searches = [c for c in calls if c.get("tool") in SEARCH_TOOLS]
    empty = [c for c in searches if search_was_empty(c)]
    failed = [c for c in calls if c.get("success") is False]
    flags: list[str] = []
    if trace.get("error"):
        flags.append("turn_error")
    if failed:
        flags.append("tool_failed")
    if empty:
        flags.append("search_empty")
    if searches:
        turns = [*(earlier or []), {"user": trace.get("user_input"), "response": trace.get("response"), "trace": trace}]
        if any(f.failed and f.turn == len(turns) - 1 for f in check_turns(turns)):
            flags.append("search_ungrounded")
    if home_area_in_turn(trace) and asked_where(trace.get("response") or ""):
        flags.append("asked_known_location")
    if mapped_one_of_several(trace, earlier):
        flags.append("one_map_for_options")
    if asked_about_now_without_lookup(trace):
        flags.append("recent_without_lookup")
    if cited_without_lookup(trace):
        flags.append("claims_without_lookup")
    if unreported_page_failures(trace):
        flags.append("page_failure_unreported")
    # A fact, not a flag: how many earlier messages the model could not see. It is the
    # denominator for "does the agent get worse once it cannot see the start".
    history = trace.get("history") or {}
    return flags, {"tool_calls": len(calls), "tool_failures": len(failed),
                   "searches": len(searches), "searches_empty": len(empty),
                   "history_omitted": int(history.get("omitted") or 0),
                   "history_clipped": int(history.get("clipped") or 0)}
