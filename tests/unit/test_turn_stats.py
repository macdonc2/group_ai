"""The query that feeds the alert checks, and saving a trace with no request session."""

from datetime import datetime, timedelta

import pytest
from sqlalchemy import select

from agent_system.adapters.outbound.persistence import trace_repository
from agent_system.adapters.outbound.persistence.eval_models import TurnCheckModel, TurnTraceModel
from agent_system.adapters.outbound.persistence.trace_repository import (
    load_turn_stats,
    save_turn_trace,
)

NOW = datetime(2026, 11, 18, 12, 0)


def _row(n: int, minutes_ago: int, cost: float, error: str | None = None) -> TurnTraceModel:
    return TurnTraceModel(id=f"t{n}", user_id="u", conversation_id="c", total_ms=1000.0 * n, input_tokens=10 * n,
                          cost_usd=cost, trace={"error": error} if error else {},
                          created_at=NOW - timedelta(minutes=minutes_ago))


@pytest.mark.unit
async def test_load_turn_stats_returns_the_window_and_the_days_spend(async_session):
    async_session.add_all([_row(1, 5, 0.10), _row(2, 30, 0.20, "timeout"), _row(3, 90, 0.40), _row(4, 60 * 30, 5.0)])
    await async_session.flush()

    turns, spend_day = await load_turn_stats(async_session, window_minutes=60, now=NOW)

    assert [(t.total_ms, t.input_tokens, t.error) for t in turns] == [(1000.0, 10, None), (2000.0, 20, "timeout")]
    assert spend_day == pytest.approx(0.70)  # the 90-minute-old turn counts; the 30-hour-old one does not


@pytest.mark.unit
async def test_save_turn_trace_without_a_session_or_database_reports_nothing_saved():
    class _Trace:
        user_input = "hi"

        def to_dict(self):
            return {"usage": {"input_tokens": 1, "output_tokens": 1, "cost_usd": 0.0}, "path": [], "total_ms": 1.0}

    assert await save_turn_trace(_Trace(), user_id="u", conversation_id="c") is None


# --- the per-turn checks, stored when a trace is saved ----------------------


class _Saved:
    """A finished turn as `save_turn_trace` receives it."""

    def __init__(self, user_input: str, *tool_calls: dict, error: str | None = None):
        self.user_input, self._calls, self._error = user_input, list(tool_calls), error

    def to_dict(self):
        return {"usage": {"input_tokens": 5, "output_tokens": 5, "cost_usd": 0.01}, "path": [], "total_ms": 10.0,
                "user_input": self.user_input, "response": "ok", "tool_calls": self._calls, "error": self._error}


class _Database:
    """Hands out the test session where the app would open one of its own."""

    def __init__(self, session):
        self._session = session

    def session(self):
        from contextlib import asynccontextmanager

        @asynccontextmanager
        async def cm():
            yield self._session

        return cm()


def _search(query: str, result: str = "Found 3 results") -> dict:
    return {"tool": "web_search", "arguments": {"query": query}, "result": result, "success": True}


@pytest.fixture
def checker():
    from agent_system.evals.turn_checks import check_turn

    trace_repository.set_turn_checker(check_turn)
    yield
    trace_repository.set_turn_checker(None)


@pytest.mark.unit
async def test_a_saved_turn_is_checked_and_the_result_stored(async_session, checker):
    clean = await save_turn_trace(_Saved("Find tacos", _search("tacos near me")),
                                  user_id="u", conversation_id="c", session=async_session)
    empty = await save_turn_trace(_Saved("Find ramen", _search("ramen near me", "No results found for 'ramen near me'.")),
                                  user_id="u", conversation_id="c", session=async_session)

    rows = {r.trace_id: r for r in (await async_session.execute(select(TurnCheckModel))).scalars()}
    assert (rows[clean].flags, rows[clean].stats["searches"]) == ([], 1)
    assert (rows[empty].flags, rows[empty].stats["searches_empty"]) == (["search_empty"], 1)


