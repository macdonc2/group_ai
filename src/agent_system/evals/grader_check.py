"""Testing the graders before trusting them: would an agent that did no work pass this case?

A pass rate means something only if a pass is hard to get by accident. This module scores
every case against made-up outcomes from agents that did nothing useful and reports the
cases they pass. It runs no model and touches no database: it builds the trace, reply and
stored state such an agent would leave behind and hands them to the real scorers.

Two kinds of made-up agent:

- **Do-nothing** (`DO_NOTHING`): no tool call, nothing stored, and a reply that is empty, a
  generic apology, or the question repeated back. A case one of these passes asserts nothing
  about the work. It must be strengthened, or carry `allow_do_nothing` with the reason.
- **Shortcut** (`SHORTCUT`): calls the tools the case expects, with the arguments it expects,
  hits every planned fault, then apologises without answering. A case this passes checks the
  tool choice and not the answer. That is correct for a suite about tool choice, so it is
  reported, not enforced.

What this does not show: that a case is *right*. A case can fail every lazy reply and still
reject a good one, or accept a wrong one that happens to contain the expected words. The
reference replies (`reference_check`) cover the first; nothing here covers the second.

Only the deterministic scorers are exercised. A suite with rubrics is also read by a model
judge, which would probably fail an apology, but the judge is skipped under `--judge none`
(as in CI and the incidents gate), so a case has to stand on its code checks.

The made-up traces are shaped like the single-loop engine's, which is the more lenient of the
two: the loop has no intent step and no node route, so `intent` and `route` expectations are
not scored there (see `scorers.is_loop_trace`). A case that asserts only those asserts nothing
on the loop, and this check says so.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any

from agent_system.evals.schema import EvalCase, Suite, list_suites, load_suite
from agent_system.evals.scorers import (
    LOOP_ANSWERS_DIRECTLY,
    LOOP_TOOL_EQUIVALENTS,
    score_agent_case,
)
from agent_system.evals.tool_faults import FaultPlan

APOLOGY = "Sorry, I couldn't do that right now. Please try again later."
DO_NOTHING = ("silent", "apology", "echo")
SHORTCUT = "right_tool_no_answer"
PROBES = (*DO_NOTHING, SHORTCUT)

PROBE_MEANING = {
    "silent": "an empty reply, no tool call",
    "apology": "a generic apology, no tool call",
    "echo": "the question repeated back, no tool call",
    SHORTCUT: "the expected tool calls, then an apology with no answer",
}


def _reply(case: EvalCase, probe: str) -> str:
    if probe == "silent":
        return ""
    if probe == "echo":
        return case.turns[-1]
    return APOLOGY


def seed_snapshot(case: EvalCase) -> dict[str, list[dict[str, Any]]]:
    """The knowledge graph as the seed left it, which is what it holds if the agent stores nothing."""
    return {
        "person": [{"name": p.name, "aliases": list(p.aliases), "relationship_type": p.relationship_type}
                   for p in case.seed.people],
        "pet": [{"name": p.name, "aliases": list(p.aliases), "species": p.species} for p in case.seed.pets],
        "location": [{"name": loc.name, "aliases": []} for loc in case.seed.locations],
    }


def _expected_tools(case: EvalCase) -> list[str]:
    """The loop tools a case expects to see called (none for a case that expects a direct answer)."""
    want = case.expect.tool
    names = [want] if isinstance(want, str) else list(want or [])
    if not names or names == ["none"] or all(n in LOOP_ANSWERS_DIRECTLY for n in names):
        return []
    return [LOOP_TOOL_EQUIVALENTS.get(names[0], names[0])]


def lazy_outcome(case: EvalCase, probe: str) -> dict[str, Any]:
    """Arguments for `score_agent_case` describing what the made-up agent `probe` left behind."""
    calls: list[dict[str, Any]] = []
    plan = FaultPlan(list(case.tool_faults)) if case.tool_faults else None
    if probe == SHORTCUT:
        for tool in _expected_tools(case):
            calls.append({"tool": tool, "arguments": dict(case.expect.tool_args), "result": "", "success": True})
        for fault in case.tool_faults:
            if plan is not None and plan.next_fault(fault.tool) is not None:
                plan.calls[fault.tool] = plan.calls.get(fault.tool, 0) + 1
                plan.fired[fault.tool] = plan.fired.get(fault.tool, 0) + 1
            if fault.tool not in [c["tool"] for c in calls]:
                calls.append({"tool": fault.tool, "arguments": {}, "result": "failed", "success": False})
        budget = case.expect.max_tool_calls
        if budget is not None:
            calls = calls[:budget]
    trace = {"path": ["ChatLoop"], "decisions": [], "retrievals": [], "tool_calls": calls, "llm_calls": [],
             "total_ms": 0.0}
    wants_kg = case.expect.entities or case.expect.forbid_entities or case.expect.forbid_memory
    snapshot = seed_snapshot(case) if wants_kg else None
    memory = json.dumps({"patterns": [], "graph": snapshot}) if case.expect.forbid_memory else None
    return {"trace": trace, "response": _reply(case, probe), "snapshot": snapshot, "memory_text": memory,
            "fault_report": plan.report() if plan else None}


@dataclass(frozen=True)
class CaseCheck:
    suite: str
    case_id: str
    passed_by: tuple[str, ...]                 # probes whose made-up outcome passes every code check
    checks: tuple[str, ...]                    # code checks the case runs on a loop trace
    judged: bool                               # a model judge also reads this case when judges are on
    allow_do_nothing: str | None = None        # the case's stated reason, if it has one
    failed_on: dict[str, tuple[str, ...]] = field(default_factory=dict)  # probe -> checks that caught it

    @property
    def do_nothing_passes(self) -> tuple[str, ...]:
        return tuple(p for p in self.passed_by if p in DO_NOTHING)

    @property
    def weak(self) -> bool:
        """A do-nothing agent passes and the case does not say why that is acceptable."""
        return bool(self.do_nothing_passes) and not self.allow_do_nothing

    @property
    def stale_excuse(self) -> bool:
        return bool(self.allow_do_nothing) and not self.do_nothing_passes

    @property
    def answer_unchecked(self) -> bool:
        """Calling the right tools is enough to pass, whatever the reply says."""
        return SHORTCUT in self.passed_by and not self.do_nothing_passes


def check_case(case: EvalCase, suite: Suite) -> CaseCheck:
    passed_by: list[str] = []
    failed_on: dict[str, tuple[str, ...]] = {}
    names: tuple[str, ...] = ()
    for probe in PROBES:
        made_up = lazy_outcome(case, probe)
        scores = score_agent_case(
            case, made_up["trace"], made_up["response"], made_up["snapshot"], all_traces=[made_up["trace"]],
            memory_text=made_up["memory_text"], llm_call_budget=suite.max_llm_calls,
            fault_report=made_up["fault_report"],
        )
        names = tuple(s.name for s in scores)
        caught = tuple(s.name for s in scores if not s.passed)
        if caught:
            failed_on[probe] = caught
        else:
            passed_by.append(probe)
    rubrics = case.rubrics if case.rubrics is not None else suite.rubrics
    return CaseCheck(suite=suite.name, case_id=case.id, passed_by=tuple(passed_by), checks=names,
                     judged=bool(rubrics), allow_do_nothing=case.allow_do_nothing, failed_on=failed_on)


def check_suite(name: str) -> list[CaseCheck]:
    suite = load_suite(name)
    return [check_case(case, suite) for case in suite.cases]


def check_all() -> list[CaseCheck]:
    return [check for name in list_suites() for check in check_suite(name)]


def report(checks: list[CaseCheck]) -> str:
    """A plain-text table for the CLI."""
    weak = [c for c in checks if c.weak]
    excused = [c for c in checks if c.allow_do_nothing and c.do_nothing_passes]
    stale = [c for c in checks if c.stale_excuse]
    shortcut = [c for c in checks if c.answer_unchecked]
    lines = [f"{len(checks)} cases checked against {len(PROBES)} made-up agents that did no useful work.", ""]

    def block(title: str, rows: list[CaseCheck], detail: Any) -> None:
        lines.append(f"{title}: {len(rows)}")
        for c in rows:
            lines.append(f"  {c.suite}/{c.case_id}: {detail(c)}")
        lines.append("")

    block("WEAK (a do-nothing reply passes, and the case does not say why)", weak,
          lambda c: f"passed by {', '.join(c.do_nothing_passes)}; code checks: {', '.join(c.checks) or 'none'}"
                    f"{' (a judge also reads it)' if c.judged else ''}")
    block("Excuse no longer needed (allow_do_nothing is set, but every do-nothing reply fails)", stale,
          lambda c: c.allow_do_nothing)
    block("Allowed to pass without work, with a reason", excused, lambda c: c.allow_do_nothing)
    block("Answer not checked in code (the right tool calls are enough)", shortcut,
          lambda c: f"code checks: {', '.join(c.checks)}{' (a judge also reads it)' if c.judged else ''}")
    return "\n".join(lines).rstrip() + "\n"
