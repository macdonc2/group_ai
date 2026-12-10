"""Persist and query TurnTraces from real traffic."""

import logging
import os
import uuid
from collections.abc import Callable
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import select

from agent_system.adapters.outbound.persistence.eval_models import TurnCheckModel, TurnTraceModel
from agent_system.application.services.alerts import CheckStat, TurnStat

logger = logging.getLogger(__name__)


# (trace, earlier turns of the conversation) -> (flags, counts). Set once at startup to
# `evals.turn_checks.check_turn`; this layer may not import from `evals`, so it is handed in.
# With none set (tests, scripts) turns are saved unchecked.
TurnChecker = Callable[[dict[str, Any], list[dict[str, Any]]], tuple[list[str], dict[str, int]]]
_turn_checker: TurnChecker | None = None
EARLIER_TURNS = 20   # how much of the conversation a check is shown


def set_turn_checker(checker: TurnChecker | None) -> None:
    global _turn_checker
    _turn_checker = checker


def _as_turn(user_input: str | None, trace: dict[str, Any] | None) -> dict[str, Any]:
    trace = trace or {}
    return {"user": trace.get("user_input") or user_input, "response": trace.get("response"), "trace": trace}


async def _check_saved_turn(session: Any, row: TurnTraceModel, data: dict[str, Any]) -> None:
    """Run the turn checks on a trace just added to `session` and store what they found.
    Never raises: a check must not cost a turn or its trace."""
    if _turn_checker is None:
        return
    try:
        earlier = (await session.execute(
            select(TurnTraceModel.user_input, TurnTraceModel.trace)
            .where(TurnTraceModel.conversation_id == row.conversation_id, TurnTraceModel.user_id == row.user_id,
                   TurnTraceModel.source == row.source, TurnTraceModel.id != row.id)
            .order_by(TurnTraceModel.created_at.desc()).limit(EARLIER_TURNS)
        )).all()
        flags, stats = _turn_checker(data, [_as_turn(u, t) for u, t in reversed(earlier)])
        async with session.begin_nested():
            session.add(TurnCheckModel(trace_id=row.id, user_id=row.user_id, flags=flags, stats=stats))
        if flags:
            logger.info("Turn flagged: %s", ",".join(flags), extra={"event": "turn_flagged", "flags": flags, "source": row.source})
    except Exception as exc:  # noqa: BLE001
        logger.warning("Turn check failed: %s", type(exc).__name__, extra={"event": "turn_check_failed"})


def trace_token_count(trace: Any) -> int:
    """Total LLM tokens of a turn (for messages.token_count / conversations.total_tokens_used)."""
    if trace is None:
        return 0
    usage = trace.usage("system")
    return int(usage["input_tokens"] + usage["output_tokens"])


def turn_outcome(error: str | None) -> str:
    """Metric label for a finished turn: ok, timeout, step_limit, or error for anything else."""
    if not error:
        return "ok"
    return error if error in ("timeout", "step_limit") else "error"


def build_stamp() -> dict[str, Any]:
    """Which build produced a turn: the deployed commit, the wording of the tools it offered and
    the wording of the system prompts.

    Stored inside each trace so a bad turn can be tied to the version that made it, and turns
    from before and after a change can be told apart without matching timestamps to deploys.
    Never raises; a value that cannot be read is None.
    """
    stamp: dict[str, Any] = {"git_sha": os.environ.get("GIT_SHA") or None, "tools": None, "prompts": None}
    try:
        from agent_system.adapters.outbound.llm import tool_contracts

        stamp["tools"] = tool_contracts.digest()
    except Exception:  # noqa: BLE001 - a stamp must never cost a turn
        pass
    try:
        from agent_system.adapters.outbound.llm import prompt_contracts

        stamp["prompts"] = prompt_contracts.digest()
    except Exception:  # noqa: BLE001 - a stamp must never cost a turn
        pass
    return stamp


