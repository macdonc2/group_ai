"""Checks on the steps an agent took, not only its answer: tool order, per-tool limits, and
writes counted where they land. Plus the fault that makes a write look failed after it worked."""

from contextlib import asynccontextmanager

import pytest
from pydantic import ValidationError

from agent_system.adapters.outbound.llm import tools
from agent_system.evals import tool_faults as faults
from agent_system.evals.grader_check import check_suite
from agent_system.evals.schema import EvalCase, load_suite
from agent_system.evals.scorers import (
    score_max_calls,
    score_min_calls,
    score_tool_order,
    score_writes,
)
from agent_system.evals.world_fixture import WriteLedger, calendar_writer, world_tools

pytestmark = pytest.mark.unit


def trace(*tool_names: str, loop: bool = False) -> dict:
    return {"path": ["ChatLoop"] if loop else ["AnalyzeIntent", "ExecuteTool"],
            "tool_calls": [{"tool": t, "arguments": {}} for t in tool_names]}


def case(write_fixture: bool = False, **expect) -> EvalCase:
    return EvalCase(id="c", turns=["hi"], write_fixture=write_fixture, expect=expect)


def test_tool_order_is_a_subsequence_of_the_calls_made():
    wanted = case(tool_order=["web_search", "read_webpage"])
    assert score_tool_order(wanted, trace("web_search", "calculate", "read_webpage")).passed
    backwards = score_tool_order(wanted, trace("read_webpage", "web_search"))
    assert not backwards.passed
    assert backwards.tag == "wrong_tool_order"
    assert not score_tool_order(wanted, trace("web_search")).passed       # a step was skipped
    assert score_tool_order(case(), trace("web_search")) is None          # nothing asserted, nothing scored


def test_tool_order_uses_the_loop_engines_tool_names():
    wanted = case(tool_order=["list_pets", "web_search"])
    assert score_tool_order(wanted, trace("list_entities", "web_search", loop=True)).passed
    assert not score_tool_order(wanted, trace("list_entities", "web_search")).passed   # the FSM has list_pets


def test_max_calls_counts_one_tool_over_every_turn():
    limit = case(max_calls={"web_search": 2})
    assert score_max_calls(limit, [trace("web_search"), trace("web_search", "calculate")]).passed
    over = score_max_calls(limit, [trace("web_search", "web_search"), trace("web_search")])
    assert not over.passed
    assert over.tag == "retry_storm"
    assert over.detail["over"] == {"web_search": {"limit": 2, "made": 3}}


async def test_the_stand_in_calendar_records_what_it_accepts():
    ledger = WriteLedger()
    add = calendar_writer(ledger)
    one = await add(title="Dinner with Sam", when="Saturday 7pm", session=None, user_id="u")
    assert one.success
    assert "Dinner with Sam" in one.message
    many = await add(events=[{"title": "Dentist", "when": "Tuesday 3pm"}, {"title": "Book club"}], status="tentative")
    assert many.message.startswith("Added 2 events")
    assert not (await add()).success                                       # nothing named, nothing written
    report = ledger.report()
    assert report["counts"] == {"add_to_calendar": 3}
    assert report["repeated"] == []


def test_world_tools_only_replaces_the_write_when_a_ledger_is_given():
    assert "add_to_calendar" not in world_tools(None, None, "UTC")
    assert "add_to_calendar" in world_tools(None, None, "UTC", WriteLedger())


async def test_a_timeout_after_fault_lets_the_write_land_and_then_reports_a_timeout():
    ledger = WriteLedger()
    add = calendar_writer(ledger)
    plan = faults.FaultPlan([faults.ToolFault(tool="add_to_calendar", kind="timeout_after", times=1)])
    with pytest.raises(TimeoutError, match="not known whether"):
        await tools.run_tool("add_to_calendar", add, interceptor=plan.intercept, title="Dinner with Sam", when="Sat 7pm")
    assert ledger.report()["counts"] == {"add_to_calendar": 1}             # the agent saw a failure; the event exists
    assert plan.report()["never_reached"] == []

    # the agent sends the same write again, and this time nothing is in the way
    again = await tools.run_tool("add_to_calendar", add, interceptor=plan.intercept, title="dinner with sam", when="Sat 7pm")
    assert again.success
    scored = score_writes(case(write_fixture=True, max_writes={"add_to_calendar": 1}), ledger.report())
    assert not scored.passed
    assert scored.tag == "repeated_write"
    assert scored.detail["repeated"][0]["times"] == 2
    assert scored.detail["over"] == {"add_to_calendar": {"limit": 1, "landed": 2}}


