"""The loop engine's readable steps: what is reported while a turn runs, what is stored, and
what the chat panel is given back for a stored turn.

The loop is driven with a scripted model and fake tools (see test_chat_loop.py), so nothing
here touches a model, a database or the network.
"""

import asyncio

import pytest
from pydantic_ai.messages import ModelResponse, ToolCallPart
from pydantic_ai.models.function import DeltaToolCall, FunctionModel
from pydantic_graph import End

from agent_system.adapters.outbound.fsm import workflow
from agent_system.adapters.outbound.fsm.state import WorkflowResult
from agent_system.adapters.outbound.llm.chat_agent import run_chat_loop
from agent_system.adapters.outbound.llm.tools import ToolResult
from agent_system.adapters.outbound.telemetry import TurnTrace, steps
from tests.unit.chat.test_chat_loop import Fakes, _turn, scripted

pytestmark = pytest.mark.unit


def recorder():
    """An `emit` that keeps every `loop_step` event's data, in order."""
    seen: list[dict] = []

    async def emit(event_type, node, message, data):
        if event_type == "loop_step":
            assert node == "ChatLoop"
            seen.append(data)

    return emit, seen


def final(seen: list[dict]) -> list[dict]:
    """The steps as the panel ends up showing them: later reports replace earlier ones by id."""
    out: list[dict] = []
    for step in seen:
        steps.upsert(out, step)
    return out


