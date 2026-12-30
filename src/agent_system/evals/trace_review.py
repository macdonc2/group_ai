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
from dataclasses import dataclass, field
from datetime import datetime
from functools import lru_cache
from pathlib import Path
from typing import Any, Literal

MAX_MODE_CHARS = 60
MAX_MODES_PER_REVIEW = 8
MAX_NOTE_CHARS = 4000
# Reviews in a row with no new failure mode before the list is treated as settled. A rule of
# thumb, not a statistic: it says the reader stopped being surprised, not that nothing is left.
SETTLED_AFTER = 20


# A tag says something about a reviewed conversation that is not a failure mode. Each goes
# with one verdict (see review_rubrics.yaml): a conversation that recovered after one
# correction passed; one that failed because of an outage failed.
REVIEW_TAGS: dict[str, bool] = {"needed_correction": True, "not_the_model": False}

# Why a multi-turn conversation failed, once the first bad turn is known. `single_turn` means
# the turn would have failed with no history at all, so it is not a multi-turn problem.
FAILURE_KINDS = ("single_turn", "anchoring", "truncation", "instruction_drift", "memory_across_sessions", "unknown")
DECIDED_BY = ("reading", "replay")

# Conversation lengths that rates are reported for, in turns. Models get worse as a
# conversation gets longer, so one pooled rate hides where the failures are.
LENGTH_BUCKETS: tuple[tuple[str, int, int | None], ...] = (("1", 1, 1), ("2-4", 2, 4), ("5-9", 5, 9), ("10+", 10, None))
MIN_FOR_RATE = 5  # judged conversations in a bucket before a rate is shown for it


# Features whose turns share one conversation id only as a storage bucket ("recipes",
# "graph-explorer", "news"); each turn there is a separate request and is reviewed alone.
SINGLE_TURN_SOURCES = frozenset({"recipes", "graph", "news"})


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


@lru_cache(maxsize=1)
def load_rubrics() -> dict[str, Any]:
    """The written rules a reviewer applies: the session rule, the tags, and one rubric per
    failure-mode criterion (review_rubrics.yaml). Kept in the repository so every change is a
    reviewed commit with a reason."""
    import yaml

    return yaml.safe_load((Path(__file__).parent / "review_rubrics.yaml").read_text(encoding="utf-8"))


def criterion_names() -> tuple[str, ...]:
    return tuple(c["name"] for c in load_rubrics().get("criteria") or [])


def clean_tags(passed: bool | None, tags: Iterable[str] | None) -> list[str]:
    """The known tags that fit the verdict, in a fixed order. A tag that goes with the other
    verdict is dropped, as the first bad turn is when a conversation stops being a failure."""
    wanted = {str(t).strip().lower() for t in tags or []}
    return [tag for tag, verdict in REVIEW_TAGS.items() if tag in wanted and passed is verdict]


def reconcile_criteria(passed: bool | None, failure_modes: Sequence[str], criteria: dict[str, str] | None,
                       stored: dict[str, str] | None = None, known: Sequence[str] | None = None,
                       was_failed: bool = True) -> tuple[list[str], dict[str, str]]:
    """Failure-mode chips and per-criterion verdicts made to agree.

    A criterion is a failure mode that has a written rubric. Its verdict is separate from the
    conversation's: a conversation can pass while a criterion on it fails (a right answer by a
    poor route). The chips stay what they were, the names of what went wrong in a conversation
    that did not pass, so:

    - on a failed conversation, a failed criterion has its chip (while there is room under
      the cap on chips) and a chip for a criterion always means that criterion failed;
    - on a passing conversation there are no chips, and failed criteria live only here;
    - with no verdict yet, a chip still means its criterion failed, but a failed criterion
      adds no chip: chips name what went wrong in a conversation judged to have failed.

    `criteria` is what the caller sent. `None` means the caller does not know about criteria
    (the list views save without them): the stored verdicts are kept. Where the review was
    already failed (`was_failed`), the chips win, so a chip removed elsewhere takes its failed
    verdict with it. Where it was not, it had no chips to remove, so every stored fail is
    kept and gets its chip now.
    """
    names = tuple(known) if known is not None else criterion_names()
    modes = list(failure_modes)
    sent = criteria is not None
    verdicts = {name: verdict for name, verdict in (criteria if sent else stored or {}).items()
                if name in names and verdict in ("pass", "fail")}
    if passed is True:
        return [], verdicts
    if not sent and was_failed and passed is False:  # chips win
        verdicts = {name: verdict for name, verdict in verdicts.items() if verdict == "pass" or name in modes}
    for name in names:
        if name in modes:
            verdicts[name] = "fail"
        elif passed is False and verdicts.get(name) == "fail" and len(modes) < MAX_MODES_PER_REVIEW:
            modes.append(name)
    return modes, verdicts