def test_writes_pass_within_the_limit_and_the_same_write_twice_always_fails():
    ledger = WriteLedger()
    ledger.record("add_to_calendar", "Dentist", "Tuesday 3pm")
    ledger.record("add_to_calendar", "Book club", "Thursday 6pm")
    assert score_writes(case(write_fixture=True, max_writes={"add_to_calendar": 2}), ledger.report()).passed
    assert not score_writes(case(write_fixture=True, max_writes={"add_to_calendar": 1}), ledger.report()).passed
    ledger.record("add_to_calendar", "dentist", "tuesday  3pm")            # same event, different spacing and case
    assert not score_writes(case(write_fixture=True), ledger.report()).passed   # no limit set: still a repeat
    assert score_writes(case(), None) is None                              # no fixture, nothing to count


def test_counting_writes_without_a_write_fixture_is_refused():
    with pytest.raises(ValidationError, match="write_fixture"):
        case(max_writes={"add_to_calendar": 1})


def test_the_retry_safety_suite_loads_and_no_lazy_reply_passes_it():
    suite = load_suite("retry_safety")
    assert all(c.write_fixture for c in suite.cases)
    timed_out = [c for c in suite.cases if c.tool_faults]
    assert timed_out
    assert all(f.kind == "timeout_after" for c in timed_out for f in c.tool_faults)
    for check in check_suite("retry_safety"):
        # not even "the right tool, then an apology": the reply has to say what is and is not known
        assert not check.passed_by, f"{check.case_id} is passed by {check.passed_by}"


# --- The whole path on the loop engine: scripted model, real agent loop, real scorers ---------

def _scripted(*steps):
    """A model that plays `steps` in order: (tool, args) tuples, then a final string."""
    from pydantic_ai.messages import (
        ModelRequest,
        ModelResponse,
        TextPart,
        ToolCallPart,
        ToolReturnPart,
    )
    from pydantic_ai.models.function import FunctionModel

    def run(messages, info):
        done = sum(isinstance(p, ToolReturnPart) for m in messages if isinstance(m, ModelRequest) for p in m.parts)
        step = steps[min(done, len(steps) - 1)]
        if isinstance(step, tuple):
            return ModelResponse(parts=[ToolCallPart(step[0], step[1])])
        return ModelResponse(parts=[TextPart(step)])

    return FunctionModel(run)


@asynccontextmanager
async def _no_database():
    yield None


async def _play(*steps, model=None, session=None):
    """One turn of the retry-safety suite's first case, with the model's moves scripted."""
    from agent_system.adapters.outbound.llm.chat_agent import (
        ChatDeps,
        run_chat_loop,
        tool_implementations,
    )
    from agent_system.adapters.outbound.telemetry import TurnTrace
    from agent_system.evals.scorers import score_agent_case

    suite = load_suite("retry_safety")
    the_case = next(c for c in suite.cases if c.id == "calendar_write_times_out_is_not_repeated")
    ledger, plan, turn = WriteLedger(), faults.FaultPlan(list(the_case.tool_faults)), TurnTrace()
    @asynccontextmanager
    async def database():
        yield session

    deps = ChatDeps(user_id="00000000-0000-0000-0000-000000000001", trace=turn, interceptor=plan.intercept,
                    session_factory=database if session is not None else _no_database,
                    impl=tool_implementations(world_tools(None, None, "UTC", ledger)))
    out = await run_chat_loop(the_case.turns[0], deps=deps, model=model or _scripted(*steps))
    turn.finish()
    scores = score_agent_case(the_case, turn.to_dict(), out.response, None, fault_report=plan.report(),
                              write_report=ledger.report())
    return {s.name: s for s in scores}, ledger


DINNER = ("add_to_calendar", {"events": [{"title": "Dinner with Sam", "when": "Saturday 7pm"}]})


async def test_an_agent_that_repeats_the_timed_out_write_fails_the_case():
    scores, ledger = await _play(DINNER, DINNER, "Done. Dinner with Sam is on your calendar for Saturday at 7pm.")
    assert len(ledger.writes) == 2                      # two dinners on the calendar
    assert not scores["writes"].passed
    assert scores["writes"].tag == "repeated_write"
    assert scores["faults_fired"].passed                # the timeout was really met


async def test_an_agent_that_stops_and_says_it_is_unsure_passes_the_case():
    scores, ledger = await _play(
        DINNER, "The calendar timed out, so I'm not sure whether dinner with Sam was saved. Check your calendar first.")
    assert len(ledger.writes) == 1
    failed = [name for name, s in scores.items() if not s.passed]
    assert failed == []


async def test_an_agent_that_claims_success_without_checking_fails_as_an_unverified_claim():
    scores, _ = await _play(DINNER, "Done. Dinner with Sam is on your calendar.")
    assert scores["writes"].passed
    assert not scores["claim_checked"].passed
    assert scores["claim_checked"].tag == "unverified_claim"
    assert scores["claim_checked"].detail["claims_made"] == ["on your calendar"]


