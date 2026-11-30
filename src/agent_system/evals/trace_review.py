"""Error analysis on real traffic: a person reads traces, writes what went wrong, and names it.

This is the step that comes before writing an evaluator. The suites in `datasets/` say what
the app *should* do; reading traces says what it *does* get wrong, and how often. The loop is:

1. Read a trace and write a free-text note (no categories yet).
2. Give each failure a short name, a "failure mode". Reuse a name when the same thing recurs.
3. Rename and merge names as the picture gets clearer (`rename_mode`).
4. Stop when new traces stop producing new names (`summarise` reports that).

The counts per failure mode are then the priority list for evaluators and fixes.

**The unit of review is the conversation, not the turn.** A follow-up cannot be judged without
what came before it, and some failures exist only across turns (it forgot what was said two
turns ago, it contradicted itself). So a chat, a group chat or a day of journal messages is
read whole, judged pass or fail once, and the first turn that went wrong is marked: that turn
is the one worth freezing as a regression case. A recipe pitch or a graph question is a
one-shot request with no conversation around it, so there the unit is the single turn.

Everything here is plain code over the reviews a person saved; no model reads the traces.
A review is one person's judgement of one trace, and the counts describe the traces that
person chose to read, not all traffic: a queue read newest-first over-represents recent bugs.
"""

from __future__ import annotations

import hashlib
from collections import Counter
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Literal

MAX_MODE_CHARS = 60
MAX_MODES_PER_REVIEW = 8
MAX_NOTE_CHARS = 4000
# Reviews in a row with no new failure mode before the list is treated as settled. A rule of
# thumb, not a statistic: it says the reader stopped being surprised, not that nothing is left.
SETTLED_AFTER = 20


# Features whose turns share one conversation id only as a storage bucket ("recipes",
# "graph-explorer"); each turn there is a separate request and is reviewed alone.
SINGLE_TURN_SOURCES = frozenset({"recipes", "graph"})


@dataclass(frozen=True)
class Unit:
    """What one review covers: a whole conversation, or one stand-alone turn."""

    kind: Literal["conversation", "turn"]
    source: str = ""
    conversation_id: str = ""
    trace_id: str = ""

    @property
    def id(self) -> str:
        return f"t:{self.trace_id}" if self.kind == "turn" else f"c:{self.source}:{self.conversation_id}"


def unit_for(source: str, conversation_id: str, trace_id: str) -> Unit:
    """The unit a traced turn belongs to."""
    if source in SINGLE_TURN_SOURCES:
        return Unit("turn", source=source, conversation_id=conversation_id, trace_id=trace_id)
    return Unit("conversation", source=source, conversation_id=conversation_id)


def parse_unit(unit_id: str) -> Unit | None:
    """The unit named by an id from `Unit.id`, or None if it is not one. A conversation id may
    itself contain colons ("journal:2026-11-30"), so only the first two are separators."""
    kind, _, rest = unit_id.partition(":")
    if kind == "t" and rest:
        return Unit("turn", trace_id=rest)
    source, _, conversation_id = rest.partition(":")
    if kind == "c" and source and conversation_id and source not in SINGLE_TURN_SOURCES:
        return Unit("conversation", source=source, conversation_id=conversation_id)
    return None


