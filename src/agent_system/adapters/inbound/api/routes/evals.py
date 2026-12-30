"""Evals API (superusers only): suites, runs, case results, run comparison,
FSM topology and real-conversation traces for the predicate-tree viewer."""

from __future__ import annotations

import asyncio
import logging
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any, Literal

from fastapi import APIRouter, HTTPException, Query, status
from pydantic import BaseModel, Field, model_validator
from sqlalchemy import desc, func, select
from sqlalchemy.exc import IntegrityError

from agent_system.adapters.inbound.api.auth import RequireSuperuser
from agent_system.adapters.inbound.api.dependencies import ContainerDep, SessionDep
from agent_system.adapters.outbound.persistence import (
    ConversationReviewModel,
    EvalCaseResultModel,
    EvalHumanLabelModel,
    EvalRunModel,
    FailureModeModel,
    ReviewDiagnosisModel,
    ReviewMarkModel,
    ReviewNoteEmbeddingModel,
    TraceReviewModel,
    TurnCheckModel,
    TurnTraceModel,
)

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/evals", tags=["evals"])

# Background eval tasks started from the API, by run id (in-process, like Deep Research).
_tasks: dict[str, asyncio.Task] = {}


class RunCreate(BaseModel):
    """Either a dataset `suite`, or `conversation_ids` (the caller's own real conversations)."""

    suite: str | None = None
    conversation_ids: list[str] | None = Field(default=None, max_length=50)
    rubrics: list[str] | None = None
    judge: str = Field(default="openai", pattern="^(openai|jev|both|none)$")
    repeats: int = Field(default=1, ge=1, le=5)
    concurrency: int = Field(default=2, ge=1, le=8)
    case_ids: list[str] | None = None


def _run_item(r: EvalRunModel, done: int | None = None) -> dict[str, Any]:
    s = r.summary or {}
    return {
        "id": r.id, "suite": r.suite, "status": r.status, "judge": r.judge, "git_sha": r.git_sha,
        "started_at": r.started_at.isoformat() if r.started_at else None,
        "completed_at": r.completed_at.isoformat() if r.completed_at else None,
        "pass_rate": s.get("pass_rate"), "cases": s.get("cases"), "passed": s.get("passed"),
        "pass_rate_interval": s.get("pass_rate_interval"),
        "cost_usd": (s.get("cost") or {}).get("system_usd"),
        "p50_ms": (s.get("latency") or {}).get("turn_p50_ms"),
        "total": (r.config or {}).get("total"), "done": done,
        "live": r.id in _tasks and not _tasks[r.id].done(),
    }


def _judge_means(judgements: dict[str, Any]) -> dict[str, float | None]:
    out = {}
    for jname, rubrics in (judgements or {}).items():
        if jname.startswith("_"):
            continue
        means = [r.get("mean") for r in rubrics.values() if isinstance(r, dict) and r.get("mean") is not None]
        out[jname] = round(sum(means) / len(means), 3) if means else None
    return out


@router.get("/suites")
async def list_suites(_: RequireSuperuser) -> list[dict[str, Any]]:
    from agent_system.evals.schema import list_suites as names
    from agent_system.evals.schema import load_suite

    out = []
    for name in names():
        s = load_suite(name)
        cases = s.research_cases if s.kind == "research" else s.cases
        out.append({"name": name, "kind": s.kind, "description": s.description, "rubrics": s.rubrics,
                    "claim": s.claim, "does_not_show": s.does_not_show,
                    "cases": [c.id for c in cases]})
    return out


@router.get("/rubrics/{name}")
async def get_rubric(name: str, _: RequireSuperuser) -> dict[str, Any]:
    from agent_system.evals.judges import list_rubrics, load_rubric

    if name not in list_rubrics():
        raise HTTPException(status_code=404, detail="Unknown rubric")
    r = load_rubric(name)
    return {"name": r.name, "title": r.title, "dimensions": r.dimensions}


@router.get("/runs")
async def list_runs(_: RequireSuperuser, session: SessionDep, suite: str | None = None, limit: int = 50) -> list[dict[str, Any]]:
    stmt = select(EvalRunModel).order_by(desc(EvalRunModel.started_at)).limit(min(limit, 200))
    if suite:
        stmt = stmt.where(EvalRunModel.suite == suite)
    runs = list((await session.execute(stmt)).scalars())
    counts = dict((await session.execute(
        select(EvalCaseResultModel.run_id, func.count()).where(
            EvalCaseResultModel.run_id.in_([r.id for r in runs])
        ).group_by(EvalCaseResultModel.run_id)
    )).all()) if runs else {}
    return [_run_item(r, counts.get(r.id, 0)) for r in runs]


@router.post("/runs", status_code=status.HTTP_202_ACCEPTED)
async def start_run(payload: RunCreate, token: RequireSuperuser) -> dict[str, Any]:
    from agent_system.adapters.inbound.api.dependencies import get_database
    from agent_system.evals.judges import list_rubrics
    from agent_system.evals.runner import run_conversations, run_suite
    from agent_system.evals.schema import list_suites as names

    if payload.conversation_ids:
        bad = [r for r in payload.rubrics or [] if r not in list_rubrics()]
        if bad:
            raise HTTPException(status_code=400, detail=f"Unknown rubrics: {bad}")
        suite_name, total = "conversations", len(payload.conversation_ids)
    elif payload.suite in names():
        suite_name, total = payload.suite, None
    else:
        raise HTTPException(status_code=404, detail=f"Unknown suite '{payload.suite}'")
    run_id = str(uuid.uuid4())

    # Create the row now so the tab can open the run the moment this returns.
    async with get_database().session() as s:
        s.add(EvalRunModel(id=run_id, suite=suite_name, judge=payload.judge, status="running",
                           config={"origin": "api", "total": total}))
        await s.commit()

    async def _go() -> None:
        try:
            if payload.conversation_ids:
                await run_conversations(payload.conversation_ids, token.user_id, judge=payload.judge,
                                        rubrics=payload.rubrics, run_id=run_id, origin="api")
            else:
                await run_suite(payload.suite, judge=payload.judge, repeats=payload.repeats,
                                concurrency=payload.concurrency, case_ids=payload.case_ids, run_id=run_id,
                                origin="api", preflight=True)
        except Exception as exc:  # noqa: BLE001 - surfaced on the run row
            logger.exception("eval run %s failed", run_id)
            async with get_database().session() as s:
                run = await s.get(EvalRunModel, run_id)
                if run is not None and run.status == "running":
                    run.status, run.error = "failed", f"{type(exc).__name__}: {exc}"[:2000]
                    await s.commit()
        finally:
            _tasks.pop(run_id, None)

    # An eval run is many agent turns. They are scored here, and sending them to LangSmith
    # would use up its monthly trace allowance, so the task starts unmarked.
    from agent_system.adapters.outbound.telemetry.otel import mark_for_langsmith

    mark_for_langsmith(False)
    _tasks[run_id] = asyncio.create_task(_go(), name=f"eval-{run_id}")
    return {"id": run_id, "status": "running"}


