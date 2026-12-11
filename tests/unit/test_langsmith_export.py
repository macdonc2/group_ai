"""What is sent to LangSmith: agent spans only, and only from work marked for export.

Spans are made on a private tracer provider and collected in memory; nothing leaves the process.
"""

import asyncio
import contextvars

import pytest
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

from agent_system.adapters.outbound.telemetry import otel
from agent_system.adapters.outbound.telemetry.otel import (
    AGENT_SCOPE,
    LangSmithSpanFilter,
    mark_for_langsmith,
)
from agent_system.composition_root.config import Settings


@pytest.fixture
def sent():
    """(tracer provider, exporter): a filter in front of an in-memory exporter."""
    def build(everyone: bool = False):
        exporter = InMemorySpanExporter()
        provider = TracerProvider()
        provider.add_span_processor(LangSmithSpanFilter(SimpleSpanProcessor(exporter), everyone=everyone))
        return provider, exporter
    return build


def _run(fn):
    """Run in a fresh context, so a mark made in one test is not seen by the next."""
    return contextvars.copy_context().run(fn)


def _names(exporter) -> list[str]:
    return [span.name for span in exporter.get_finished_spans()]


def test_nothing_is_sent_from_work_that_was_not_marked(sent):
    provider, exporter = sent()

    def work():
        with provider.get_tracer(AGENT_SCOPE).start_as_current_span("agent run"):
            pass
    _run(work)
    assert _names(exporter) == []


def test_a_marked_request_sends_its_agent_spans_and_nothing_else(sent):
    provider, exporter = sent()

    def work():
        mark_for_langsmith(True)
        agent = provider.get_tracer(AGENT_SCOPE)
        with (provider.get_tracer("opentelemetry.instrumentation.fastapi").start_as_current_span("POST /chat"),
              agent.start_as_current_span("agent run")):
            with provider.get_tracer("opentelemetry.instrumentation.sqlalchemy").start_as_current_span("SELECT"):
                pass
            with agent.start_as_current_span("chat some-model"):
                pass
    _run(work)
    assert _names(exporter) == ["chat some-model", "agent run"]


def test_an_ordinary_users_request_is_not_sent_but_everything_is_when_export_is_for_all(sent):
    def work(provider):
        mark_for_langsmith(False)                   # what the auth check does for a non-admin
        with provider.get_tracer(AGENT_SCOPE).start_as_current_span("agent run"):
            pass

    provider, exporter = sent()
    _run(lambda: work(provider))
    assert _names(exporter) == []
    provider, exporter = sent(everyone=True)
    _run(lambda: work(provider))
    assert _names(exporter) == ["agent run"]


def test_a_task_started_from_a_marked_request_is_sent_and_one_started_after_unmarking_is_not(sent):
    provider, exporter = sent()

    async def turn(name: str):
        with provider.get_tracer(AGENT_SCOPE).start_as_current_span(name):
            await asyncio.sleep(0)

    async def request():
        mark_for_langsmith(True)
        streamed = asyncio.create_task(turn("streamed reply"))      # inherits the mark
        mark_for_langsmith(False)                                    # as the eval-run route does
        eval_run = asyncio.create_task(turn("eval case"))
        await asyncio.gather(streamed, eval_run)

    asyncio.run(request())
    assert _names(exporter) == ["streamed reply"]


def test_a_span_that_ends_in_another_context_is_still_sent_once(sent):
    provider, exporter = sent()
    span = _run(lambda: (mark_for_langsmith(True), provider.get_tracer(AGENT_SCOPE).start_span("agent run"))[1])
    span.end()                                      # ended where nothing is marked
    assert _names(exporter) == ["agent run"]


def test_without_a_key_nothing_is_set_up_and_the_default_is_admins_only(monkeypatch):
    monkeypatch.setitem(otel._state, "langsmith", None)
    assert otel.setup_langsmith(api_key=None, project="p", endpoint="https://example.invalid") is False
    assert otel._state["langsmith"] is None
    for name in ("LANGSMITH_API_KEY", "LANGSMITH_EXPORT_FOR", "LANGSMITH_PROJECT"):
        monkeypatch.delenv(name, raising=False)
    settings = Settings(_env_file=None)
    assert settings.langsmith_api_key is None
    assert settings.langsmith_export_for == "superusers"