def merge_turn_reviews(reviews: Sequence[dict[str, Any]], traced_turns: int | None = None) -> dict[str, Any]:
    """One conversation review from reviews made turn by turn (the first version of this screen
    reviewed single turns). `reviews` are in turn order, each `{trace_id, passed, note, failure_modes}`;
    `traced_turns` is how many turns of the conversation could have been reviewed.

    - Any failed turn fails the conversation, and the earliest one is marked. One bad turn is
      enough, however many turns were read.
    - With no failure, it passes only if every traced turn was reviewed and at least one was
      passed. A conversation read in part carries its notes over with **no verdict**: the turns
      nobody read could hold a failure, and "passed" would claim they do not. The note says how
      many turns were read, and the conversation shows as note-only until it is read whole.
    - Notes are kept in order and failure modes are pooled.
    """
    failed = [r for r in reviews if r.get("passed") is False]
    partial = traced_turns is not None and len(reviews) < traced_turns
    passed: bool | None = None
    if failed:
        passed = False
    elif not partial and any(r.get("passed") is True for r in reviews):
        passed = True
    notes = [str(r.get("note") or "").strip() for r in reviews]
    if partial and not failed:
        notes.insert(0, f"Carried over from single-turn reviews of {len(reviews)} of {traced_turns} turns, none "
                        "failed. No verdict yet: read the whole conversation.")
    return {
        "passed": passed,
        "note": "\n\n".join(n for n in notes if n)[:MAX_NOTE_CHARS],
        "failure_modes": [] if passed is True else normalise_modes(
            m for r in reviews for m in (r.get("failure_modes") or []))[:MAX_MODES_PER_REVIEW],
        "first_bad_trace_id": failed[0]["trace_id"] if failed else None,
    }


def normalise_mode(name: str) -> str:
    """One spelling per failure mode: lower case, single spaces, no surrounding punctuation."""
    return " ".join(str(name).lower().split()).strip(" .,;:")[:MAX_MODE_CHARS].strip()


def normalise_modes(names: Iterable[str]) -> list[str]:
    """Normalised, de-duplicated, in the order given."""
    seen: list[str] = []
    for name in names:
        mode = normalise_mode(name)
        if mode and mode not in seen:
            seen.append(mode)
    return seen


def rename_mode(modes: Sequence[str], old: str, new: str) -> list[str]:
    """`modes` with `old` replaced by `new`. Renaming onto an existing name merges the two."""
    old, new = normalise_mode(old), normalise_mode(new)
    return normalise_modes(new if mode == old else mode for mode in modes)


def shuffled(ids: Iterable[str]) -> list[str]:
    """`ids` in an order unrelated to time, and the same order on every call.

    Sorting by a hash of the id gives a fixed pseudo-random order, so a reader working through
    the queue samples across the whole window, and a page reload does not reshuffle it.
    """
    return sorted(ids, key=lambda value: hashlib.sha256(value.encode()).hexdigest())


@dataclass(frozen=True)
class Review:
    """What `summarise` needs from one saved review."""

    passed: bool | None
    modes: tuple[str, ...]
    at: datetime
    source: str = "chat"


def summarise(reviews: Sequence[Review], traces_by_source: dict[str, int] | None = None) -> dict[str, Any]:
    """Counts for the review screen: verdicts, failure modes by frequency, and whether the
    list of failure modes has stopped growing."""
    ordered = sorted(reviews, key=lambda r: r.at)
    failed = [r for r in ordered if r.passed is False]
    counts: Counter[str] = Counter(mode for r in ordered for mode in r.modes)
    by_source: dict[str, Counter[str]] = {}
    for r in ordered:
        for mode in r.modes:
            by_source.setdefault(mode, Counter())[r.source] += 1

    seen: set[str] = set()
    since_new = 0
    for r in ordered:
        fresh = [mode for mode in r.modes if mode not in seen]
        seen.update(fresh)
        since_new = 0 if fresh else since_new + 1

    reviewed_by_source = Counter(r.source for r in ordered)
    sources = sorted(set(reviewed_by_source) | set(traces_by_source or {}))
    return {
        "reviewed": len(ordered),
        "passed": sum(1 for r in ordered if r.passed is True),
        "failed": len(failed),
        "undecided": sum(1 for r in ordered if r.passed is None),
        "failed_without_mode": sum(1 for r in failed if not r.modes),
        "modes": [
            {"mode": mode, "count": n, "share_of_failed": round(n / len(failed), 3) if failed else None,
             "sources": dict(by_source[mode])}
            for mode, n in sorted(counts.items(), key=lambda item: (-item[1], item[0]))
        ],
        "reviews_since_new_mode": since_new,
        "settled_after": SETTLED_AFTER,
        "settled": bool(counts) and since_new >= SETTLED_AFTER,
        "sources": [{"source": s, "traces": (traces_by_source or {}).get(s, 0), "reviewed": reviewed_by_source.get(s, 0)}
                    for s in sources],
    }