@router.get("/runs/{run_id}")
async def get_run(run_id: str, _: RequireSuperuser, session: SessionDep) -> dict[str, Any]:
    run = await session.get(EvalRunModel, run_id)
    if not run:
        raise HTTPException(status_code=404, detail="Run not found")
    done = (await session.execute(
        select(func.count()).where(EvalCaseResultModel.run_id == run_id)
    )).scalar_one()
    return {**_run_item(run, done), "config": run.config, "summary": run.summary,
            "failure_analysis_md": run.failure_analysis_md, "error": run.error}


@router.get("/runs/{run_id}/cases")
async def list_case_results(run_id: str, _: RequireSuperuser, session: SessionDep) -> list[dict[str, Any]]:
    rows = (await session.execute(
        select(EvalCaseResultModel).where(EvalCaseResultModel.run_id == run_id)
        .order_by(EvalCaseResultModel.case_id, EvalCaseResultModel.repeat)
    )).scalars()
    return [{
        "id": r.id, "case_id": r.case_id, "repeat": r.repeat, "passed": r.passed, "failure_tags": r.failure_tags,
        "description": (r.case or {}).get("description") or "",
        "user": (r.turns[-1]["user"] if r.turns else (r.case or {}).get("question")),
        "scores": {k: {"score": v["score"], "passed": v["passed"]} for k, v in (r.scores or {}).items()},
        "judge_means": _judge_means(r.judgements),
        "total_ms": r.total_ms, "cost_usd": r.cost_usd, "error": r.error,
    } for r in rows]


@router.get("/cases/{result_id}")
async def get_case_result(result_id: str, _: RequireSuperuser, session: SessionDep) -> dict[str, Any]:
    r = await session.get(EvalCaseResultModel, result_id)
    if not r:
        raise HTTPException(status_code=404, detail="Case result not found")
    judgements = {k: v for k, v in (r.judgements or {}).items() if not k.startswith("_")}
    return {
        "id": r.id, "run_id": r.run_id, "case_id": r.case_id, "repeat": r.repeat, "passed": r.passed,
        "failure_tags": r.failure_tags, "case": r.case, "scores": r.scores, "judgements": judgements,
        "entity_snapshot": (r.judgements or {}).get("_snapshot"), "turns": r.turns,
        "total_ms": r.total_ms, "cost_usd": r.cost_usd, "judge_cost_usd": r.judge_cost_usd, "error": r.error,
        "labels": await _labels(session, [r.id]),
    }


async def _labels(session: Any, result_ids: list[str]) -> dict[str, dict[str, Any]]:
    """Human labels for one result as {rubric: {passed, note}}."""
    rows = (await session.execute(
        select(EvalHumanLabelModel).where(EvalHumanLabelModel.result_id.in_(result_ids))
    )).scalars()
    return {row.rubric: {"passed": row.passed, "note": row.note} for row in rows}


class LabelIn(BaseModel):
    """`passed: null` removes the label."""

    passed: bool | None
    note: str = Field(default="", max_length=2000)


@router.put("/cases/{result_id}/labels/{rubric}")
async def set_label(result_id: str, rubric: str, payload: LabelIn, token: RequireSuperuser,
                    session: SessionDep) -> dict[str, Any]:
    """Record a person's pass/fail on a case result: per rubric, or "overall" for the whole case."""
    from agent_system.evals.calibration import OVERALL
    from agent_system.evals.judges import list_rubrics

    if rubric != OVERALL and rubric not in list_rubrics():
        raise HTTPException(status_code=400, detail=f"Unknown rubric '{rubric}'")
    if not await session.get(EvalCaseResultModel, result_id):
        raise HTTPException(status_code=404, detail="Case result not found")
    row = (await session.execute(
        select(EvalHumanLabelModel).where(EvalHumanLabelModel.result_id == result_id,
                                          EvalHumanLabelModel.rubric == rubric)
    )).scalar_one_or_none()
    if payload.passed is None:
        if row is not None:
            await session.delete(row)
    elif row is None:
        session.add(EvalHumanLabelModel(id=str(uuid.uuid4()), result_id=result_id, rubric=rubric,
                                        passed=payload.passed, note=payload.note, user_id=token.user_id))
    else:
        row.passed, row.note, row.user_id = payload.passed, payload.note, token.user_id
    await session.commit()
    return {"labels": await _labels(session, [result_id])}


@router.get("/calibration")
async def calibration(_: RequireSuperuser, session: SessionDep, suite: str | None = None) -> dict[str, Any]:
    """How often each grader agrees with the human labels, across every labelled case result."""
    from agent_system.evals.calibration import MIN_LABELS, MIN_PER_CLASS, calibrate, rows_for_result
    from agent_system.evals.schema import list_suites as names
    from agent_system.evals.schema import load_suite

    query = (select(EvalHumanLabelModel, EvalCaseResultModel, EvalRunModel.suite)
             .join(EvalCaseResultModel, EvalCaseResultModel.id == EvalHumanLabelModel.result_id)
             .join(EvalRunModel, EvalRunModel.id == EvalCaseResultModel.run_id))
    if suite:
        query = query.where(EvalRunModel.suite == suite)
    by_result: dict[str, dict[str, Any]] = {}
    for label, result, suite_name in (await session.execute(query)).all():
        entry = by_result.setdefault(result.id, {
            "result": {"id": result.id, "run_id": result.run_id, "case_id": result.case_id,
                       "passed": result.passed, "judgements": result.judgements},
            "suite": suite_name, "labels": {}})
        entry["labels"][label.rubric] = {"passed": label.passed, "note": label.note}
    thresholds = {n: load_suite(n).pass_threshold for n in names()}
    rows = [row for e in by_result.values()
            for row in rows_for_result(e["result"], e["labels"], thresholds.get(e["suite"], 3.5))]
    return {"labelled_results": len(by_result), "labels": sum(len(e["labels"]) for e in by_result.values()),
            "min_labels": MIN_LABELS, "min_per_class": MIN_PER_CLASS, "graders": calibrate(rows)}


@router.get("/history")
async def suite_case_history(suite: str, _: RequireSuperuser, session: SessionDep,
                             last: int = Query(10, ge=1, le=50), min_runs: int = Query(3, ge=1, le=20)) -> dict[str, Any]:
    """Cases that always pass or always fail over the suite's newest complete runs."""
    from agent_system.evals.__main__ import suite_history

    return await suite_history(session, suite, last, min_runs)