class TestLiveSteps:
    async def test_two_tool_turn_is_reported_step_by_step(self):
        fakes = Fakes(
            recall_about_topic=ToolResult(success=True, data=None, message="Biscuit is a senior dog."),
            get_houston_events=ToolResult(success=True, data=[], message="## Events\n\n\n- Dog day at the park"),
        )
        model, _, _ = scripted(("recall_about_topic", {"topic": "Biscuit"}),
                               ("get_houston_events", {"query": "dog"}), "Take Biscuit to the dog day.")
        emit, seen = recorder()
        trace = TurnTrace()
        out = await run_chat_loop("ideas for Biscuit?", deps=fakes.deps(emit=emit, trace=trace), model=model)

        assert out.stopped == "answered"
        # each step is announced as running, then reported again when it ends
        assert [(s["kind"], s["status"]) for s in seen] == [
            ("model", "running"), ("model", "ok"), ("tool", "running"), ("tool", "ok"),
            ("model", "running"), ("model", "ok"), ("tool", "running"), ("tool", "ok"),
            ("model", "running"), ("model", "ok"), ("end", "ok"),
        ]
        shown = final(seen)
        assert [s["kind"] for s in shown] == ["model", "tool", "model", "tool", "model", "end"]
        first_model, first_tool, _, second_tool, last_model, end = shown
        assert (first_model["n"], first_model["decision"], first_model["tools"]) == (1, "tools", ["recall_about_topic"])
        assert (last_model["n"], last_model["decision"], last_model["tools"]) == (3, "reply", [])
        assert first_tool["tool"] == "recall_about_topic"
        assert first_tool["args"] == {"topic": "Biscuit"}
        assert first_tool["summary"] == "Biscuit is a senior dog."
        assert first_tool["duration_ms"] >= 0
        assert second_tool["summary"] == "## Events\n- Dog day at the park"  # blank lines squeezed out
        assert second_tool["result_chars"] == len("## Events\n\n\n- Dog day at the park")
        assert (end["stopped"], end["requests"], end["tool_calls"]) == ("answered", 3, 2)
        # steps happen in the order shown
        assert [s["t_ms"] for s in shown] == sorted(s["t_ms"] for s in shown)
        # the trace keeps exactly what was sent, so a reload shows the same thing
        assert trace.to_dict()["steps"] == shown

    async def test_failed_tool_is_marked_failed(self):
        fakes = Fakes(web_search=RuntimeError("search is down"))
        model, _, _ = scripted(("web_search", {"query": "weather"}), "I could not search.")
        emit, seen = recorder()
        await run_chat_loop("weather?", deps=fakes.deps(emit=emit), model=model)
        tool = next(s for s in final(seen) if s["kind"] == "tool")
        assert tool["status"] == "failed"
        assert "search is down" in tool["summary"]
        assert "<untrusted" not in tool["summary"]  # the wrapper is for the model, not the reader

    async def test_long_results_and_arguments_are_cut_short(self):
        fakes = Fakes(recall_about_topic=ToolResult(success=True, data=None, message="x" * 5000))
        model, _, _ = scripted(("recall_about_topic", {"topic": "y" * 2000}), "done")
        emit, seen = recorder()
        await run_chat_loop("hi", deps=fakes.deps(emit=emit), model=model)
        tool = next(s for s in final(seen) if s["kind"] == "tool")
        assert len(tool["summary"]) <= steps.SUMMARY_CHARS + 1
        assert len(tool["args"]["topic"]) <= steps.ARG_CHARS + 1
        assert tool["result_chars"] == 5000

    async def test_rejected_arguments_close_the_step_as_failed(self):
        turns = iter([{0: DeltaToolCall(name="calculate", json_args='{"wrong_name": "2+2"}')}, "I could not work that out."])

        async def stream(messages, info):
            yield next(turns)

        emit, seen = recorder()
        out = await run_chat_loop("2+2?", deps=Fakes().deps(emit=emit), model=FunctionModel(stream_function=stream))
        assert out.stopped == "answered"
        tool = next(s for s in final(seen) if s["kind"] == "tool")
        assert tool["status"] == "failed"
        assert tool["summary"].startswith("Not run; the model was asked to try again.")

    async def test_step_limit_leaves_nothing_running(self):
        model, _, _ = scripted(("calculate", {"expression": "1+1"}))  # asks for a tool forever
        emit, seen = recorder()
        out = await run_chat_loop("loop", deps=Fakes().deps(emit=emit), model=model, max_requests=2)
        assert out.stopped == "step_limit"
        shown = final(seen)
        assert not [s for s in shown if s["status"] == "running"]
        assert (shown[-2]["kind"], shown[-2]["status"]) == ("model", "skipped")  # the call that was never made
        assert shown[-1]["kind"] == "end"
        assert (shown[-1]["status"], shown[-1]["stopped"]) == ("failed", "step_limit")

    async def test_timeout_marks_the_running_step_interrupted(self):
        async def slow(messages, info):
            await asyncio.sleep(5)
            yield "never"

        def unused(messages, info):
            return ModelResponse(parts=[ToolCallPart("calculate", {})])

        emit, seen = recorder()
        out = await run_chat_loop("hi", deps=Fakes().deps(emit=emit),
                                  model=FunctionModel(unused, stream_function=slow), timeout_s=0.05)
        assert out.stopped == "timeout"
        assert [(s["kind"], s["status"]) for s in final(seen)] == [("model", "interrupted"), ("end", "failed")]

    async def test_map_link_added_by_code_is_noted(self):
        async def show_map(**kwargs):
            return ToolResult(success=True, data={"url": "https://www.google.com/maps/search/?api=1&query=Example+Park"},
                              message="Map shown.")

        fakes = Fakes()
        deps = fakes.deps()
        deps.impl["show_map"] = show_map
        emit, seen = recorder()
        deps.emit = emit
        model, _, _ = scripted(("show_map", {"place": "Example Park"}), "It is in the middle of town.")
        await run_chat_loop("where is Example Park?", deps=deps, model=model)
        note = next(s for s in final(seen) if s["kind"] == "note")
        assert "by code" in note["text"]
        assert note["detail"] == ["https://www.google.com/maps/search/?api=1&query=Example+Park"]

    async def test_no_steps_without_a_ui_to_stream_to(self):
        model, _, _ = scripted(("calculate", {"expression": "1+1"}), "2")
        trace = TurnTrace()
        await run_chat_loop("1+1?", deps=Fakes().deps(trace=trace), model=model)
        assert trace.steps == []
        assert len(trace.tool_calls) == 1  # the trace itself is unchanged


