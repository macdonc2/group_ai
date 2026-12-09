"""OpenTelemetry export: traces and metrics over OTLP to a Collector.

Off unless `OTEL_EXPORTER_OTLP_ENDPOINT` is set, so tests, evals and a bare
laptop run exactly as before. When on:

* one trace per request: the HTTP server span, each SQL statement, each
  outbound HTTP call, and pydantic-ai's agent / model / tool spans, all
  parented correctly because they share one tracer provider;
* metrics: request rate / errors / duration from the FastAPI instrumentation,
  token and cost histograms from pydantic-ai, and a count of agent turns by
  outcome;
* logs are *not* sent over OTLP. They stay JSON on stdout (collected by the
  cluster's log agent) and carry `trace_id`, which is what links a log line
  to its trace.

The app knows only "an OTLP endpoint". What happens next (sampling, removing
prompt text, which backend) is the Collector's job, so it can change without
a deploy of this service.

**LangSmith** is a second, separate destination (`setup_langsmith`), off unless
`LANGSMITH_API_KEY` is set. It receives only the agent spans (agent run, model
request, tool call) and the one span that stands for the whole turn
(`trace.bind_trace`), so each turn is a single run tree with the request and
the reply on top. It receives them only for requests that were marked for
export (`mark_for_langsmith`): by default an admin's own requests. Those spans carry the prompt, the answer and tool
results in full, and they leave for an outside service, which is why the
default is narrow and nothing is sent without a key.
"""

from __future__ import annotations

import contextvars
import logging
import os
from typing import Any

from opentelemetry.sdk.trace import SpanProcessor

from agent_system.adapters.outbound.telemetry.trace import TURN_SCOPE, current_thread

logger = logging.getLogger(__name__)

SERVICE_NAME = "agent-system-backend"
_state: dict[str, Any] = {"enabled": False, "turns": None, "langsmith": None}

AGENT_SCOPE = "pydantic-ai"  # the instrumentation scope pydantic-ai's spans are created under
# Whether the work running in this context may be sent to LangSmith. Set where the caller is
# identified; tasks started from there inherit it, anything else (startup, schedulers) does not.
_langsmith_ok: contextvars.ContextVar[bool] = contextvars.ContextVar("langsmith_export", default=False)


def telemetry_enabled() -> bool:
    return bool(_state["enabled"])


def setup_telemetry(app: Any, *, endpoint: str | None, environment: str) -> bool:
    """Wire exporters and instrument the app. Returns whether export is on."""
    if not endpoint:
        return False
    if _state["enabled"]:  # a second app in the same process (tests) reuses the providers
        _instrument_app(app)
        return True

    from opentelemetry import metrics, trace
    from opentelemetry.exporter.otlp.proto.http.metric_exporter import OTLPMetricExporter
    from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
    from opentelemetry.sdk.metrics import MeterProvider
    from opentelemetry.sdk.metrics.export import PeriodicExportingMetricReader
    from opentelemetry.sdk.resources import Resource
    from opentelemetry.sdk.trace.export import BatchSpanProcessor

    from agent_system.adapters.outbound.telemetry.trace import install_llm_capture, tracer_provider

    resource = Resource.create({
        "service.name": SERVICE_NAME,
        "service.version": os.environ.get("GIT_SHA") or "dev",
        "deployment.environment.name": environment,
    })
    base = endpoint.rstrip("/")

    # Traces: the provider the LLM capture already uses, so agent spans join
    # the request's trace instead of living in a private one.
    provider = tracer_provider(resource)
    provider.add_span_processor(BatchSpanProcessor(OTLPSpanExporter(endpoint=f"{base}/v1/traces")))
    trace.set_tracer_provider(provider)

    # Metrics: pushed every 30 s; the Collector exposes them to Prometheus.
    meter_provider = MeterProvider(
        resource=resource,
        metric_readers=[PeriodicExportingMetricReader(
            OTLPMetricExporter(endpoint=f"{base}/v1/metrics"), export_interval_millis=30_000,
        )],
    )
    metrics.set_meter_provider(meter_provider)
    _state["turns"] = metrics.get_meter(SERVICE_NAME).create_counter(
        "agent.turns", unit="{turn}", description="Agent turns completed, by source and outcome",
    )

    install_llm_capture(meter_provider=meter_provider)

    from opentelemetry.instrumentation.httpx import HTTPXClientInstrumentor

    HTTPXClientInstrumentor().instrument()
    _state["enabled"] = True
    _instrument_app(app)
    logger.info("OpenTelemetry export on", extra={"event": "telemetry_enabled", "endpoint": base})
    return True


def setup_langsmith(*, api_key: str | None, project: str, endpoint: str, export_for: str = "superusers",
                    exporter: Any = None) -> bool:
    """Send agent spans to LangSmith over OTLP. Returns whether export is on.

    `export_for="all"` sends every agent run; anything else sends only runs marked with
    `mark_for_langsmith`. `exporter` replaces the network exporter (tests).
    """
    if not api_key and exporter is None:
        return False
    if _state["langsmith"] is not None:  # a second app in the same process (tests) reuses it
        return True

    from opentelemetry.sdk.trace.export import BatchSpanProcessor, SimpleSpanProcessor

    from agent_system.adapters.outbound.telemetry.trace import install_llm_capture, tracer_provider

    if exporter is None:
        from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter

        exporter = OTLPSpanExporter(
            endpoint=f"{endpoint.rstrip('/')}/otel/v1/traces",
            headers={"x-api-key": api_key, "Langsmith-Project": project},
        )
        inner: Any = BatchSpanProcessor(exporter)
    else:
        inner = SimpleSpanProcessor(exporter)
    processor = LangSmithSpanFilter(inner, everyone=export_for.strip().lower() == "all")
    tracer_provider().add_span_processor(processor)
    install_llm_capture()
    _state["langsmith"] = processor
    logger.info("LangSmith export on", extra={"event": "langsmith_enabled", "project": project,
                                              "export_for": "all" if processor.everyone else "superusers"})
    return True