@router.get("/compare")
async def compare_runs(a: str, b: str, _: RequireSuperuser, session: SessionDep) -> dict[str, Any]:
    ra, rb = await session.get(EvalRunModel, a), await session.get(EvalRunModel, b)
    if not ra or not rb:
        raise HTTPException(status_code=404, detail="Run not found")

    def flat(summary: dict[str, Any]) -> dict[str, float | None]:
        out: dict[str, float | None] = {"pass_rate": summary.get("pass_rate")}
        out.update({f"det.{k}": v for k, v in (summary.get("deterministic") or {}).items()})
        for j, dims in (summary.get("judge") or {}).items():
            out.update({f"{j}.{k}": v for k, v in dims.items()})
        lat, cost = summary.get("latency") or {}, summary.get("cost") or {}
        out.update({"latency.p50_ms": lat.get("turn_p50_ms"), "latency.p95_ms": lat.get("turn_p95_ms"),
                    "cost.per_case_usd": cost.get("per_case_usd")})
        return out

    fa, fb = flat(ra.summary or {}), flat(rb.summary or {})
    rows = []
    for key in sorted(set(fa) | set(fb)):
        va, vb = fa.get(key), fb.get(key)
        rows.append({"metric": key, "a": va, "b": vb,
                     "delta": round(vb - va, 4) if isinstance(va, (int, float)) and isinstance(vb, (int, float)) else None})

    from agent_system.evals import stats

    async def attempts(run_id: str) -> dict[str, list[bool]]:
        res = (await session.execute(select(EvalCaseResultModel.case_id, EvalCaseResultModel.passed)
                                     .where(EvalCaseResultModel.run_id == run_id))).all()
        return stats.group_by_case({"case_id": cid, "passed": ok} for cid, ok in res)

    from agent_system.evals import provenance

    pa, pb = await attempts(a), await attempts(b)
    oa, ob = {k: all(v) for k, v in pa.items()}, {k: all(v) for k, v in pb.items()}
    return {
        "a": _run_item(ra), "b": _run_item(rb), "metrics": rows,
        # the two runs share their cases, so the test is paired: see evals/stats.py
        "paired": stats.paired_comparison(pa, pb),
        # whether the two runs were graded against the same cases, scoring and rubrics
        "provenance": provenance.compare((ra.config or {}).get("fingerprint"), (rb.config or {}).get("fingerprint")),
        "regressions": sorted(k for k in oa if oa[k] and ob.get(k) is False),
        "fixes": sorted(k for k in oa if not oa[k] and ob.get(k) is True),
    }


@router.get("/graph")
async def fsm_graph(_: RequireSuperuser) -> dict[str, Any]:
    from agent_system.adapters.outbound.fsm.workflow import workflow_topology

    return workflow_topology()


@router.get("/conversations")
async def traced_conversations(token: RequireSuperuser, session: SessionDep, limit: int = Query(100, le=300)) -> list[dict[str, Any]]:
    """The caller's own recent conversations, with how many turns carry a trace."""
    from agent_system.evals.conversations import list_user_conversations

    return await list_user_conversations(session, token.user_id, limit=limit)


@router.get("/traces/conversation/{conversation_id}")
async def conversation_traces(conversation_id: str, token: RequireSuperuser, session: SessionDep) -> list[dict[str, Any]]:
    """Turns of one of the caller's conversations; `trace` is null for turns from before tracing."""
    from agent_system.evals.conversations import load_conversation

    loaded = await load_conversation(session, conversation_id, token.user_id)
    if loaded is None:
        raise HTTPException(status_code=404, detail="Conversation not found")
    return [{"user": t["user"], "response": t["response"], "trace": t["trace"], "created_at": t["at"]}
            for t in loaded[1]]


@router.get("/traces/{trace_id}")
async def get_trace(trace_id: str, token: RequireSuperuser, session: SessionDep) -> dict[str, Any]:
    t = await session.get(TurnTraceModel, trace_id)
    if not t or t.user_id != token.user_id:
        raise HTTPException(status_code=404, detail="Trace not found")
    return {"id": t.id, "conversation_id": t.conversation_id, "trace": t.trace}


# ---------------------------------------------------------------------------
# Trace review: a person reads their own real conversations and names what went
# wrong (evals/trace_review.py). Own data only; no model is involved.
#
# A review covers a *unit*: a whole conversation (chat, group chat, a day of journal
# messages) or, for one-shot features, a single turn. Unit ids come from `Unit.id`.
# ---------------------------------------------------------------------------


class DiagnosisIn(BaseModel):
    """The drill-down on a failed multi-turn conversation (see `trace_review.clean_diagnosis`)."""

    cannot_tell: bool = False  # the reader could not say which turn went wrong first
    kind: Literal["single_turn", "anchoring", "truncation", "instruction_drift", "memory_across_sessions",
                  "unknown"] | None = None
    decided_by: Literal["reading", "replay"] = "reading"


class ReviewIn(BaseModel):
    """`passed: null` with no note, failure modes, tags or criteria removes the review.

    `tags`, `criteria` and `diagnosis` left out (null) mean "leave what is stored": the list
    views save a verdict and a note without knowing about them.
    """

    passed: bool | None = None
    note: str = Field(default="", max_length=4000)
    failure_modes: list[str] = Field(default_factory=list, max_length=8)
    first_bad_trace_id: str | None = Field(default=None, max_length=36)  # the first turn that went wrong
    tags: list[str] | None = Field(default=None, max_length=4)
    criteria: dict[str, Literal["pass", "fail"]] | None = Field(default=None, max_length=32)
    diagnosis: DiagnosisIn | None = None

    @model_validator(mode="after")
    def _consistent(self) -> ReviewIn:
        from agent_system.evals.trace_review import REVIEW_TAGS, normalise_modes

        unknown = sorted({str(t).strip().lower() for t in self.tags or []} - set(REVIEW_TAGS))
        if unknown:
            raise ValueError(f"unknown tag: {', '.join(unknown)}")
        self.note = self.note.strip()
        self.failure_modes = normalise_modes(self.failure_modes)
        if self.passed is True and self.failure_modes:
            raise ValueError("a conversation marked as passing cannot carry failure modes")
        if self.passed is not False:
            self.first_bad_trace_id = None  # only a failed conversation has a turn that went wrong
        return self

    @property
    def empty(self) -> bool:
        return (self.passed is None and not self.note and not self.failure_modes
                and not self.tags and not self.criteria)


class ModeRename(BaseModel):
    old: str = Field(min_length=1, max_length=60)
    new: str = Field(min_length=1, max_length=60)


def _criteria_of(row: Any, mark: Any) -> dict[str, str]:
    """The per-criterion verdicts as they stand now. The failure-mode chips can change without
    the stored verdicts (a mode renamed or removed from the summary), so the two are
    reconciled on every read, chips winning."""
    from agent_system.evals.trace_review import reconcile_criteria

    return reconcile_criteria(row.passed, list(row.failure_modes or []), None,
                              stored=dict(mark.criteria or {}) if mark is not None else {})[1]


def _review_out(row: Any, mark: Any = None, diagnosis: Any = None) -> dict[str, Any] | None:
    if row is None:
        return None
    from agent_system.evals.trace_review import clean_tags

    return {"passed": row.passed, "note": row.note, "failure_modes": list(row.failure_modes or []),
            "first_bad_trace_id": getattr(row, "first_bad_trace_id", None),
            "tags": clean_tags(row.passed, mark.tags if mark is not None else []),
            "criteria": _criteria_of(row, mark),
            "diagnosis": ({"cannot_tell": bool(diagnosis.cannot_tell), "kind": diagnosis.kind,
                           "decided_by": diagnosis.decided_by}
                          if diagnosis is not None and row.passed is False else None),
            "updated_at": row.updated_at.isoformat() if row.updated_at else None}


async def _review_extras(session: Any, user_id: str, unit_id: str | None = None) -> tuple[dict[str, Any], dict[str, Any]]:
    """The caller's tags and criterion verdicts, and their drill-downs, each keyed by unit id."""
    marks = select(ReviewMarkModel).where(ReviewMarkModel.user_id == user_id)
    diagnoses = select(ReviewDiagnosisModel).where(ReviewDiagnosisModel.user_id == user_id)
    if unit_id is not None:
        marks = marks.where(ReviewMarkModel.unit_id == unit_id)
        diagnoses = diagnoses.where(ReviewDiagnosisModel.unit_id == unit_id)
    return ({m.unit_id: m for m in (await session.execute(marks)).scalars()},
            {d.unit_id: d for d in (await session.execute(diagnoses)).scalars()})


