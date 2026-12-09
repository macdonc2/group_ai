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
