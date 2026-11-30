"""Testing the graders from the other side: does a good reply pass?

`grader_check` asks whether a lazy reply fails. This asks whether a correct one passes. Each
case that checks the reply's wording carries a `reference_reply`: a short answer written by a
person, in ordinary phrasing, that should be accepted. If the case's text checks reject it,
the check is too strict (it wants "1024" and a correct answer wrote "1,024").

Only the checks that read the reply are run (`replied` and the mention checks). Tool calls,
retrieval, stored state and timing depend on a real run and are not faked here.

What this does not show: that the live model phrases its answer the way the reference does.
A reference is one acceptable wording, written by the same person who wrote the check, so it
catches a check that is plainly too narrow and nothing subtler. The measured answer to "is
this check too strict" is the false-failure rate from labelled real runs (`calibration.py`).
"""

from __future__ import annotations

from dataclasses import dataclass

from agent_system.evals.schema import EvalCase, list_suites, load_suite
from agent_system.evals.scorers import score_mentions, score_replied


def checks_wording(case: EvalCase) -> bool:
    """Whether the case requires particular words in the reply (so a reference can test it)."""
    return bool(case.expect.must_mention or case.expect.must_mention_any)


@dataclass(frozen=True)
class ReferenceCheck:
    suite: str
    case_id: str
    has_reference: bool
    rejected_by: tuple[str, ...] = ()      # text checks that fail the reference reply
    detail: tuple[str, ...] = ()           # what each of those wanted

    @property
    def missing(self) -> bool:
        return not self.has_reference

    @property
    def too_strict(self) -> bool:
        return bool(self.rejected_by)


def check_case(case: EvalCase, suite_name: str) -> ReferenceCheck:
    if not case.reference_reply:
        return ReferenceCheck(suite_name, case.id, has_reference=False)
    failed = [s for s in (score_replied(case.reference_reply), *score_mentions(case, case.reference_reply))
              if not s.passed]
    return ReferenceCheck(suite_name, case.id, has_reference=True, rejected_by=tuple(s.name for s in failed),
                          detail=tuple(f"{s.name}: {s.detail}" for s in failed))


def check_all() -> list[ReferenceCheck]:
    """One result per case that checks wording, plus any other case that carries a reference."""
    out = []
    for name in list_suites():
        for case in load_suite(name).cases:
            if checks_wording(case) or case.reference_reply:
                out.append(check_case(case, name))
    return out


def report(checks: list[ReferenceCheck]) -> str:
    strict = [c for c in checks if c.too_strict]
    missing = [c for c in checks if c.missing]
    lines = [f"{len(checks)} cases check the reply's wording; {len(checks) - len(missing)} have a reference reply.", "",
             f"TOO STRICT (the reference reply is rejected): {len(strict)}"]
    for c in strict:
        lines.append(f"  {c.suite}/{c.case_id}: " + "; ".join(c.detail))
    lines += ["", f"No reference reply: {len(missing)}"]
    lines += [f"  {c.suite}/{c.case_id}" for c in missing]
    return "\n".join(lines).rstrip() + "\n"