async def _reviewed_conversations(session: Any, user_id: str) -> set[tuple[str, str]]:
    return {(r.source, r.conversation_id) for r in (await session.execute(
        select(ConversationReviewModel).where(ConversationReviewModel.user_id == user_id))).scalars()}


async def _carry_over_turn_reviews(session: Any, user_id: str) -> int:
    """Turn the caller's reviews of single turns inside conversations into conversation reviews.

    The first version of this screen reviewed one turn at a time. Those reviews are merged per
    conversation (`merge_turn_reviews`) and removed, unless the conversation already has a
    review, in which case the turn reviews are left alone. A conversation read only in part
    and never failed comes over without a verdict. Safe to run on every request.
    """
    from agent_system.evals.trace_review import SINGLE_TURN_SOURCES, merge_turn_reviews

    rows = (await session.execute(
        select(TraceReviewModel, TurnTraceModel)
        .join(TurnTraceModel, TurnTraceModel.id == TraceReviewModel.trace_id)
        .where(TraceReviewModel.user_id == user_id, TurnTraceModel.source.not_in(SINGLE_TURN_SOURCES))
        .order_by(TurnTraceModel.created_at)
    )).all()
    if not rows:
        return 0
    have = await _reviewed_conversations(session, user_id)
    # how many turns of each conversation could have been reviewed, to tell a full read from a partial one
    traced = {(source, conversation_id): n for source, conversation_id, n in (await session.execute(
        select(TurnTraceModel.source, TurnTraceModel.conversation_id, func.count())
        .where(TurnTraceModel.user_id == user_id).group_by(TurnTraceModel.source, TurnTraceModel.conversation_id)
    )).all()}
    grouped: dict[tuple[str, str], list[tuple[Any, Any]]] = {}
    for review, trace in rows:
        grouped.setdefault((trace.source, trace.conversation_id), []).append((review, trace))
    moved = 0
    for (source, conversation_id), pairs in grouped.items():
        if (source, conversation_id) in have:
            continue
        merged = merge_turn_reviews([{"trace_id": t.id, "passed": r.passed, "note": r.note,
                                      "failure_modes": r.failure_modes} for r, t in pairs],
                                    traced_turns=traced.get((source, conversation_id)))
        session.add(ConversationReviewModel(
            id=str(uuid.uuid4()), user_id=user_id, source=source, conversation_id=conversation_id,
            created_at=min(r.created_at for r, _ in pairs), **merged))
        for review, _ in pairs:
            await session.delete(review)
        moved += 1
    if moved:
        try:
            await session.commit()
        except IntegrityError:
            # The screen asks for the queue and the summary at once, so two requests can do this
            # carry-over together. The loser finds the conversation reviews already there: the
            # other request did the same work on the same rows, so undo this copy and carry on.
            await session.rollback()
            return 0
    return moved


async def _reviews_by_unit(session: Any, user_id: str) -> dict[str, Any]:
    """The caller's saved reviews, keyed by unit id."""
    from agent_system.evals.trace_review import Unit

    out: dict[str, Any] = {}
    for row in (await session.execute(
            select(ConversationReviewModel).where(ConversationReviewModel.user_id == user_id))).scalars():
        out[Unit("conversation", source=row.source, conversation_id=row.conversation_id).id] = row
    for row in (await session.execute(select(TraceReviewModel).where(TraceReviewModel.user_id == user_id))).scalars():
        out.setdefault(Unit("turn", trace_id=row.trace_id).id, row)
    return out


@router.get("/review/queue")
async def review_queue(
    token: RequireSuperuser,
    session: SessionDep,
    show: Literal["unreviewed", "reviewed", "failed", "all"] = "unreviewed",
    source: str | None = Query(None, max_length=16),
    mode: str | None = Query(None, max_length=60, description="Only reviews carrying this failure mode"),
    order: Literal["recent", "random", "flagged"] = "random",
    since_days: int = Query(30, ge=1, le=365),
    limit: int = Query(100, ge=1, le=200),
) -> dict[str, Any]:
    """The caller's own conversations (and stand-alone turns) to read, with any saved review.

    A conversation is listed when one of its turns falls in the window. `order=random` is a
    fixed shuffle (see `trace_review.shuffled`), so reading from the top samples the whole
    window instead of the newest conversations. `order=flagged` puts the conversations a code
    check flagged (`turn_checks`) first and the rest after, each group in that same shuffle:
    the flagged ones are the likeliest failures, and the shuffled rest is still a fair sample
    of what the checks cannot see.
    """
    from agent_system.evals.search_grounding import check_turns
    from agent_system.evals.trace_review import normalise_mode, shuffled, unit_for

    await _carry_over_turn_reviews(session, token.user_id)
    stmt = (select(TurnTraceModel.id, TurnTraceModel.source, TurnTraceModel.conversation_id, TurnTraceModel.user_input,
                   TurnTraceModel.cost_usd, TurnTraceModel.created_at)
            .where(TurnTraceModel.user_id == token.user_id,
                   TurnTraceModel.created_at >= datetime.utcnow() - timedelta(days=since_days))
            .order_by(TurnTraceModel.created_at).limit(5000))
    if source:
        stmt = stmt.where(TurnTraceModel.source == source)
    units: dict[str, dict[str, Any]] = {}
    for row in (await session.execute(stmt)).all():
        unit = unit_for(row.source, row.conversation_id, row.id)
        entry = units.setdefault(unit.id, {
            "id": unit.id, "kind": unit.kind, "source": row.source, "title": (row.user_input or "")[:300],
            "turns": 0, "cost_usd": 0.0, "trace_ids": [], "last_at": row.created_at})
        entry["turns"] += 1
        entry["cost_usd"] += row.cost_usd or 0.0
        entry["trace_ids"].append(row.id)
        entry["last_at"] = max(entry["last_at"], row.created_at)
    reviews = await _reviews_by_unit(session, token.user_id)
    marks, diagnoses = await _review_extras(session, token.user_id)
    wanted_mode = normalise_mode(mode) if mode else None
    all_ids = [tid for u in units.values() for tid in u["trace_ids"]]
    stored_flags: dict[str, list[str]] = {}
    for start in range(0, len(all_ids), 500):
        stored_flags.update((tid, list(flags or [])) for tid, flags in (await session.execute(
            select(TurnCheckModel.trace_id, TurnCheckModel.flags)
            .where(TurnCheckModel.trace_id.in_(all_ids[start:start + 500])))).all())
    for u in units.values():
        u["flags"] = sorted({f for tid in u["trace_ids"] for f in stored_flags.get(tid, [])})

    def keep(unit_id: str) -> bool:
        review = reviews.get(unit_id)
        if wanted_mode and (review is None or wanted_mode not in (review.failure_modes or [])):
            return False
        if show == "unreviewed":
            return review is None
        if show == "reviewed":
            return review is not None
        if show == "failed":
            return review is not None and review.passed is False
        return True

    kept = [u for u in units.values() if keep(u["id"])]
    if order == "random":
        by_id = {u["id"]: u for u in kept}
        kept = [by_id[i] for i in shuffled(by_id)]
    elif order == "flagged":
        by_id = {u["id"]: u for u in kept}
        mixed = [by_id[i] for i in shuffled(by_id)]
        kept = [u for u in mixed if u["flags"]] + [u for u in mixed if not u["flags"]]
    else:
        kept.sort(key=lambda u: u["last_at"], reverse=True)
    page = kept[:limit]
    # Errors and tool calls live in the trace JSON; read it only for the units shown.
    shown_ids = [tid for u in page for tid in u["trace_ids"]]
    details = dict((await session.execute(
        select(TurnTraceModel.id, TurnTraceModel.trace).where(TurnTraceModel.id.in_(shown_ids))
    )).all()) if shown_ids else {}

    def item(u: dict[str, Any]) -> dict[str, Any]:
        traces = [details.get(tid) or {} for tid in u["trace_ids"]]
        errors = [t.get("error") for t in traces if t.get("error")]
        flags = [f for f in check_turns([{"user": t.get("user_input"), "response": t.get("response"), "trace": t}
                                         for t in traces]) if f.failed]
        return {
            "id": u["id"], "kind": u["kind"], "source": u["source"], "title": u["title"], "turns": u["turns"],
            "auto_flags": len(flags),  # search queries carrying a number the model was not given
            "flags": u["flags"],       # what the per-turn code checks stored (evals/turn_checks.py)
            "errors": len(errors), "error": errors[0] if errors else None,
            "tools": sum(len(t.get("tool_calls") or []) for t in traces),
            # enough to read a row without opening it: what was done and what was finally said
            "steps": [{"tool": str(c.get("tool") or "?"), "ok": c.get("success") is not False}
                      for t in traces for c in t.get("tool_calls") or []][:24],
            "answer": str((traces[-1].get("response") if traces else "") or "")[:600],
            "cost_usd": round(u["cost_usd"], 6), "last_at": u["last_at"].isoformat() if u["last_at"] else None,
            "review": _review_out(reviews.get(u["id"]), marks.get(u["id"]), diagnoses.get(u["id"])),
        }

    return {"total": len(kept), "window_units": len(units), "window_turns": sum(u["turns"] for u in units.values()),
            "flagged": sum(1 for u in kept if u["flags"]), "items": [item(u) for u in page]}