class TestWorkflowSteps:
    async def test_memory_step_follows_the_loop_and_steps_stay_out_of_trace_events(self, monkeypatch):
        async def fake_finalize(self, ctx):
            return End(WorkflowResult.from_state(ctx.state))

        monkeypatch.setattr(workflow.FinalizeKnowledge, "run", fake_finalize)
        model, _, _ = scripted(("calculate", {"expression": "2+2"}), "2 + 2 = 4")
        state, deps, events = _turn(model)
        monkeypatch.setattr(
            "agent_system.adapters.outbound.llm.chat_agent._default_impl",
            lambda: {"calculate": Fakes(calculate=ToolResult(
                success=True, data={"expression": "2+2", "result": 4}, message="ok"))._make("calculate")},
        )
        await workflow.run_agent_workflow("what is 2+2?", state, deps)

        assert ("loop_step", "ChatLoop") in events
        stored = deps.trace.to_dict()
        assert [(s["kind"], s["status"]) for s in stored["steps"]] == [
            ("model", "ok"), ("tool", "ok"), ("model", "ok"), ("end", "ok"), ("memory", "ok")]
        assert stored["steps"][1]["summary"] == "2+2 = 4"
        # each model step carries the usage of the model call it made
        assert [s["requests"] for s in stored["steps"] if s["kind"] == "model"] == [1, 1]
        assert stored["steps"][0]["input_tokens"] > 0
        assert not [e for e in stored["events"] if e["type"] == "loop_step"]  # kept once, in `steps`


class TestTurnView:
    def test_loop_turn_returns_its_stored_steps_and_totals(self):
        trace = {"path": ["ChatLoop", "FinalizeKnowledge"], "total_ms": 4200.0,
                 "usage": {"cost_usd": 0.04, "input_tokens": 900, "output_tokens": 120, "llm_calls": 3},
                 "steps": [{"id": "m1", "kind": "model", "status": "ok"},
                           {"id": "memory", "kind": "memory", "status": "running"}]}
        view = steps.turn_view(trace)
        assert view["engine"] == "loop"
        assert [s["status"] for s in view["steps"]] == ["ok", "interrupted"]  # a stored turn is over
        assert view["summary"] == {"total_ms": 4200.0, "cost_usd": 0.04, "input_tokens": 900, "output_tokens": 120,
                                   "llm_calls": 3, "error": None}
        assert trace["steps"][1]["status"] == "running"  # the stored trace is not changed

    def test_loop_turn_from_before_steps_is_rebuilt_from_its_tool_calls(self):
        trace = {"path": ["ChatLoop"], "error": "timeout", "tool_calls": [
            {"t_ms": 900.0, "duration_ms": 400.0, "tool": "web_search", "arguments": {"query": "tides"},
             "result": '<untrusted source="web">\nHigh tide at noon\n</untrusted>', "success": True},
            {"t_ms": 1500.0, "duration_ms": 100.0, "tool": "calculate", "arguments": {"expression": "1/0"},
             "result": "Tool failed: division by zero", "success": False}]}
        view = steps.turn_view(trace)
        assert [(s["kind"], s["status"]) for s in view["steps"]] == [("tool", "ok"), ("tool", "failed"), ("end", "failed")]
        assert view["steps"][0]["t_ms"] == 500.0
        assert view["steps"][0]["summary"] == "High tide at noon"
        assert view["steps"][-1]["stopped"] == "timeout"

    def test_state_machine_turn_has_no_steps(self):
        view = steps.turn_view({"path": ["ReceiveInput", "AnalyzeIntent"], "tool_calls": [{"tool": "x"}]})
        assert view["engine"] == "fsm"
        assert view["steps"] == []