# -- one trace per turn ------------------------------------------------------------------------


@pytest.fixture
def turn_world(monkeypatch):
    """The process-wide tracer provider, swapped for a private one with the filter on it."""
    from agent_system.adapters.outbound.telemetry import trace as trace_module

    exporter = InMemorySpanExporter()
    provider = TracerProvider()
    provider.add_span_processor(LangSmithSpanFilter(SimpleSpanProcessor(exporter)))
    monkeypatch.setattr(trace_module, "_provider", provider)
    # A turn run in a test calls install_llm_capture(), which wires every pydantic-ai agent to
    # whatever provider is current, once per process. Done here it would bind them to this
    # private provider for good, and later tests would lose their model-call capture. Marking
    # it as already done for the length of the test leaves the real wiring to the real provider.
    monkeypatch.setattr(trace_module, "_installed", True)
    return provider, exporter


def _by_name(exporter) -> dict:
    return {span.name: span for span in exporter.get_finished_spans()}


def test_a_turn_is_one_trace_with_the_request_and_the_reply_on_top(turn_world):
    from agent_system.adapters.outbound.telemetry.trace import TurnTrace, bind_trace

    provider, exporter = turn_world

    def turn():
        mark_for_langsmith(True)
        trace = TurnTrace(user_input="what is on this weekend?")
        with bind_trace(trace, name="chat", thread="conv-1"):
            for agent in ("router", "writer"):
                tracer = provider.get_tracer(AGENT_SCOPE)
                with (tracer.start_as_current_span("agent run", attributes={"gen_ai.agent.name": agent}),
                      tracer.start_as_current_span("chat some-model", attributes={
                          "gen_ai.operation.name": "chat", "gen_ai.agent.name": agent})):
                    pass
            trace.finish(response="a market and a concert")
    _run(turn)

    spans = exporter.get_finished_spans()
    assert len({s.context.trace_id for s in spans}) == 1                     # everything in one trace
    top = _by_name(exporter)["chat"]
    assert top.parent is None
    assert top.attributes["gen_ai.prompt"] == "what is on this weekend?"
    assert top.attributes["gen_ai.completion"] == "a market and a concert"
    assert top.attributes["langsmith.is_root"] is True
    agents = [s for s in spans if s.name == "agent run"]
    assert {s.parent.span_id for s in agents} == {top.context.span_id}       # the agents hang off the turn
    assert sorted(s.attributes["langsmith.trace.name"] for s in agents) == ["router", "writer"]
    assert all("langsmith.is_root" not in s.attributes for s in spans if s is not top)
    model_calls = [s for s in spans if s.name == "chat some-model"]
    assert all("langsmith.trace.name" not in s.attributes for s in model_calls)   # a model call keeps its own name
    assert {s.attributes["langsmith.metadata.thread_id"] for s in spans} == {"conv-1"}   # on every run, children too


def test_a_turn_that_fails_still_reports_what_was_asked_and_why(turn_world):
    from agent_system.adapters.outbound.telemetry.trace import TurnTrace, bind_trace

    _, exporter = turn_world

    def turn():
        mark_for_langsmith(True)
        trace = TurnTrace(user_input="book it")

        def failing():
            with bind_trace(trace, name="chat"):
                trace.finish(error="RuntimeError: calendar down")
                raise RuntimeError("calendar down")

        with pytest.raises(RuntimeError, match="calendar down"):
            failing()
    _run(turn)
    top = _by_name(exporter)["chat"]
    assert top.attributes["gen_ai.prompt"] == "book it"
    assert top.attributes["langsmith.metadata.turn_error"] == "RuntimeError: calendar down"
    assert "langsmith.metadata.thread_id" not in top.attributes


def test_an_agent_under_an_http_request_span_is_marked_as_the_top_of_what_is_sent(sent):
    provider, exporter = sent()

    def work():
        mark_for_langsmith(True)
        with (provider.get_tracer("opentelemetry.instrumentation.fastapi").start_as_current_span("POST /chat"),
              provider.get_tracer(AGENT_SCOPE).start_as_current_span("agent run")):
            pass
    _run(work)
    (span,) = exporter.get_finished_spans()
    assert span.parent is not None                    # its real parent, the request span, is never sent
    assert span.attributes["langsmith.is_root"] is True