def mark_for_langsmith(allowed: bool) -> None:
    """Say whether agent runs started from the current context may be sent to LangSmith."""
    _langsmith_ok.set(bool(allowed))


class LangSmithSpanFilter(SpanProcessor):
    """Passes on only agent and turn spans, and only from contexts marked for export.

    The decision is made when a span starts, in the context that starts it, and remembered by
    span id until the span ends: a span may end in a different context from the one it began in.

    Three things LangSmith needs are added as the span starts:

    * the topmost span sent is marked as a root. Its real parent, when it has one, is the HTTP
      request span, which is never sent, and LangSmith drops a span whose parent it never saw;
    * an agent's span is named after the agent, not the generic "agent run";
    * every span carries the conversation id, which is how LangSmith lines turns up as a thread
      (it wants the id on child runs too, not only on the top one).
    """

    def __init__(self, inner: Any, *, everyone: bool = False) -> None:
        self.inner, self.everyone = inner, everyone
        self._wanted: set[int] = set()

    def on_start(self, span: Any, parent_context: Any = None) -> None:
        scope = getattr(span, "instrumentation_scope", None)
        if getattr(scope, "name", "") not in (AGENT_SCOPE, TURN_SCOPE) or not (self.everyone or _langsmith_ok.get()):
            return
        try:
            parent = getattr(span, "parent", None)
            if parent is None or parent.span_id not in self._wanted:
                span.set_attribute("langsmith.is_root", True)
            attrs = span.attributes or {}
            agent = attrs.get("gen_ai.agent.name") or attrs.get("agent_name")
            if agent and attrs.get("gen_ai.operation.name") != "chat":
                span.set_attribute("langsmith.trace.name", str(agent))
            thread = current_thread()
            if thread:
                span.set_attribute("langsmith.metadata.thread_id", thread)
        except Exception as exc:  # noqa: BLE001 - telemetry must never break a turn
            logger.debug("langsmith span labelling failed: %s", exc)
        self._wanted.add(span.context.span_id)
        self.inner.on_start(span, parent_context)

    def on_end(self, span: Any) -> None:
        if span.context.span_id in self._wanted:
            self._wanted.discard(span.context.span_id)
            self.inner.on_end(span)

    def shutdown(self) -> None:
        self.inner.shutdown()

    def force_flush(self, timeout_millis: int = 30000) -> bool:
        return bool(self.inner.force_flush(timeout_millis))


def _instrument_app(app: Any) -> None:
    from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor

    # Probes would otherwise be most of the traces.
    FastAPIInstrumentor.instrument_app(app, excluded_urls="/health")


def instrument_database(engine: Any) -> None:
    """Trace SQL statements on this engine (call once it exists)."""
    if not _state["enabled"]:
        return
    from opentelemetry.instrumentation.sqlalchemy import SQLAlchemyInstrumentor

    SQLAlchemyInstrumentor().instrument(engine=getattr(engine, "sync_engine", engine))


def record_turn(source: str, outcome: str) -> None:
    """Count one finished agent turn. `outcome` is a small fixed vocabulary
    (ok, error, step_limit, timeout): low cardinality, so safe as a label."""
    counter = _state["turns"]
    if counter is not None:
        counter.add(1, {"source": source, "outcome": outcome})


def annotate_current_span(**attributes: Any) -> None:
    """Put request-scoped facts (request ID, user ID) on the active span."""
    if not _state["enabled"]:
        return
    from opentelemetry import trace

    span = trace.get_current_span()
    if span.is_recording():
        for key, value in attributes.items():
            if value is not None:
                span.set_attribute(key, value)


def current_trace_ids() -> tuple[str, str] | None:
    """(trace_id, span_id) of the active span as hex, for log correlation."""
    if not _state["enabled"]:
        return None
    from opentelemetry import trace

    ctx = trace.get_current_span().get_span_context()
    if not ctx.is_valid:
        return None
    return f"{ctx.trace_id:032x}", f"{ctx.span_id:016x}"


def shutdown_telemetry() -> None:
    """Flush what is buffered so the last requests before a restart aren't lost."""
    if _state["langsmith"] is not None:
        try:
            _state["langsmith"].shutdown()
        except Exception as exc:  # noqa: BLE001
            logger.debug("langsmith shutdown: %s", exc)
    if not _state["enabled"]:
        return
    from opentelemetry import metrics, trace

    for provider in (trace.get_tracer_provider(), metrics.get_meter_provider()):
        try:
            provider.shutdown()  # type: ignore[attr-defined]
        except Exception as exc:  # noqa: BLE001
            logger.debug("telemetry shutdown: %s", exc)