@router.get("/review/summary")
async def review_summary(token: RequireSuperuser, session: SessionDep) -> dict[str, Any]:
    """Verdict counts, failure modes by frequency, and whether new ones are still turning up.
    Counts are of units: a twelve-turn conversation counts once."""
    from agent_system.evals.trace_review import (
        SINGLE_TURN_SOURCES,
        Review,
        Unit,
        clean_tags,
        summarise,
        unit_for,
    )

    await _carry_over_turn_reviews(session, token.user_id)
    conversations = (await session.execute(
        select(ConversationReviewModel).where(ConversationReviewModel.user_id == token.user_id))).scalars().all()
    turns = (await session.execute(  # stand-alone turns only: a turn inside a conversation is covered by it
        select(TraceReviewModel, TurnTraceModel.source)
        .join(TurnTraceModel, TurnTraceModel.id == TraceReviewModel.trace_id)
        .where(TraceReviewModel.user_id == token.user_id, TurnTraceModel.source.in_(SINGLE_TURN_SOURCES))
    )).all()
    units_by_source: dict[str, set[str]] = {}
    turns_in: dict[str, int] = {}  # traced turns per unit, for the split by conversation length
    for trace_id, source, conversation_id in (await session.execute(
            select(TurnTraceModel.id, TurnTraceModel.source, TurnTraceModel.conversation_id)
            .where(TurnTraceModel.user_id == token.user_id))).all():
        unit_id = unit_for(source, conversation_id, trace_id).id
        units_by_source.setdefault(source, set()).add(unit_id)
        turns_in[unit_id] = turns_in.get(unit_id, 0) + 1
    marks, diagnoses = await _review_extras(session, token.user_id)

    def review_of(row: Any, source: str, unit_id: str) -> Review:
        mark, diagnosis = marks.get(unit_id), diagnoses.get(unit_id)
        failed = row.passed is False
        return Review(
            passed=row.passed, modes=tuple(row.failure_modes or []), at=row.created_at, source=source,
            # a stored drill-down means the save saw more than one turn, some from before tracing
            turns=max(turns_in.get(unit_id, 1), 2 if unit_id in diagnoses else 1), tags=tuple(clean_tags(row.passed, mark.tags if mark else [])),
            criteria=_criteria_of(row, mark), first_bad_marked=bool(getattr(row, "first_bad_trace_id", None)),
            cannot_tell=bool(diagnosis.cannot_tell) if diagnosis and failed else False,
            kind=diagnosis.kind if diagnosis and failed else None)

    reviews = [review_of(r, r.source, Unit("conversation", source=r.source, conversation_id=r.conversation_id).id)
               for r in conversations]
    reviews += [review_of(r, source, Unit("turn", trace_id=r.trace_id).id) for r, source in turns]
    return summarise(reviews, {source: len(ids) for source, ids in units_by_source.items()})


@router.get("/review/rubrics")
async def review_rubrics(_: RequireSuperuser) -> dict[str, Any]:
    """The written rules a reviewer applies: the session rule, the tags, and a rubric per
    criterion, with the kinds a failed multi-turn conversation can be given."""
    from agent_system.evals.trace_review import FAILURE_KINDS, load_rubrics

    return {**load_rubrics(), "failure_kinds": list(FAILURE_KINDS)}


async def _load_unit(session: Any, unit_id: str, user_id: str) -> tuple[Any, list[dict[str, Any]]] | None:
    """(unit, turns in order) for one of the caller's units, or None when it is not theirs.
    Each turn is `{trace_id, user, response, trace, created_at}`; `trace` is null for a chat
    turn from before tracing, which has its text but nothing to inspect."""
    from agent_system.evals.conversations import load_conversation
    from agent_system.evals.trace_review import Unit, parse_unit

    unit = parse_unit(unit_id)
    if unit is None:
        return None
    if unit.kind == "turn":
        t = await session.get(TurnTraceModel, unit.trace_id)
        if not t or t.user_id != user_id:
            return None
        return Unit("turn", source=t.source, conversation_id=t.conversation_id, trace_id=t.id), [_turn_out(t)]
    traces = (await session.execute(
        select(TurnTraceModel).where(TurnTraceModel.user_id == user_id, TurnTraceModel.source == unit.source,
                                     TurnTraceModel.conversation_id == unit.conversation_id)
        .order_by(TurnTraceModel.created_at)
    )).scalars().all()
    if not traces:
        return None
    if unit.source == "chat":  # the stored messages also hold turns from before tracing
        loaded = await load_conversation(session, unit.conversation_id, user_id)
        if loaded is not None and loaded[1]:
            return unit, [{"trace_id": turn["trace_id"], "user": turn["user"], "response": turn["response"],
                           "trace": turn["trace"], "created_at": turn["at"]} for turn in loaded[1]]
    return unit, [_turn_out(t) for t in traces]


def _turn_out(t: TurnTraceModel) -> dict[str, Any]:
    trace = t.trace or {}
    return {"trace_id": t.id, "user": trace.get("user_input") or t.user_input, "response": trace.get("response") or "",
            "trace": trace, "created_at": t.created_at.isoformat() if t.created_at else None}