def clean_diagnosis(passed: bool | None, turns: int, first_bad_trace_id: str | None, cannot_tell: bool = False,
                    kind: str | None = None, decided_by: str = "reading") -> dict[str, Any] | None:
    """The drill-down on a failed conversation of more than one turn, or None when there is
    nothing to record. Marking a turn and saying "cannot tell" exclude each other; the turn
    wins. A one-turn conversation needs no drill-down: there is no earlier turn to blame."""
    if passed is not False or turns < 2:
        return None
    kind = kind if kind in FAILURE_KINDS else None
    cannot_tell = bool(cannot_tell) and not first_bad_trace_id
    if not cannot_tell and kind is None:
        return None
    return {"cannot_tell": cannot_tell, "kind": kind, "decided_by": decided_by if decided_by in DECIDED_BY else "reading"}


def length_bucket(turns: int) -> str:
    for label, low, high in LENGTH_BUCKETS:
        if turns >= low and (high is None or turns <= high):
            return label
    return LENGTH_BUCKETS[0][0]


@dataclass(frozen=True)
class Review:
    """What `summarise` needs from one saved review."""

    passed: bool | None
    modes: tuple[str, ...]
    at: datetime
    source: str = "chat"
    turns: int = 1                                  # traced turns in the unit
    tags: tuple[str, ...] = ()
    criteria: dict[str, str] = field(default_factory=dict)   # criterion -> "pass" | "fail"
    first_bad_marked: bool = False
    cannot_tell: bool = False
    kind: str | None = None                         # one of FAILURE_KINDS


def _by_length(reviews: Sequence[Review]) -> list[dict[str, Any]]:
    """Verdicts per length bucket, with a 95% interval on the pass rate of the judged ones."""
    from agent_system.evals.stats import wilson

    rows = []
    for label, _, _ in LENGTH_BUCKETS:
        mine = [r for r in reviews if length_bucket(r.turns) == label]
        passed = sum(1 for r in mine if r.passed is True)
        failed = sum(1 for r in mine if r.passed is False)
        judged = passed + failed
        interval = wilson(passed, judged) if judged >= MIN_FOR_RATE else None
        rows.append({
            "turns": label, "reviewed": len(mine), "passed": passed, "failed": failed,
            "undecided": len(mine) - judged, "too_few": judged < MIN_FOR_RATE,
            "pass_rate": round(passed / judged, 3) if judged >= MIN_FOR_RATE else None,
            "low": round(interval[0], 3) if interval else None, "high": round(interval[1], 3) if interval else None,
        })
    return rows


def _drilldown(reviews: Sequence[Review]) -> dict[str, Any]:
    """How far the failed multi-turn conversations have been diagnosed."""
    failed = [r for r in reviews if r.passed is False and r.turns > 1]
    kinds = Counter(r.kind for r in failed if r.kind)
    return {
        "failed_multi_turn": len(failed),
        "first_bad_marked": sum(1 for r in failed if r.first_bad_marked),
        "cannot_tell": sum(1 for r in failed if r.cannot_tell and not r.first_bad_marked),
        "missing_first_bad": sum(1 for r in failed if not r.first_bad_marked and not r.cannot_tell),
        "missing_kind": sum(1 for r in failed if not r.kind),
        "kinds": {kind: kinds[kind] for kind in FAILURE_KINDS if kinds[kind]},
    }


