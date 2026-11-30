"""Does a web search query contain only what the model was given?

A failure mode found by reading real conversations (2026-11): asked "how many calories in a
small apple?", the agent searched for "USDA small raw apple with skin 149 g 77 calories". The
answer was in the query. The search then confirms what the model already believed, a stale
belief is never corrected, and the reply looks sourced when it is not. Likewise a phone number
or a business name from the model's memory typed into the query.

The check: every *specific* in a `web_search` query must come from something the model was
given in the conversation. "Given" means the person's messages, earlier replies, results of
earlier tool calls in the turn, retrieved memories, and the prompt text recorded for the turn.
A follow-up search that uses an address found by the first search is therefore fine.

Two kinds of specific, with different reliability:

- **Numbers** (two or more digits: an amount, a street number, a phone number). A number the
  model was not given is an answer, or a guess at one. Few false alarms. This is the check.
- **Names** (capitalised words). Reported as suspects only. Capitalisation is a weak signal
  for a proper noun, a city or a source name is often a fair addition, and a model that writes
  the name in lower case is missed.

It is plain string matching, with the limits that implies: a recorded tool result is cut at a
few thousand characters, so a number found beyond the cut looks ungrounded; and a specific
that is correct is flagged the same as one that is wrong, because the failure is where it
came from and not whether it is true.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime
from typing import Any

SEARCH_TOOLS = frozenset({"web_search"})
_NUMBER = re.compile(r"\d[\d,.:/-]*\d|\d")
_NAME = re.compile(r"\b[A-Z][A-Za-z]+(?:['’]s)?\b")
_DIGITS = re.compile(r"\D+")
# Capitalised words that are not names of anything: they open a query or are ordinary vocabulary.
_NOT_NAMES = frozenset(  # noqa: SIM905 - a word list reads better as words
    ["a", "an", "the", "what", "when", "where", "who", "why", "how", "is", "are", "do", "does", "can", "best", "top", "near", "me", "my", "in", "on", "at", "of", "for", "to", "and", "or", "with", "january", "february", "march", "april", "may", "june", "july", "august", "september", "october", "november", "december", "monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday", "today", "tonight", "tomorrow"])


def _digits(text: str) -> str:
    return _DIGITS.sub("", text)


def _plain(text: Any) -> str:
    return " ".join(str(text or "").lower().replace("’", "'").split())


def numbers_in(query: str) -> list[str]:
    """Runs of two or more digits in the query, punctuation removed: '555 371 1400' gives three."""
    found = []
    for match in _NUMBER.finditer(query):
        digits = _digits(match.group(0))
        if len(digits) >= 2 and digits not in found:
            found.append(digits)
    return found


def names_in(query: str) -> list[str]:
    found = []
    for match in _NAME.finditer(query):
        word = match.group(0)
        bare = re.sub(r"['’]s$", "", word).lower()
        if len(bare) >= 3 and bare not in _NOT_NAMES and word not in found:
            found.append(word)
    return found


def ungrounded(query: str, given: str, today: datetime | None = None) -> dict[str, list[str]]:
    """The numbers and names in `query` that do not appear anywhere in `given`."""
    given_plain, given_digits = _plain(given), _digits(given)
    years = {str(today.year + d) for d in (-1, 0, 1)} if today else set()
    numbers = [n for n in numbers_in(query) if n not in given_digits and n not in years]
    names = []
    for word in names_in(query):
        bare = re.sub(r"['’]s$", "", word).lower()
        # the person may have written "kolaches" or "rivas" for a query's "Kolache" or "Riva's"
        if bare not in given_plain and bare.rstrip("s") not in given_plain:
            names.append(word)
    return {"numbers": numbers, "names": names}


@dataclass(frozen=True)
class Finding:
    turn: int                      # 0-based index into the conversation's turns
    query: str
    numbers: tuple[str, ...]       # ungrounded numbers: the check
    names: tuple[str, ...]         # ungrounded capitalised words: suspects only

    @property
    def failed(self) -> bool:
        return bool(self.numbers)


def _given_before_turn(turns: list[dict[str, Any]], index: int) -> list[str]:
    parts: list[str] = []
    for turn in turns[:index]:
        parts += [str(turn.get("user") or ""), str(turn.get("response") or "")]
        for call in (turn.get("trace") or {}).get("tool_calls") or []:
            parts.append(str(call.get("result") or ""))
    return parts


def check_turns(turns: list[dict[str, Any]]) -> list[Finding]:
    """One finding per search query that carries an ungrounded number or name.

    Each turn is `{"user": str, "response": str | None, "trace": dict | None}`, in order.
    """
    findings: list[Finding] = []
    for index, turn in enumerate(turns):
        trace = turn.get("trace") or {}
        calls = trace.get("tool_calls") or []
        if not any(c.get("tool") in SEARCH_TOOLS for c in calls):
            continue
        given = _given_before_turn(turns, index) + [str(turn.get("user") or trace.get("user_input") or "")]
        for retrieval in trace.get("retrievals") or []:
            given += [str(h.get("content") or "") + " " + str(h.get("name") or "") for h in retrieval.get("hits") or []]
        given += [str(c.get("input_preview") or "") for c in trace.get("llm_calls") or []]
        started = trace.get("started_at")
        today = datetime.fromtimestamp(started) if isinstance(started, (int, float)) else None
        for call in calls:
            if call.get("tool") in SEARCH_TOOLS:
                query = str((call.get("arguments") or {}).get("query") or "")
                found = ungrounded(query, "\n".join(given), today)
                if found["numbers"] or found["names"]:
                    findings.append(Finding(index, query, tuple(found["numbers"]), tuple(found["names"])))
            given.append(str(call.get("result") or ""))  # later calls in the turn may build on this one
    return findings


def agreement(units: list[dict[str, Any]], mode: str, *, by: str = "numbers") -> dict[str, Any]:
    """How the check lines up with a person's labels.

    Each unit is `{"turns": [...], "failure_modes": [...], "passed": bool | None}`. A unit is
    flagged when any of its search queries has an ungrounded number (`by="numbers"`) or an
    ungrounded number or name (`by="either"`). Units with no search at all are left out: the
    check has nothing to say about them.
    """
    caught = missed = false_alarm = clean = 0
    for unit in units:
        turns = unit.get("turns") or []
        if not any(c.get("tool") in SEARCH_TOOLS for t in turns for c in (t.get("trace") or {}).get("tool_calls") or []):
            continue
        findings = check_turns(turns)
        flagged = any(f.numbers or (by == "either" and f.names) for f in findings)
        labelled = mode in (unit.get("failure_modes") or [])
        caught += flagged and labelled
        missed += (not flagged) and labelled
        false_alarm += flagged and not labelled
        clean += (not flagged) and not labelled
    return {"units_with_a_search": caught + missed + false_alarm + clean, "labelled": caught + missed,
            "caught": caught, "missed": missed, "false_alarms": false_alarm, "correctly_clean": clean}