def test_binding_no_trace_opens_no_turn_and_an_unmarked_turn_sends_nothing(turn_world):
    from agent_system.adapters.outbound.telemetry.trace import TurnTrace, bind_trace, current_trace

    _, exporter = turn_world

    def work():
        with bind_trace(None):
            assert current_trace() is None
        with bind_trace(TurnTrace(user_input="hello"), name="chat") as bound:
            assert current_trace() is bound
        assert current_trace() is None
    _run(work)
    assert exporter.get_finished_spans() == ()


def test_a_reply_recorded_after_the_block_still_lands_on_the_turn(turn_world):
    """Every route calls finish() after its bind_trace block; the reply must not be lost."""
    from agent_system.adapters.outbound.telemetry.trace import TurnTrace, bind_trace

    _, exporter = turn_world

    def turn():
        mark_for_langsmith(True)
        trace = TurnTrace(user_input="where am I?")
        with bind_trace(trace, name="chat", thread="conv-2"):
            pass
        assert exporter.get_finished_spans() == ()          # still open: no reply yet
        trace.finish(response="at the market")
        trace.finish(response="at the market")              # a second finish changes nothing
    _run(turn)
    (top,) = exporter.get_finished_spans()
    assert top.attributes["gen_ai.completion"] == "at the market"
    assert top.attributes["gen_ai.prompt"] == "where am I?"


def test_a_turn_cut_short_reports_the_stand_in_reply_written_afterwards(turn_world):
    from agent_system.adapters.outbound.telemetry.trace import TurnTrace, bind_trace

    _, exporter = turn_world

    def turn():
        mark_for_langsmith(True)
        trace = TurnTrace(user_input="do everything")

        def cut_short():
            with bind_trace(trace, name="chat"):
                raise TimeoutError

        with pytest.raises(TimeoutError):
            cut_short()
        trace.finish(response="That took too long, so I stopped.", error="timeout")
    _run(turn)
    (top,) = exporter.get_finished_spans()
    assert top.attributes["gen_ai.completion"] == "That took too long, so I stopped."
    assert top.attributes["langsmith.metadata.turn_error"] == "timeout"


def test_a_caller_that_never_finishes_can_end_the_turn_with_the_block(turn_world):
    from agent_system.adapters.outbound.telemetry.trace import TurnTrace, bind_trace

    _, exporter = turn_world

    def turn():
        mark_for_langsmith(True)
        with bind_trace(TurnTrace(user_input="research this"), name="deep research", ends_with_block=True):
            pass
    _run(turn)
    assert len(exporter.get_finished_spans()) == 1


async def test_a_real_chat_turn_puts_the_reply_the_user_saw_on_the_turn(turn_world, monkeypatch):
    """Through the real turn entry point: the reply is recorded after the engine returns."""
    from agent_system.adapters.outbound.fsm import nodes, workflow
    from agent_system.adapters.outbound.fsm.state import AgentDependencies, WorkflowState
    from agent_system.domain.entities import Conversation, User

    _, exporter = turn_world

    async def reply_then_hang(self, ctx):
        ctx.state.response = "Here is your answer."
        await asyncio.sleep(5)

    async def on_event(event_type, node, message, data):
        pass

    monkeypatch.setattr(nodes.AnalyzeIntent, "run", reply_then_hang)
    user = User.create(email="turn@example.com", hashed_password="x")
    state = WorkflowState(user=user, conversation=Conversation.create(user_id=user.id))
    deps = AgentDependencies(llm_port=None, user_repository=None, conversation_repository=None, plan_repository=None,
                             knowledge_graph_port=None, event_callback=on_event, chat_engine="fsm", turn_timeout_s=0.05)
    mark_for_langsmith(True)
    try:
        result = await workflow.run_agent_workflow("hello", state, deps)
    finally:
        mark_for_langsmith(False)

    (top,) = [s for s in exporter.get_finished_spans() if s.name == "chat"]
    assert top.attributes["gen_ai.prompt"] == "hello"
    assert top.attributes["gen_ai.completion"] == result.response == "Here is your answer."
    assert top.attributes["langsmith.metadata.thread_id"] == str(state.conversation.id)