def _criteria_counts(reviews: Sequence[Review], names: Sequence[str]) -> list[dict[str, Any]]:
    """Per criterion: how many reviews carry an explicit verdict on it. These are the labels a
    judge for that criterion will later be tuned and tested on, so both classes are counted."""
    rows = []
    for name in names:
        verdicts = [(r.criteria.get(name), r.passed) for r in reviews if r.criteria.get(name)]
        rows.append({
            "criterion": name, "checked": len(verdicts),
            "passed": sum(1 for verdict, _ in verdicts if verdict == "pass"),
            "failed": sum(1 for verdict, _ in verdicts if verdict == "fail"),
            "failed_on_passing": sum(1 for verdict, passed in verdicts if verdict == "fail" and passed is True),
        })
    return rows


def summarise(reviews: Sequence[Review], traces_by_source: dict[str, int] | None = None,
              criteria: Sequence[str] | None = None) -> dict[str, Any]:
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
        "tags": {tag: sum(1 for r in ordered if tag in r.tags) for tag in REVIEW_TAGS},
        "criteria": _criteria_counts(ordered, criteria if criteria is not None else criterion_names()),
        "by_length": _by_length(ordered),
        "drilldown": _drilldown(ordered),
    }


# -- from a failed conversation to a draft regression case ------------------------------------

PRIVACY_WARNING = ("This is your real conversation, and the repository is public. Rewrite the request, "
                   "replace names and private details, and swap real businesses for made-up ones before committing.")


def _slug(text: str, limit: int = 48) -> str:
    words = "".join(ch.lower() if ch.isalnum() else " " for ch in text).split()
    return "_".join(words)[:limit].strip("_") or "case"


def draft_case(turns: Sequence[dict[str, Any]], *, note: str = "", failure_modes: Sequence[str] = (),
               first_bad_trace_id: str | None = None, ungrounded_search: bool = False) -> dict[str, Any]:
    """A starting point for an eval case, from a conversation a person marked as failed.

    The turns run up to and including the first one that went wrong, since the turns before it
    are the context that produced the failure and the ones after it are not needed to repeat
    it. What code can read off the trace is filled in (the tools that ran, the engine, whether a
    search query carried a number the model was not given). What only the reader knows is left
    as a `todo`: the check that says what "wrong" was. Nothing is saved anywhere; the caller
    shows it to the person, who rewrites it before it goes in a suite.
    """
    upto = len(turns)
    if first_bad_trace_id:
        upto = next((i + 1 for i, t in enumerate(turns) if t.get("trace_id") == first_bad_trace_id), upto)
    kept = list(turns[:upto])
    bad = kept[-1] if kept else {}
    trace = bad.get("trace") or {}
    tools = [c.get("tool") for c in trace.get("tool_calls") or [] if c.get("tool")]
    expect: dict[str, Any] = {}
    todo = ["Write the check that says what was wrong: must_mention / must_mention_any for words a right "
            "answer contains and the question does not, must_not_mention for what it must not say."]
    if tools:
        expect["tool"] = sorted(set(tools))
        todo.append(f"`tool` lists what ran in the failed turn ({', '.join(sorted(set(tools)))}). Keep only the "
                    "tool a correct turn must call, or name the one that was missing.")
    else:
        todo.append("No tool ran in the failed turn. If one should have, set `tool` to it.")
    if ungrounded_search:
        expect["search_grounded"] = True
    if any(c.get("tool") in ("web_search", "read_webpage") for c in trace.get("tool_calls") or []):
        todo.append("Add a `web_fixture` with a made-up page, so the case never reaches the live web and the "
                    "right answer exists only in that page.")
    case: dict[str, Any] = {
        "id": _slug(str(bad.get("user") or "")),
        "description": " ".join(note.split())[:300],
        "tags": list(failure_modes),
        "turns": [str(t.get("user") or "") for t in kept],
        "expect": expect,
    }
    if "ChatLoop" in (trace.get("path") or []):
        case["engines"] = ["loop"]
    return {"case": case, "todo": todo, "warning": PRIVACY_WARNING, "turns_kept": len(kept), "turns_total": len(turns)}