async def save_turn_trace(
    trace: Any,
    *,
    user_id: str,
    conversation_id: str,
    message_id: str | None = None,
    source: str = "chat",
    session: Any = None,
    database: Any = None,
) -> str | None:
    """Persist one turn trace; never raises.

    Pass the request's `session` to write in the same transaction as the turn's
    messages (required on SQLite, whose single writer lock that session holds).
    Without one, pass the `database` and a short-lived session of its own is used.
    """
    if trace is None:
        return None
    try:
        data = trace.to_dict()
        data["build"] = build_stamp()
        usage = data["usage"]
        try:
            from agent_system.adapters.outbound.telemetry.otel import record_turn

            record_turn(source, turn_outcome(data.get("error")))
        except Exception:  # noqa: BLE001 - a metric must never cost a turn
            pass
        row = TurnTraceModel(
            id=str(uuid.uuid4()),
            user_id=str(user_id),
            conversation_id=str(conversation_id),
            message_id=message_id,
            source=source,
            user_input=(trace.user_input or "")[:4000],
            path=data["path"],
            trace=data,
            total_ms=data["total_ms"],
            input_tokens=usage["input_tokens"],
            output_tokens=usage["output_tokens"],
            cost_usd=usage["cost_usd"],
        )
        if session is not None:
            async with session.begin_nested():  # a savepoint, so a bad row can't poison the turn
                session.add(row)
            await _check_saved_turn(session, row, data)
            return row.id
        if database is None:
            raise RuntimeError("save_turn_trace needs a session or a database")
        async with database.session() as own:
            own.add(row)
            await own.flush()
            await _check_saved_turn(own, row, data)
            await own.commit()
        return row.id
    except Exception as exc:  # noqa: BLE001
        logger.warning("Failed to persist turn trace: %s", exc)
        return None


async def mark_orphaned_eval_runs(database: Any) -> int:
    """API-started eval runs execute in-process, so any still 'running' at startup died with
    the last process. CLI runs may be live elsewhere; they're only swept once clearly stale."""
    from agent_system.adapters.outbound.persistence.eval_models import EvalRunModel

    stale_before = datetime.utcnow() - timedelta(hours=12)
    async with database.session() as session:
        rows = (await session.execute(select(EvalRunModel).where(EvalRunModel.status == "running"))).scalars()
        n = 0
        for run in rows:
            if (run.config or {}).get("origin") == "api" or run.started_at < stale_before:
                run.status, run.completed_at = "interrupted", datetime.utcnow()
                run.error = "The process running this eval stopped before it finished"
                n += 1
        await session.commit()
        return n


class TurnTraceRepository:
    def __init__(self, session: Any) -> None:
        self._session = session

    async def list_for_conversation(self, conversation_id: str, user_id: str | None = None) -> list[TurnTraceModel]:
        stmt = select(TurnTraceModel).where(TurnTraceModel.conversation_id == conversation_id)
        if user_id is not None:
            stmt = stmt.where(TurnTraceModel.user_id == user_id)
        result = await self._session.execute(stmt.order_by(TurnTraceModel.created_at))
        return list(result.scalars())

    async def latest_for_conversation(self, conversation_id: str, user_id: str) -> TurnTraceModel | None:
        """The newest chat turn of a conversation, only if `user_id` is the user whose turn it was."""
        result = await self._session.execute(
            select(TurnTraceModel)
            .where(TurnTraceModel.conversation_id == conversation_id, TurnTraceModel.user_id == user_id,
                   TurnTraceModel.source == "chat")
            .order_by(TurnTraceModel.created_at.desc()).limit(1)
        )
        return result.scalars().first()

    async def recent(self, since_days: int = 7, limit: int = 200, user_id: str | None = None) -> list[TurnTraceModel]:
        stmt = select(TurnTraceModel).where(
            TurnTraceModel.created_at >= datetime.utcnow() - timedelta(days=since_days)
        )
        if user_id is not None:
            stmt = stmt.where(TurnTraceModel.user_id == user_id)
        result = await self._session.execute(stmt.order_by(TurnTraceModel.created_at.desc()).limit(limit))
        return list(result.scalars())