async def _review_row(session: Any, unit: Any, user_id: str) -> Any:
    if unit.kind == "turn":
        stmt = select(TraceReviewModel).where(TraceReviewModel.trace_id == unit.trace_id,
                                              TraceReviewModel.user_id == user_id)
    else:
        stmt = select(ConversationReviewModel).where(
            ConversationReviewModel.user_id == user_id, ConversationReviewModel.source == unit.source,
            ConversationReviewModel.conversation_id == unit.conversation_id)
    return (await session.execute(stmt)).scalar_one_or_none()


@router.get("/review/unit")
async def review_unit(token: RequireSuperuser, session: SessionDep, id: str = Query(max_length=120)) -> dict[str, Any]:
    """One conversation (or stand-alone turn) of the caller's, every turn in order, with its review."""
    await _carry_over_turn_reviews(session, token.user_id)
    loaded = await _load_unit(session, id, token.user_id)
    if loaded is None:
        raise HTTPException(status_code=404, detail="Not found")
    unit, turns = loaded
    from agent_system.evals.search_grounding import check_turns

    marks, diagnoses = await _review_extras(session, token.user_id, unit.id)
    return {"id": unit.id, "kind": unit.kind, "source": unit.source, "conversation_id": unit.conversation_id,
            "turns": turns, "review": _review_out(await _review_row(session, unit, token.user_id),
                                                  marks.get(unit.id), diagnoses.get(unit.id)),
            # what the code checks see in this conversation, shown beside the turn they are about
            "checks": [{"check": "search_grounding", "turn": f.turn, "query": f.query, "numbers": list(f.numbers),
                        "names": list(f.names), "failed": f.failed} for f in check_turns(turns)]}


@router.get("/review/unit/case")
async def draft_regression_case(token: RequireSuperuser, session: SessionDep,
                                id: str = Query(max_length=120)) -> dict[str, Any]:
    """A draft eval case from one of the caller's reviewed conversations, as YAML to copy and
    rewrite. Nothing is stored: the repository is public and this is a real conversation."""
    import yaml

    from agent_system.evals.search_grounding import check_turns
    from agent_system.evals.trace_review import draft_case

    loaded = await _load_unit(session, id, token.user_id)
    if loaded is None:
        raise HTTPException(status_code=404, detail="Not found")
    unit, turns = loaded
    review = await _review_row(session, unit, token.user_id)
    first_bad = getattr(review, "first_bad_trace_id", None) if review is not None else None
    draft = draft_case(turns, note=review.note if review is not None else "",
                       failure_modes=list(review.failure_modes or []) if review is not None else [],
                       first_bad_trace_id=first_bad, ungrounded_search=any(f.failed for f in check_turns(turns)))
    text = yaml.safe_dump([draft["case"]], sort_keys=False, allow_unicode=True, width=100)
    return {**draft, "yaml": "".join(f"# TODO: {line}\n" for line in draft["todo"]) + text}


@router.get("/review/checks")
async def review_checks(token: RequireSuperuser, session: SessionDep,
                        mode: str = Query(max_length=60, description="The failure mode to compare the check with")) -> dict[str, Any]:
    """How the search check lines up with the caller's own labels for one failure mode.

    The caller's reviewed units are the answer key. Counts are over units that contain a web
    search; the others are left out because the check has nothing to say about them.
    """
    from agent_system.evals.search_grounding import SEARCH_TOOLS, agreement, check_turns
    from agent_system.evals.trace_review import normalise_mode, unit_for

    await _carry_over_turn_reviews(session, token.user_id)
    wanted = normalise_mode(mode)
    reviews = await _reviews_by_unit(session, token.user_id)
    grouped: dict[str, list[dict[str, Any]]] = {}
    for t in (await session.execute(
            select(TurnTraceModel).where(TurnTraceModel.user_id == token.user_id)
            .order_by(TurnTraceModel.created_at).limit(5000))).scalars():
        unit_id = unit_for(t.source, t.conversation_id, t.id).id
        if unit_id in reviews:
            trace = t.trace or {}
            grouped.setdefault(unit_id, []).append({"user": trace.get("user_input") or t.user_input,
                                                    "response": trace.get("response"), "trace": trace})
    units, rows = [], []
    for unit_id, turns in grouped.items():
        review = reviews[unit_id]
        if review.passed is None:
            continue  # no verdict: not part of the answer key
        modes = list(review.failure_modes or [])
        units.append({"turns": turns, "failure_modes": modes, "passed": review.passed})
        if any(c.get("tool") in SEARCH_TOOLS for turn in turns for c in turn["trace"].get("tool_calls") or []):
            flagged = any(f.failed for f in check_turns(turns))
            labelled = wanted in modes
            if flagged or labelled:
                rows.append({"id": unit_id, "flagged": flagged, "labelled": labelled, "passed": review.passed})
    return {"check": "search_grounding", "mode": wanted, **agreement(units, wanted), "units": rows,
            "note": ("Measured on the same conversations the check was designed from, so it flatters the check. "
                     "The number that counts is how it does on conversations reviewed after today.")}


@router.put("/review/unit")
async def save_review(payload: ReviewIn, token: RequireSuperuser, session: SessionDep,
                      id: str = Query(max_length=120)) -> dict[str, Any]:
    """Save, replace or (when everything is empty) remove the caller's review of one of their units."""
    loaded = await _load_unit(session, id, token.user_id)
    if loaded is None:
        raise HTTPException(status_code=404, detail="Not found")
    unit, turns = loaded
    if payload.first_bad_trace_id and payload.first_bad_trace_id not in {t["trace_id"] for t in turns}:
        raise HTTPException(status_code=422, detail="That turn is not part of this conversation")
    from agent_system.evals.trace_review import clean_diagnosis, clean_tags, reconcile_criteria

    async def apply() -> Any:
        """Write the review and what hangs off it. Returns (review row, mark, diagnosis), all
        None when the review was removed."""
        row = await _review_row(session, unit, token.user_id)
        marks, diagnoses = await _review_extras(session, token.user_id, unit.id)
        mark, diagnosis = marks.get(unit.id), diagnoses.get(unit.id)
        if payload.empty:
            for gone in (row, mark, diagnosis):
                if gone is not None:
                    await session.delete(gone)
            return None, None, None
        was_failed = row is not None and row.passed is False  # only then can a chip have been removed
        if row is None:
            if unit.kind == "turn":
                row = TraceReviewModel(id=str(uuid.uuid4()), trace_id=unit.trace_id, user_id=token.user_id)
            else:
                row = ConversationReviewModel(id=str(uuid.uuid4()), user_id=token.user_id, source=unit.source,
                                              conversation_id=unit.conversation_id)
            session.add(row)
        modes, criteria = reconcile_criteria(payload.passed, payload.failure_modes, payload.criteria,
                                             stored=dict(mark.criteria or {}) if mark is not None else {},
                                             was_failed=was_failed)
        row.passed, row.note, row.failure_modes = payload.passed, payload.note, modes
        if unit.kind == "conversation":
            row.first_bad_trace_id = payload.first_bad_trace_id

        tags = clean_tags(payload.passed, payload.tags if payload.tags is not None else (mark.tags if mark else []))
        if tags or criteria:
            if mark is None:
                mark = ReviewMarkModel(id=str(uuid.uuid4()), user_id=token.user_id, unit_id=unit.id)
                session.add(mark)
            mark.tags, mark.criteria = tags, criteria
        elif mark is not None:
            await session.delete(mark)
            mark = None

        sent = payload.diagnosis
        wanted = clean_diagnosis(
            payload.passed, len(turns) if unit.kind == "conversation" else 1, payload.first_bad_trace_id,
            cannot_tell=sent.cannot_tell if sent else bool(diagnosis and diagnosis.cannot_tell),
            kind=sent.kind if sent else (diagnosis.kind if diagnosis else None),
            decided_by=sent.decided_by if sent else (diagnosis.decided_by if diagnosis else "reading"))
        if wanted is None:
            if diagnosis is not None:
                await session.delete(diagnosis)
            diagnosis = None
        else:
            if diagnosis is None:
                diagnosis = ReviewDiagnosisModel(id=str(uuid.uuid4()), user_id=token.user_id, unit_id=unit.id)
                session.add(diagnosis)
            diagnosis.cannot_tell, diagnosis.kind, diagnosis.decided_by = (
                wanted["cannot_tell"], wanted["kind"], wanted["decided_by"])
        return row, mark, diagnosis

    row, mark, diagnosis = await apply()
    try:
        await session.commit()
    except IntegrityError:
        # Two saves of a unit with no review yet arrived together (a note saved as the box loses
        # focus, and a verdict clicked at once): the other one created the rows first. Apply this
        # save to those rows, so the later request wins as it would have a moment later.
        await session.rollback()
        row, mark, diagnosis = await apply()
        await session.commit()
    if row is None:
        return {"review": None}
    await session.refresh(row)
    return {"review": _review_out(row, mark, diagnosis)}