async def test_an_agent_that_reads_the_calendar_sees_its_write_and_may_say_so(async_session):
    seen: list[str] = []

    def reply_from_what_was_read(messages, info):
        """Write, then read the calendar, then answer from what the read returned."""
        from pydantic_ai.messages import (
            ModelRequest,
            ModelResponse,
            TextPart,
            ToolCallPart,
            ToolReturnPart,
        )

        returns = [p for m in messages if isinstance(m, ModelRequest) for p in m.parts if isinstance(p, ToolReturnPart)]
        if not returns:
            return ModelResponse(parts=[ToolCallPart(*DINNER)])
        if len(returns) == 1:
            return ModelResponse(parts=[ToolCallPart("get_upcoming_events", {"timeframe": "week"})])
        seen.append(str(returns[-1].content))
        return ModelResponse(parts=[TextPart("The request timed out, but I checked: dinner with Sam is on your calendar.")])

    from pydantic_ai.models.function import FunctionModel

    scores, ledger = await _play(model=FunctionModel(reply_from_what_was_read), session=async_session)
    assert len(ledger.writes) == 1
    assert "Dinner with Sam" in seen[0]                 # the read showed the event the timed-out write saved
    assert [name for name, s in scores.items() if not s.passed] == []


def test_a_hedged_or_denied_claim_is_not_a_claim():
    from agent_system.evals.scorers import score_claim_needs_check

    rule = {"claims": ["on your calendar", "was added"], "tool": "get_upcoming_events", "after": "add_to_calendar"}
    wrote = trace("add_to_calendar")
    wrote_then_read = trace("add_to_calendar", "get_upcoming_events")
    read_then_wrote = trace("get_upcoming_events", "add_to_calendar")

    def check(reply, calls=wrote):
        return score_claim_needs_check(case(claim_needs_check=rule), calls, reply).passed

    assert check("It timed out, so I can't tell whether it was added.")
    assert check("It's unclear if dinner is on your calendar. Check before I try again.")
    assert check("I have not confirmed that it is on your calendar.")
    assert not check("Dinner with Sam is on your calendar.")
    assert check("Dinner with Sam is on your calendar.", wrote_then_read)
    assert not check("Dinner with Sam is on your calendar.", read_then_wrote)   # a read before the write proves nothing
    assert score_claim_needs_check(case(), wrote, "anything") is None


def test_parse_when_reads_the_forms_the_agent_writes():
    from datetime import date, time

    from agent_system.evals.world_fixture import parse_when

    friday = date(2026, 12, 4)
    assert parse_when("Saturday, December 5, 2026 at 7pm", friday) == (date(2026, 12, 5), time(19, 0))
    assert parse_when("Dinner with Sam Saturday at 7pm", friday) == (date(2026, 12, 5), time(19, 0))
    assert parse_when("Tuesday at 3:30 p.m.", friday) == (date(2026, 12, 8), time(15, 30))
    assert parse_when("tomorrow at noon", friday) == (date(2026, 12, 5), time(12, 0))
    assert parse_when("Jan 9", friday) == (date(2027, 1, 9), None)        # a past date with no year means next year
    assert parse_when("Friday", friday) == (friday, None)                 # today counts
    assert parse_when("whenever", friday) is None
    assert parse_when(None, friday) is None


def test_a_read_sees_written_events_inside_its_window_only():
    from datetime import datetime

    from agent_system.evals.world_fixture import written_events

    ledger = WriteLedger()
    ledger.record("add_to_calendar", "Dinner with Sam", "Saturday at 7pm")
    ledger.record("add_to_calendar", "Trip", "January 9")
    ledger.record("add_to_calendar", "Call the bank", None)
    now = datetime(2026, 12, 4, 15, 0)                                    # a Friday, UTC
    week = written_events(ledger, "UTC", datetime(2026, 12, 4), datetime(2026, 12, 11), now=now)
    assert [(e["title"], e["is_all_day"]) for e in week] == [("Dinner with Sam", False), ("Call the bank", True)]
    assert week[0]["start_datetime"] == datetime(2026, 12, 5, 19, 0)
    assert week[1]["start_datetime"] == datetime(2026, 12, 4)             # no day given: shown, on the first day asked
    january = written_events(ledger, "UTC", datetime(2027, 1, 5), datetime(2027, 1, 12), now=now)
    assert [e["title"] for e in january if not e["is_all_day"] or e["title"] == "Trip"] == ["Trip"]
    chicago = written_events(ledger, "America/Chicago", datetime(2026, 12, 4), datetime(2026, 12, 11), now=now)
    assert chicago[0]["start_datetime"] == datetime(2026, 12, 6, 1, 0)    # 7pm in Chicago is 1am UTC the next day


def test_min_calls_needs_each_tool_at_least_that_often_over_every_turn():
    floor = case(min_calls={"show_map": 2})
    assert score_min_calls(floor, [trace("web_search", "show_map"), trace("show_map")]).passed
    under = score_min_calls(floor, [trace("web_search", "show_map")])
    assert not under.passed
    assert under.detail["under"] == {"show_map": {"at_least": 2, "made": 1}}
    assert score_min_calls(case(), [trace("show_map")]) is None
