"""What a run was graded against, so two runs can be told apart from two rulebooks.

A pass rate depends on the cases, the code that scores them and the judge's rubrics, as well
as on the app. The git commit pins all of them only when the tree is clean and somebody reads
the diff. This module records a short fingerprint of each with the run, and `compare` says in
words what changed between two runs before anyone reads the difference in pass rate.

- **cases**: one hash per case, over what is graded and what the agent is given (turns, seed,
  fixtures, faults, expectations). Notes for people (`description`, `reference_reply`,
  `allow_do_nothing`, `incident`, `tags`) are left out: editing them changes no result.
- **scoring**: the suite's own settings (rubrics, threshold, budgets, hard gate) and the
  source of `scorers.py`, which holds every code check.
- **rubrics**: one hash per rubric file the suite uses.
- **tools**: one hash per tool of each chat engine, over the description and argument schema
  the model is given (`llm/tool_contracts.py`). This is the app, not the rulebook: a reworded
  tool does not make two runs incomparable, it is a likely cause of the difference between
  them, so `compare` names the tools and leaves `comparable` alone.

What it does not cover: the rest of the app's prompts and code (the git commit is the record
of those), the judge model behind an alias, and anything the provider changes underneath.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

from agent_system.adapters.outbound.llm import prompt_contracts, tool_contracts
from agent_system.evals.schema import Suite

NOTES_ONLY = {"description", "reference_reply", "allow_do_nothing", "incident", "tags"}
_RUBRICS_DIR = Path(__file__).parent / "rubrics"
_SCORERS = Path(__file__).parent / "scorers.py"


def _digest(value: Any) -> str:
    text = value if isinstance(value, str) else json.dumps(value, sort_keys=True, default=str)
    return hashlib.sha256(text.encode()).hexdigest()[:12]


def case_hash(case: Any) -> str:
    return _digest(case.model_dump(exclude=NOTES_ONLY))


def fingerprint(suite: Suite) -> dict[str, Any]:
    """Stored in the run's config under `fingerprint`."""
    cases = suite.research_cases if suite.kind == "research" else suite.cases
    rubric_names = sorted(set(suite.rubrics) | {r for c in suite.cases for r in (c.rubrics or [])})
    rubrics = {}
    for name in rubric_names:
        path = _RUBRICS_DIR / f"{name}.md"
        rubrics[name] = _digest(path.read_text()) if path.exists() else None
    settings = {"rubrics": suite.rubrics, "pass_threshold": suite.pass_threshold,
                "max_llm_calls": suite.max_llm_calls, "must_pass_all": suite.must_pass_all}
    return {
        "cases": {c.id: case_hash(c) for c in cases},
        "scoring": _digest({"settings": settings, "scorers": _SCORERS.read_text()}),
        "rubrics": rubrics,
        "tools": tool_contracts.contracts(),
        "prompts": prompt_contracts.contracts(),
    }


def case_history(runs: list[dict[str, Any]], min_runs: int = 3) -> dict[str, Any]:
    """Which cases have stopped telling us anything, over stored runs of one suite.

    Each run is `{"attempts": {case_id: [bool, ...]}, "fingerprint": {...} | None}`, newest first.
    A case is counted only over the newest runs in which its content hash is unchanged (and over
    every run when hashes are missing), so an edited case starts a fresh history.

    `always_pass` after `min_runs` runs means the case is a regression check now: worth keeping
    for that, not evidence that the app is getting better. `always_fail` means a known failure
    nobody has fixed, or a broken case.
    """
    seen: dict[str, list[bool]] = {}
    counted: dict[str, int] = {}
    current: dict[str, str | None] = {}
    closed: set[str] = set()
    for run in runs:
        hashes = ((run.get("fingerprint") or {}).get("cases")) or {}
        for case_id, results in (run.get("attempts") or {}).items():
            if case_id in closed:
                continue
            digest = hashes.get(case_id)
            if case_id not in current:
                current[case_id] = digest
            elif digest != current[case_id]:
                closed.add(case_id)  # the case was different before this point
                continue
            seen.setdefault(case_id, []).extend(bool(x) for x in results)
            counted[case_id] = counted.get(case_id, 0) + 1
    enough = {c for c, n in counted.items() if n >= min_runs}
    return {
        "runs": len(runs), "min_runs": min_runs,
        "always_pass": sorted(c for c in enough if all(seen[c])),
        "always_fail": sorted(c for c in enough if not any(seen[c])),
        "mixed": sorted(c for c in enough if any(seen[c]) and not all(seen[c])),
        "too_few_runs": sorted(c for c in counted if c not in enough),
        "runs_counted": dict(sorted(counted.items())),
    }