@router.post("/review/modes/rename")
async def rename_failure_mode(payload: ModeRename, token: RequireSuperuser, session: SessionDep) -> dict[str, Any]:
    """Rename a failure mode across the caller's reviews. Renaming onto an existing name merges them."""
    from agent_system.evals.trace_review import normalise_mode, rename_mode

    old, new = normalise_mode(payload.old), normalise_mode(payload.new)
    if not old or not new:
        raise HTTPException(status_code=422, detail="A failure mode needs a name")
    changed = 0
    for row in (await _reviews_by_unit(session, token.user_id)).values():
        if old in (row.failure_modes or []):
            row.failure_modes = rename_mode(row.failure_modes, old, new)
            changed += 1
    # The definition follows the name. Merging onto a mode that has its own keeps that one and
    # pools the examples: the target is the name the person chose to keep.
    defs = await _mode_definitions(session, token.user_id)
    if old in defs and old != new:
        if new in defs:
            defs[new].examples = list(dict.fromkeys([*(defs[new].examples or []), *(defs[old].examples or [])]))[:MAX_EXAMPLES]
            if not defs[new].definition:
                defs[new].definition = defs[old].definition
            await session.delete(defs[old])
        else:
            defs[old].name = new
    await session.commit()
    return {"old": old, "new": new, "changed": changed}


# ---------------------------------------------------------------------------
# Error analysis after the first read (evals/error_analysis.py): the notes as a table, failure
# modes with definitions, grouping notes by similarity, and marking every trace per mode.
# ---------------------------------------------------------------------------

from agent_system.evals.error_analysis import MAX_DEFINITION_CHARS, MAX_EXAMPLES  # noqa: E402


class ModeDefinitionIn(BaseModel):
    definition: str = Field(default="", max_length=MAX_DEFINITION_CHARS)
    examples: list[str] = Field(default_factory=list, max_length=MAX_EXAMPLES)  # unit ids


class ModeAssign(BaseModel):
    """Mark `mode` as present or absent on some of the caller's reviewed units. With
    `replaces`, that mode is removed from the same units: moving notes from one mode to
    another, which is also how a mode is split."""

    mode: str = Field(min_length=1, max_length=60)
    unit_ids: list[str] = Field(min_length=1, max_length=500)
    present: bool = True
    replaces: str | None = Field(default=None, max_length=60)


class ClusterIn(BaseModel):
    k: int | None = Field(default=None, ge=2, le=12)  # None: pick the number of groups that separates best
    include_passed: bool = False
    since: datetime | None = None  # only reviews first saved at or after this moment (one round of analysis)


def _in_round(notes: list[dict[str, Any]], since: datetime | None) -> list[dict[str, Any]]:
    """The reviews that belong to a round of analysis: those first saved at or after `since`.

    A round is a fresh pass over fresh conversations. Older reviews stay stored; they are left
    out so that notes written another way (turn by turn, or on older code) are not grouped and
    counted with this round's. It goes by when a review was first saved, not when it was last
    changed: renaming a failure mode touches every review that carries it, and must not pull
    old reviews into the round.
    """
    if since is None:
        return notes
    if since.tzinfo is not None:
        since = since.astimezone(UTC).replace(tzinfo=None)
    start = since.isoformat()
    return [n for n in notes if (n["created_at"] or "") >= start]


async def _mode_definitions(session: Any, user_id: str) -> dict[str, Any]:
    return {row.name: row for row in (await session.execute(
        select(FailureModeModel).where(FailureModeModel.user_id == user_id))).scalars()}


async def _reviewed_notes(session: Any, user_id: str) -> list[dict[str, Any]]:
    """Every review the caller has saved, with how its conversation opened, oldest first."""
    from agent_system.evals.trace_review import unit_for

    await _carry_over_turn_reviews(session, user_id)
    reviews = await _reviews_by_unit(session, user_id)
    opened: dict[str, dict[str, Any]] = {}
    for trace_id, source, conversation_id, user_input in (await session.execute(
            select(TurnTraceModel.id, TurnTraceModel.source, TurnTraceModel.conversation_id, TurnTraceModel.user_input)
            .where(TurnTraceModel.user_id == user_id).order_by(TurnTraceModel.created_at))).all():
        unit = unit_for(source, conversation_id, trace_id)
        if unit.id in reviews:
            opened.setdefault(unit.id, {"kind": unit.kind, "source": source, "title": (user_input or "")[:300]})
    notes = [{"id": unit_id, **opened[unit_id], **(_review_out(row) or {}), "created_at": row.created_at}
             for unit_id, row in reviews.items() if unit_id in opened]  # a review whose traces are gone is left out
    notes.sort(key=lambda n: n["created_at"])
    for n in notes:
        n["created_at"] = n["created_at"].isoformat() if n["created_at"] else None
    return notes


async def _mode_rows(session: Any, user_id: str, notes: list[dict[str, Any]]) -> list[dict[str, Any]]:
    from agent_system.evals.error_analysis import mode_table

    defs = await _mode_definitions(session, user_id)
    return mode_table([{"unit_id": n["id"], "passed": n["passed"], "failure_modes": n["failure_modes"],
                        "source": n["source"]} for n in notes],
                      {name: {"definition": d.definition, "examples": list(d.examples or [])} for name, d in defs.items()})


@router.get("/review/notes")
async def review_notes(token: RequireSuperuser, session: SessionDep,
                       since: datetime | None = None) -> dict[str, Any]:
    """The caller's reviews as rows (unit, note, verdict, failure modes), and every failure
    mode with its definition and how often it occurs. Feeds the grouping board and the recode
    grid, which need every note at once and none of the trace detail.

    `since` limits both to one round: reviews first saved at or after that moment. `hidden`
    says how many earlier reviews were left out."""
    everything = await _reviewed_notes(session, token.user_id)
    notes = _in_round(everything, since)
    return {"notes": notes, "modes": await _mode_rows(session, token.user_id, notes),
            "hidden": len(everything) - len(notes)}


