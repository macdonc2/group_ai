"""Evals API (superusers only): suites, runs, case results, run comparison,
FSM topology and real-conversation traces for the predicate-tree viewer."""

from __future__ import annotations

import asyncio
import logging
import uuid
from datetime import datetime, timedelta
from typing import Any, Literal

from fastapi import APIRouter, HTTPException, Query, status
from pydantic import BaseModel, Field, model_validator
from sqlalchemy import desc, func, select

from agent_system.adapters.inbound.api.auth import RequireSuperuser
from agent_system.adapters.inbound.api.dependencies import SessionDep
from agent_system.adapters.outbound.persistence import (
    EvalCaseResultModel,
    EvalHumanLabelModel,
    EvalRunModel,
    TraceReviewModel,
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
# Trace review: a person reads real turns and names what went wrong
# (evals/trace_review.py). Own traces only; no model is involved.
# ---------------------------------------------------------------------------


class ReviewIn(BaseModel):
    """`passed: null` with no note and no failure modes removes the review."""

    passed: bool | None = None
    note: str = Field(default="", max_length=4000)
    failure_modes: list[str] = Field(default_factory=list, max_length=8)

    @model_validator(mode="after")
    def _consistent(self) -> ReviewIn:
        from agent_system.evals.trace_review import normalise_modes

        self.note = self.note.strip()
        self.failure_modes = normalise_modes(self.failure_modes)
        if self.passed is True and self.failure_modes:
            raise ValueError("a turn marked as passing cannot carry failure modes")
        return self

    @property
    def empty(self) -> bool:
        return self.passed is None and not self.note and not self.failure_modes


class ModeRename(BaseModel):
    old: str = Field(min_length=1, max_length=60)
    new: str = Field(min_length=1, max_length=60)


def _review_out(row: TraceReviewModel | None) -> dict[str, Any] | None:
    if row is None:
        return None
    return {"passed": row.passed, "note": row.note, "failure_modes": list(row.failure_modes or []),
            "updated_at": row.updated_at.isoformat() if row.updated_at else None}


async def _own_reviews(session: Any, user_id: str) -> dict[str, TraceReviewModel]:
    rows = (await session.execute(select(TraceReviewModel).where(TraceReviewModel.user_id == user_id))).scalars()
    return {row.trace_id: row for row in rows}


@router.get("/review/queue")
async def review_queue(
    token: RequireSuperuser,
    session: SessionDep,
    show: Literal["unreviewed", "reviewed", "failed", "all"] = "unreviewed",
    source: str | None = Query(None, max_length=16),
    mode: str | None = Query(None, max_length=60, description="Only reviews carrying this failure mode"),
    order: Literal["recent", "random"] = "random",
    since_days: int = Query(30, ge=1, le=365),
    limit: int = Query(100, ge=1, le=200),
) -> dict[str, Any]:
    """The caller's own traced turns to read, with any review already saved.

    `order=random` is a fixed shuffle (see `trace_review.shuffled`), so reading from the top
    samples the whole window instead of the newest turns.
    """
    from agent_system.evals.trace_review import normalise_mode, shuffled

    stmt = (select(TurnTraceModel.id, TurnTraceModel.source, TurnTraceModel.user_input, TurnTraceModel.total_ms,
                   TurnTraceModel.cost_usd, TurnTraceModel.created_at)
            .where(TurnTraceModel.user_id == token.user_id,
                   TurnTraceModel.created_at >= datetime.utcnow() - timedelta(days=since_days))
            .order_by(desc(TurnTraceModel.created_at)).limit(2000))
    if source:
        stmt = stmt.where(TurnTraceModel.source == source)
    rows = (await session.execute(stmt)).all()
    reviews = await _own_reviews(session, token.user_id)
    wanted_mode = normalise_mode(mode) if mode else None

    def keep(trace_id: str) -> bool:
        review = reviews.get(trace_id)
        if wanted_mode and (review is None or wanted_mode not in (review.failure_modes or [])):
            return False
        if show == "unreviewed":
            return review is None
        if show == "reviewed":
            return review is not None
        if show == "failed":
            return review is not None and review.passed is False
        return True

    kept = [row for row in rows if keep(row.id)]
    if order == "random":
        by_id = {row.id: row for row in kept}
        kept = [by_id[i] for i in shuffled(by_id)]
    page = kept[:limit]
    # The error and the tools called live in the trace JSON; read it only for the rows shown.
    details = dict((await session.execute(
        select(TurnTraceModel.id, TurnTraceModel.trace).where(TurnTraceModel.id.in_([row.id for row in page]))
    )).all()) if page else {}

    def item(row: Any) -> dict[str, Any]:
        trace = details.get(row.id) or {}
        return {
            "id": row.id, "source": row.source, "user_input": (row.user_input or "")[:300],
            "error": trace.get("error"), "tools": [call.get("tool") for call in trace.get("tool_calls") or []][:12],
            "total_ms": row.total_ms, "cost_usd": row.cost_usd,
            "created_at": row.created_at.isoformat() if row.created_at else None,
            "review": _review_out(reviews.get(row.id)),
        }

    return {"total": len(kept), "window_traces": len(rows), "items": [item(row) for row in page]}


@router.get("/review/summary")
async def review_summary(token: RequireSuperuser, session: SessionDep) -> dict[str, Any]:
    """Verdict counts, failure modes by frequency, and whether new ones are still turning up."""
    from agent_system.evals.trace_review import Review, summarise

    rows = (await session.execute(
        select(TraceReviewModel, TurnTraceModel.source)
        .join(TurnTraceModel, TurnTraceModel.id == TraceReviewModel.trace_id)
        .where(TraceReviewModel.user_id == token.user_id)
    )).all()
    traces = dict((await session.execute(
        select(TurnTraceModel.source, func.count()).where(TurnTraceModel.user_id == token.user_id)
        .group_by(TurnTraceModel.source)
    )).all())
    return summarise(
        [Review(passed=r.passed, modes=tuple(r.failure_modes or []), at=r.created_at, source=source)
         for r, source in rows],
        traces,
    )


@router.get("/review/traces/{trace_id}")
async def review_trace(trace_id: str, token: RequireSuperuser, session: SessionDep) -> dict[str, Any]:
    t = await session.get(TurnTraceModel, trace_id)
    if not t or t.user_id != token.user_id:
        raise HTTPException(status_code=404, detail="Trace not found")
    review = (await session.execute(
        select(TraceReviewModel).where(TraceReviewModel.trace_id == trace_id, TraceReviewModel.user_id == token.user_id)
    )).scalar_one_or_none()
    return {"id": t.id, "source": t.source, "conversation_id": t.conversation_id,
            "created_at": t.created_at.isoformat() if t.created_at else None,
            "trace": t.trace, "review": _review_out(review)}


@router.put("/review/traces/{trace_id}")
async def save_review(trace_id: str, payload: ReviewIn, token: RequireSuperuser, session: SessionDep) -> dict[str, Any]:
    """Save, replace or (when everything is empty) remove the caller's review of one of their turns."""
    t = await session.get(TurnTraceModel, trace_id)
    if not t or t.user_id != token.user_id:
        raise HTTPException(status_code=404, detail="Trace not found")
    row = (await session.execute(
        select(TraceReviewModel).where(TraceReviewModel.trace_id == trace_id, TraceReviewModel.user_id == token.user_id)
    )).scalar_one_or_none()
    if payload.empty:
        if row is not None:
            await session.delete(row)
        await session.commit()
        return {"review": None}
    if row is None:
        row = TraceReviewModel(id=str(uuid.uuid4()), trace_id=trace_id, user_id=token.user_id)
        session.add(row)
    row.passed, row.note, row.failure_modes = payload.passed, payload.note, payload.failure_modes
    await session.commit()
    await session.refresh(row)
    return {"review": _review_out(row)}


@router.post("/review/modes/rename")
async def rename_failure_mode(payload: ModeRename, token: RequireSuperuser, session: SessionDep) -> dict[str, Any]:
    """Rename a failure mode across the caller's reviews. Renaming onto an existing name merges them."""
    from agent_system.evals.trace_review import normalise_mode, rename_mode

    old, new = normalise_mode(payload.old), normalise_mode(payload.new)
    if not old or not new:
        raise HTTPException(status_code=422, detail="A failure mode needs a name")
    changed = 0
    for row in (await _own_reviews(session, token.user_id)).values():
        if old in (row.failure_modes or []):
            row.failure_modes = rename_mode(row.failure_modes, old, new)
            changed += 1
    await session.commit()
    return {"old": old, "new": new, "changed": changed}