@pytest.mark.unit
async def test_a_saved_turn_records_the_build_that_made_it(async_session, monkeypatch):
    monkeypatch.setenv("GIT_SHA", "abc1234")
    trace_id = await save_turn_trace(_Saved("Find tacos", _search("tacos near me")),
                                     user_id="u", conversation_id="c", session=async_session)
    row = await async_session.get(TurnTraceModel, trace_id)
    assert row.trace["build"]["git_sha"] == "abc1234"
    assert len(row.trace["build"]["tools"]) == 12     # the digest of every tool's wording


async def test_the_check_sees_the_earlier_turns_of_the_same_conversation(async_session, checker):
    await save_turn_trace(_Saved("My apple weighs 149 grams."), user_id="u", conversation_id="c", session=async_session)
    grounded = await save_turn_trace(_Saved("Calories in it?", _search("apple 149 grams calories")),
                                     user_id="u", conversation_id="c", session=async_session)
    guessed = await save_turn_trace(_Saved("Calories in it?", _search("apple 149 grams calories")),
                                    user_id="u", conversation_id="another", session=async_session)

    rows = {r.trace_id: r.flags for r in (await async_session.execute(select(TurnCheckModel))).scalars()}
    assert rows[grounded] == []
    assert rows[guessed] == ["search_ungrounded"]


@pytest.mark.unit
async def test_a_check_that_blows_up_does_not_cost_the_trace(async_session):
    def broken(trace, earlier):
        raise RuntimeError("boom")

    trace_repository.set_turn_checker(broken)
    try:
        saved = await save_turn_trace(_Saved("hi"), user_id="u", conversation_id="c", session=async_session)
    finally:
        trace_repository.set_turn_checker(None)

    assert saved is not None
    assert (await async_session.get(TurnTraceModel, saved)) is not None
    assert (await async_session.execute(select(TurnCheckModel))).scalars().all() == []


@pytest.mark.unit
async def test_with_no_checker_turns_are_saved_unchecked(async_session):
    trace_repository.set_turn_checker(None)      # an app started by another test may have set one
    saved = await save_turn_trace(_Saved("hi"), user_id="u", conversation_id="c", session=async_session)
    assert saved is not None
    assert (await async_session.execute(select(TurnCheckModel))).scalars().all() == []


@pytest.mark.unit
async def test_backfill_checks_old_turns_once_and_keeps_their_dates(async_session, checker):
    old = datetime.utcnow() - timedelta(days=3)
    async_session.add_all([
        TurnTraceModel(id="a", user_id="u", conversation_id="c", user_input="My apple weighs 149 grams.",
                       trace={"user_input": "My apple weighs 149 grams."}, created_at=old),
        TurnTraceModel(id="b", user_id="u", conversation_id="c", user_input="Calories?", created_at=old + timedelta(minutes=1),
                       trace={"user_input": "Calories?", "tool_calls": [_search("apple 149 grams calories", "Found 0 results")]}),
        TurnTraceModel(id="ancient", user_id="u", conversation_id="c", trace={}, created_at=datetime.utcnow() - timedelta(days=90)),
    ])
    await async_session.flush()
    database = _Database(async_session)

    assert await trace_repository.backfill_turn_checks(database, since_days=30) == 2
    assert await trace_repository.backfill_turn_checks(database, since_days=30) == 0     # nothing left to do

    rows = {r.trace_id: r for r in (await async_session.execute(select(TurnCheckModel))).scalars()}
    assert set(rows) == {"a", "b"}
    assert rows["b"].flags == ["search_empty"]            # 149 came from the turn before, so not a guess
    assert rows["b"].created_at == old + timedelta(minutes=1)


@pytest.mark.unit
async def test_load_check_stats_reads_the_window(async_session):
    async_session.add_all([
        TurnCheckModel(trace_id="new", user_id="u", flags=["search_empty"], created_at=NOW - timedelta(hours=2),
                       stats={"tool_calls": 3, "tool_failures": 1, "searches": 2, "searches_empty": 1}),
        TurnCheckModel(trace_id="old", user_id="u", flags=["tool_failed"], stats={}, created_at=NOW - timedelta(hours=30)),
    ])
    await async_session.flush()

    stats = await trace_repository.load_check_stats(async_session, window_hours=24, now=NOW)

    assert [(s.flags, s.tool_calls, s.tool_failures, s.searches, s.searches_empty) for s in stats] == [
        (("search_empty",), 3, 1, 2, 1)]