async def load_turn_stats(session: Any, window_minutes: int, now: datetime | None = None) -> tuple[list[TurnStat], float]:
    """What the alert checks need from `turn_traces`: the turns in the last `window_minutes`
    (newest first, at most 500) and the model spend over the last 24 hours."""
    from sqlalchemy import func

    now = now or datetime.utcnow()
    rows = (await session.execute(
        select(TurnTraceModel.total_ms, TurnTraceModel.input_tokens, TurnTraceModel.cost_usd, TurnTraceModel.trace)
        .where(TurnTraceModel.created_at >= now - timedelta(minutes=window_minutes))
        .order_by(TurnTraceModel.created_at.desc()).limit(500)
    )).all()
    turns = [TurnStat(total_ms=ms, input_tokens=tokens or 0, cost_usd=cost, error=(trace or {}).get("error"),
                      cause=(trace or {}).get("error_cause"))
             for ms, tokens, cost, trace in rows]
    spend_day = (await session.execute(
        select(func.coalesce(func.sum(TurnTraceModel.cost_usd), 0.0))
        .where(TurnTraceModel.created_at >= now - timedelta(hours=24))
    )).scalar_one()
    return turns, float(spend_day or 0.0)


async def load_check_stats(session: Any, window_hours: int, now: datetime | None = None) -> list[CheckStat]:
    """What the quality alerts need from `turn_checks`: one record per checked turn in the window."""
    now = now or datetime.utcnow()
    rows = (await session.execute(
        select(TurnCheckModel.flags, TurnCheckModel.stats)
        .where(TurnCheckModel.created_at >= now - timedelta(hours=window_hours))
        .order_by(TurnCheckModel.created_at.desc()).limit(2000)
    )).all()
    return [CheckStat(flags=tuple(flags or ()), tool_calls=int((stats or {}).get("tool_calls") or 0),
                      tool_failures=int((stats or {}).get("tool_failures") or 0),
                      searches=int((stats or {}).get("searches") or 0),
                      searches_empty=int((stats or {}).get("searches_empty") or 0))
            for flags, stats in rows]


async def backfill_turn_checks(database: Any, since_days: int = 30, limit: int = 5000) -> int:
    """Check the stored turns that have no `turn_checks` row yet (those saved before the checks
    existed, or while one failed). Rows keep their turn's timestamp, so old flags do not look
    new to the alerts. Never raises; returns how many turns were checked."""
    if _turn_checker is None:
        return 0
    try:
        async with database.session() as session:
            since = datetime.utcnow() - timedelta(days=since_days)
            done = set((await session.execute(
                select(TurnCheckModel.trace_id).where(TurnCheckModel.created_at >= since))).scalars())
            rows = (await session.execute(
                select(TurnTraceModel).where(TurnTraceModel.created_at >= since)
                .order_by(TurnTraceModel.created_at).limit(limit))).scalars()
            earlier: dict[tuple[str, str, str], list[dict[str, Any]]] = {}
            added = 0
            for row in rows:
                seen = earlier.setdefault((row.user_id, row.source, row.conversation_id), [])
                if row.id not in done:
                    flags, stats = _turn_checker(row.trace or {}, seen[-EARLIER_TURNS:])
                    session.add(TurnCheckModel(trace_id=row.id, user_id=row.user_id, flags=flags, stats=stats,
                                               created_at=row.created_at))
                    added += 1
                seen.append(_as_turn(row.user_input, row.trace))
            await session.commit()
            return added
    except Exception as exc:  # noqa: BLE001 - e.g. a second replica wrote the same rows first
        logger.warning("Turn check backfill failed: %s", type(exc).__name__, extra={"event": "turn_check_backfill_failed"})
        return 0
