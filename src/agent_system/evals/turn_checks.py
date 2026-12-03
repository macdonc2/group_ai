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
}

_NO_RESULTS = re.compile(r"\bno (instant )?results\b|\bfound 0 results\b", re.I)


def search_was_empty(call: dict[str, Any]) -> bool:
    """A search that succeeded and returned nothing, going by what the tool said."""
    return call.get("tool") in SEARCH_TOOLS and bool(_NO_RESULTS.search(str(call.get("result") or "")[:300]))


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
    return flags, {"tool_calls": len(calls), "tool_failures": len(failed),
                   "searches": len(searches), "searches_empty": len(empty)}