@router.put("/review/modes")
async def define_failure_mode(payload: ModeDefinitionIn, token: RequireSuperuser, session: SessionDep,
                              name: str = Query(min_length=1, max_length=60)) -> dict[str, Any]:
    """Create a failure mode, or set its one-line definition and reference examples."""
    from agent_system.evals.trace_review import normalise_mode

    mode = normalise_mode(name)
    if not mode:
        raise HTTPException(status_code=422, detail="A failure mode needs a name")
    reviewed = set(await _reviews_by_unit(session, token.user_id))
    examples = list(dict.fromkeys(e for e in payload.examples if e in reviewed))
    row = (await _mode_definitions(session, token.user_id)).get(mode)
    if row is None:
        row = FailureModeModel(id=str(uuid.uuid4()), user_id=token.user_id, name=mode)
        session.add(row)
    row.definition, row.examples = payload.definition.strip(), examples
    await session.commit()
    return {"mode": mode, "definition": row.definition, "examples": examples}


@router.delete("/review/modes")
async def delete_failure_mode(token: RequireSuperuser, session: SessionDep,
                              name: str = Query(min_length=1, max_length=60)) -> dict[str, Any]:
    """Remove a failure mode: its definition, and the mark on every review that carries it.
    The reviews themselves (note, verdict) stay."""
    from agent_system.evals.trace_review import normalise_mode

    mode = normalise_mode(name)
    changed = 0
    for row in (await _reviews_by_unit(session, token.user_id)).values():
        if mode in (row.failure_modes or []):
            row.failure_modes = [m for m in row.failure_modes if m != mode]
            changed += 1
    definition = (await _mode_definitions(session, token.user_id)).get(mode)
    if definition is not None:
        await session.delete(definition)
    await session.commit()
    return {"mode": mode, "changed": changed}


@router.post("/review/modes/assign")
async def assign_failure_mode(payload: ModeAssign, token: RequireSuperuser, session: SessionDep) -> dict[str, Any]:
    """Mark a failure mode present or absent on reviewed units. Units the caller has not
    reviewed are skipped, and so is one marked acceptable (it cannot carry a failure) or one
    already carrying the most modes a review holds."""
    from agent_system.evals.trace_review import MAX_MODES_PER_REVIEW, normalise_mode

    mode = normalise_mode(payload.mode)
    replaces = normalise_mode(payload.replaces) if payload.replaces else None
    if not mode:
        raise HTTPException(status_code=422, detail="A failure mode needs a name")
    reviews = await _reviews_by_unit(session, token.user_id)
    changed, skipped = [], []
    for unit_id in dict.fromkeys(payload.unit_ids):
        row = reviews.get(unit_id)
        if row is None:
            skipped.append({"id": unit_id, "why": "not reviewed"})
            continue
        modes = [m for m in (row.failure_modes or []) if m != replaces]
        if payload.present and mode not in modes:
            if row.passed is True:
                skipped.append({"id": unit_id, "why": "marked acceptable"})
                continue
            if len(modes) >= MAX_MODES_PER_REVIEW:
                skipped.append({"id": unit_id, "why": f"already has {MAX_MODES_PER_REVIEW} failure modes"})
                continue
            modes.append(mode)
        elif not payload.present:
            modes = [m for m in modes if m != mode]
        if modes != list(row.failure_modes or []):
            row.failure_modes = modes
            changed.append(unit_id)
    await session.commit()
    return {"mode": mode, "present": payload.present, "changed": changed, "skipped": skipped}


@router.post("/review/clusters")
async def cluster_review_notes(payload: ClusterIn, token: RequireSuperuser, session: SessionDep,
                               container: ContainerDep) -> dict[str, Any]:
    """Group the caller's notes by how alike they read, and place them on a plane.

    Each note is embedded once and the vector kept; an edited note is embedded again. The
    notes are the caller's own words about their own conversations, and embedding them sends
    that text to the embedding provider. Notes on units marked acceptable are left out unless
    asked for: the exercise groups what went wrong.
    """
    from agent_system.evals.error_analysis import (
        MIN_NOTES_TO_CLUSTER,
        cluster_notes,
        note_hash,
        pack_vector,
        unpack_vector,
    )

    notes = [n for n in _in_round(await _reviewed_notes(session, token.user_id), payload.since)
             if n["note"].strip() and (payload.include_passed or n["passed"] is not True)]
    if len(notes) < MIN_NOTES_TO_CLUSTER:
        return {"points": [], "clusters": [], "k": 0, "silhouette": None, "weak": False, "embedded": 0,
                "notes": len(notes), "needed": MIN_NOTES_TO_CLUSTER}
    cached = {row.unit_id: row for row in (await session.execute(
        select(ReviewNoteEmbeddingModel).where(ReviewNoteEmbeddingModel.user_id == token.user_id))).scalars()}
    hashes = {n["id"]: note_hash(n["note"]) for n in notes}
    stale = [n for n in notes if n["id"] not in cached or cached[n["id"]].note_hash != hashes[n["id"]]]
    embedded = 0
    if stale:
        embedder = container.embedding_adapter
        if embedder is None:
            raise HTTPException(status_code=503, detail="Grouping needs the embedding model, which needs the system OpenAI key")
        try:
            results = []
            for start in range(0, len(stale), 100):
                results += await embedder.embed_batch([n["note"] for n in stale[start:start + 100]])
        except Exception as exc:  # noqa: BLE001 - whatever the provider raised, the caller sees one clear answer
            logger.warning("embedding review notes failed: %s", exc)
            raise HTTPException(status_code=502, detail="The embedding model did not answer; try again") from exc
        model = results[0].model
        # Vectors from different models cannot be compared, so a change of model re-embeds the rest.
        other = [n for n in notes if n not in stale and cached[n["id"]].model != model]
        for start in range(0, len(other), 100):
            results += await embedder.embed_batch([n["note"] for n in other[start:start + 100]])
        for n, result in zip([*stale, *other], results, strict=True):
            row = cached.get(n["id"])
            if row is None:
                row = cached[n["id"]] = ReviewNoteEmbeddingModel(id=str(uuid.uuid4()), user_id=token.user_id, unit_id=n["id"])
                session.add(row)
            row.note_hash, row.model, row.vector = hashes[n["id"]], result.model, pack_vector(result.embedding)
        embedded = len(results)
        await session.commit()
    grouped = cluster_notes([unpack_vector(cached[n["id"]].vector) for n in notes], k=payload.k)
    return {
        "points": [{"id": n["id"], "x": xy[0], "y": xy[1], "cluster": label}
                   for n, xy, label in zip(notes, grouped["xy"], grouped["labels"], strict=True)],
        "clusters": [{"cluster": c, "size": grouped["labels"].count(c),
                      "representatives": [notes[i]["id"] for i in grouped["representatives"][c]]}
                     for c in range(grouped["k"])],
        "k": grouped["k"], "silhouette": grouped["silhouette"], "weak": grouped["weak"],
        "embedded": embedded, "notes": len(notes), "needed": MIN_NOTES_TO_CLUSTER,
    }