def compare(a: dict[str, Any] | None, b: dict[str, Any] | None, shared_cases: list[str] | None = None) -> dict[str, Any]:
    """What differs between the rulebooks of baseline `a` and run `b`.

    `comparable` is False when a shared case, the scoring or a rubric changed, and None when
    either run predates fingerprints (unknown, which is not the same as unchanged).
    """
    if not a or not b:
        return {"comparable": None, "known": False, "changed_cases": [], "scoring_changed": None,
                "changed_rubrics": [], "changed_tools": None, "changed_prompts": None,
                "note": "At least one of these runs was recorded before fingerprints, so it is not known "
                        "whether the cases or the scoring changed between them."}
    ca, cb = a.get("cases") or {}, b.get("cases") or {}
    shared = sorted(set(ca) & set(cb)) if shared_cases is None else sorted(set(shared_cases) & set(ca) & set(cb))
    changed = [cid for cid in shared if ca[cid] != cb[cid]]
    ra, rb = a.get("rubrics") or {}, b.get("rubrics") or {}
    rubrics = sorted(name for name in set(ra) | set(rb) if ra.get(name) != rb.get(name))
    scoring = a.get("scoring") != b.get("scoring")
    parts = []
    if changed:
        parts.append(f"{len(changed)} shared case{'s' if len(changed) != 1 else ''} changed ({', '.join(changed[:8])}"
                     f"{', ...' if len(changed) > 8 else ''})")
    if scoring:
        parts.append("the scoring code or the suite's settings changed")
    if rubrics:
        parts.append(f"rubric{'s' if len(rubrics) != 1 else ''} changed ({', '.join(rubrics)})")
    note = ("Same cases, scoring and rubrics in both runs." if not parts else
            "Not a like-for-like comparison: " + "; ".join(parts) + ". A difference in pass rate may come "
            "from the rulebook and not from the app.")
    # Tool wording is part of the app under test, so it never makes the comparison unfair. It is
    # reported because it is the first place to look when the pass rate moved. None = a run from
    # before tools were fingerprinted, which is unknown and not "unchanged".
    tools = None
    if "tools" in a and "tools" in b:
        diff = tool_contracts.changed(a["tools"], b["tools"])
        tools = sorted(diff["reworded"] + diff["added"] + diff["removed"])
        if tools:
            note += (f" The model was told something different about {len(tools)} tool{'s' if len(tools) != 1 else ''} "
                     f"({', '.join(tools[:8])}{', ...' if len(tools) > 8 else ''}); that is a change to the app and a "
                     "likely cause of any difference.")
    # System prompts are the app under test in the same way, and are reported the same way.
    prompts = None
    if "prompts" in a and "prompts" in b:
        diff = prompt_contracts.changed(a["prompts"], b["prompts"])
        prompts = sorted(diff["reworded"] + diff["added"] + diff["removed"])
        if prompts:
            note += (f" {len(prompts)} system prompt{'s' if len(prompts) != 1 else ''} differed "
                     f"({', '.join(prompts[:8])}{', ...' if len(prompts) > 8 else ''}); that is a change to the app "
                     "and a likely cause of any difference.")
    return {"comparable": not parts, "known": True, "changed_cases": changed, "scoring_changed": scoring,
            "changed_rubrics": rubrics, "changed_tools": tools, "changed_prompts": prompts, "note": note}
