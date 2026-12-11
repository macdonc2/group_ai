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
    return flags, {"tool_calls": len(calls), "tool_failures": len(failed),
                   "searches": len(searches), "searches_empty": len(empty)}
