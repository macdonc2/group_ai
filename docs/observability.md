# Observability

How the app reports what it is doing, and why it is built this way.

## What runs where

| | Production (AKS) | Local |
|---|---|---|
| Request IDs, JSON logs, access log | yes | yes (`LOG_FORMAT=json`) |
| Readiness check (`/health/ready`) | yes | yes |
| OpenTelemetry traces and metrics | **off** (no endpoint configured) | on, when `OTEL_EXPORTER_OTLP_ENDPOINT` is set |
| Collector, Prometheus, Tempo, Loki, Grafana | not installed | `infra/observability/docker-compose.yml` |
| Uptime check and alerts | scheduled GitHub workflow + `/health/alerts` | run `scripts/prod_monitor.py --dry-run` |

Production has no telemetry backend on purpose; see [Why the stack is not in the cluster](#why-the-stack-is-not-in-the-cluster).

## Architecture

```mermaid
flowchart LR
    subgraph app["Backend (FastAPI)"]
        mw["Request middleware<br/>request ID, access log"]
        otel["OpenTelemetry SDK<br/>FastAPI · SQLAlchemy · httpx · pydantic-ai"]
        cap["TurnTrace capture<br/>(span processor)"]
        logs["JSON logs on stdout<br/>request_id · user_id · trace_id"]
    end
    db[("App database<br/>turn_traces")]
    col["OpenTelemetry Collector<br/>redact · batch · route"]
    tempo[("Tempo<br/>traces")]
    prom[("Prometheus<br/>metrics")]
    loki[("Loki<br/>logs")]
    graf["Grafana"]

    otel -- "same spans" --> cap --> db
    otel -- "OTLP/HTTP" --> col
    logs -- "log files" --> col
    col --> tempo
    col -- "scraped" --> prom
    col --> loki
    tempo --> graf
    prom --> graf
    loki --> graf
```

Three signals, each answering a different question:

- **Metrics** (Prometheus): *is something wrong, and how much?* Cheap, aggregated, good for dashboards and alerts.
- **Traces** (Tempo): *where did this one request spend its time, and what did it call?* One tree per request: HTTP span → SQL statements → agent run → model calls → tool calls.
- **Logs** (Loki): *what exactly happened?* The detail, found by request ID or trace ID.

They are joined by IDs: a metric spike leads to a slow trace, the trace's ID finds its log lines, and a log line's `trace_id` leads back to the trace.

## The pieces

| Piece | File | What it does |
|---|---|---|
| Request context | `src/agent_system/adapters/inbound/api/observability.py` | Request ID per request, access log, JSON formatter, log filter that stamps every line |
| Export | `src/agent_system/adapters/outbound/telemetry/otel.py` | Tracer and meter providers, OTLP exporters, auto-instrumentation. Off without an endpoint |
| LLM capture | `src/agent_system/adapters/outbound/telemetry/trace.py` | Span processor that copies model calls into the per-turn trace shown in the Evals tab |
| Health | `src/agent_system/adapters/inbound/api/main.py` | `/health` (liveness), `/health/ready` (readiness) |
| Collector pipeline | `infra/observability/otel-collector.yaml` | Receives OTLP and log files; redacts; routes to Tempo, Prometheus, Loki |
| Dashboard | `infra/observability/grafana/dashboards/overview.json` | Rate, errors, latency, refusals, tokens, agent turns, recent warnings |

## Run it locally

```bash
docker compose -f infra/observability/docker-compose.yml up -d
OTEL_EXPORTER_OTLP_ENDPOINT=http://localhost:4318 LOG_FORMAT=json make backend 2>&1 | tee infra/observability/logs/backend.log
```

Grafana is at http://localhost:3000 (no login locally). The dashboard is *Agent System: overview*. In **Explore**:

- Tempo: paste a `trace_id` from any log line.
- Loki: `{service_name="agent-system-backend"} | status >= 400`
- Prometheus: `sum(rate(http_server_duration_milliseconds_count[5m])) by (http_target, http_status_code)`

Without the stack, production logs answer the same questions with `jq`:

```bash
# every refused request in the last hour
kubectl logs deploy/agent-system-backend -n agent-system --since=1h | jq -c 'select(.status == 401 or .status == 403 or .status == 429)'
# everything that happened in one request
kubectl logs deploy/agent-system-backend -n agent-system --since=1h | jq -c 'select(.request_id == "<id from the X-Request-ID header>")'
```

## Configuration

| Variable | Default | Meaning |
|---|---|---|
| `LOG_FORMAT` | `auto` | `json`, `text`, or `auto` (JSON when deployed) |
| `OTEL_EXPORTER_OTLP_ENDPOINT` | unset | Collector's OTLP/HTTP address. Unset means no export |
| `APP_ENV` | `development` | `production` is implied when running in Kubernetes |
| `LANGSMITH_API_KEY` | unset | Turns on export of agent traces to LangSmith. Unset means none are sent |
| `LANGSMITH_PROJECT` | `agent-app` | LangSmith project the traces go to |
| `LANGSMITH_ENDPOINT` | `https://api.smith.langchain.com` | LangSmith API address |
| `LANGSMITH_EXPORT_FOR` | `superusers` | `superusers`: only an admin's own requests. `all`: every user's |

## Design decisions

### Why does the app only know "an OTLP endpoint"?

The app emits telemetry in one vendor-neutral format and has no idea where it ends up. The Collector decides: which backend, what to drop, what to sample. Three consequences:

- **Changing backend is a config change, not a code change.** Tempo today, Datadog or Grafana Cloud tomorrow, by editing an exporter in `otel-collector.yaml`. The service is not rebuilt.
- **Policy lives in one place.** Redaction and sampling apply to every service that sends to the Collector, instead of being re-implemented in each.
- **The app is protected from the backend.** The SDK hands spans to a batch processor and returns; if Tempo is slow or down, the Collector buffers or drops, and request latency is unaffected.

The cost is one more thing to run and one more hop.

### How do a request ID, a trace ID and a log line tie together?

- The **request ID** is created by our middleware (or accepted from `X-Request-ID` if it is short and plain). It is returned to the client in the response header and in the body of a 500. It is the ID a *person* quotes: "it failed, request `ab12…`".
- The **trace ID** is created by OpenTelemetry when the server span starts. It is the ID the *tools* use, and with W3C `traceparent` headers it would follow the request into other services.
- A logging filter stamps **every log line** written during the request with both, plus the user ID once the token is checked. It reads them from a context variable, so no function has to pass them along. Background tasks started by a request inherit the context, so their lines carry the same IDs.
- The request ID is also set as a span attribute (`app.request_id`), so a support-style lookup by request ID finds the trace too.

Without tracing configured (production today), the request ID alone does the correlation.

### Why strip prompts in the Collector and not in the app?

Prompts, model output and tool payloads are user content and should not sit in a general-purpose tracing backend that more people and tools can read. But the app itself *needs* that content in-process: the span processor that builds the Evals-tab trace reads it from the same spans. So:

- pydantic-ai keeps recording content on spans;
- the in-app capture reads it and stores a clipped copy in the app database, behind the admin-only Evals routes;
- the Collector's `attributes/drop_llm_content` processor deletes those attributes before anything is exported.

Doing it in the Collector also means the rule is enforced regardless of what any one service forgets, and can be tightened without a deploy. The trade-off: content does travel from the app to the Collector, so that hop must stay inside the cluster. The same pipeline removes query strings from outbound URLs, which can hold search terms and API keys.

### Why does readiness check Postgres but only report Neo4j?

Liveness and readiness trigger different actions, so they must test different things:

- **Liveness** (`/health`) failing makes Kubernetes *restart the pod*. A restart cannot fix a database that is down, so liveness checks nothing but "the process answers". Tying it to a dependency turns a database blip into a restart loop.
- **Readiness** (`/health/ready`) failing *takes the pod out of the load balancer*. That is right when the pod cannot do useful work: without Postgres nobody can even sign in.

Neo4j is different in kind: chat degrades without the knowledge graph but still works, and so does everything else. With a single replica, failing readiness on Neo4j would turn a partial outage into a total one. So it is reported in the response body (and logged as `dependency_down`) for humans and alerts, but does not change the status code. Each probe has a 2-second deadline so a hung dependency cannot hang the health check.

### Why is user ID on traces and logs but not a metric label?

Cost scales differently:

- A **metric** is stored as one time series per unique combination of label values. Labels must come from small fixed sets (route template, status code, model name, turn outcome). A label with one value per user multiplies every series by the number of users; this is the classic way to exhaust a Prometheus server's memory. It is why the route label is `/conversations/{conversation_id}` and never the raw path.
- A **trace** or **log line** is stored once per event. An extra field on it costs a few bytes and nothing else, so high-cardinality values (user ID, request ID, conversation ID) belong there.

So the workflow is: metrics say *that* something is wrong and for which route; traces and logs say *for whom*.

## Other decisions worth knowing

- **Sampling.** Everything is kept: traffic is tiny. At volume the Collector would do *tail* sampling (decide after the trace is complete: keep all errors and slow traces, a percentage of the rest). Head sampling in the SDK is cheaper but decides before knowing whether the request was interesting. Agent traces are long, which makes this matter sooner than for a CRUD API.
- **Logs are not sent over OTLP.** They stay JSON on stdout, the Kubernetes convention: the app does not depend on a log backend being up, and `kubectl logs` always works.
- **The access log skips successful health probes** (they arrive every few seconds) but logs failed ones.
- **Refusals are warnings.** 401, 403 and 429 log at WARNING and have their own dashboard panel: they are the security-relevant events.
- **No emails in logs.** Lines identify users by ID.
- **Pure ASGI middleware**, not `BaseHTTPMiddleware`, so streaming responses and WebSockets pass through unbuffered.
- **One tracer provider.** The LLM capture and the exporter share it, so agent spans are children of the HTTP span rather than a separate trace.

## LangSmith

Agent traces can also be sent to LangSmith, for reading turns as run trees and conversations as threads. It is separate from the OTLP export above and works without it. It is off unless `LANGSMITH_API_KEY` is set; in the cluster the key comes from an optional secret, `langsmith-secrets`.

**What is sent.** Only agent work: the agent, model-call and tool spans that pydantic-ai creates, and one span per turn that this app creates. HTTP and SQL spans are never sent. Because these spans carry prompts and replies, export is limited by default to requests made by a superuser; other users' turns stay in the app. Eval runs are not sent.

**One trace per turn.** `bind_trace` (`telemetry/trace.py`) opens a span for the whole turn, named after the feature (`chat`, `journal`, `recipes`, `graph question`, `deep research`). Agent runs nest under it and are named after their agent. The turn's span carries:

| On the top run | From |
|---|---|
| Input | the person's message |
| Output | the reply they saw, or the stand-in reply when a turn was cut short |
| `thread_id` | the conversation id, also set on every nested run; LangSmith's Threads view groups turns by it |
| `prompt_version`, `tool_version`, `git_sha` | the wording and build the turn ran with ([prompts.md](prompts.md#versioning)) |
| `turn_error` | why the turn stopped, when it did not end normally |

Two details that are easy to get wrong:

- **The reply is recorded after the turn's code block ends.** Every route calls `trace.finish(response=...)` once the engine has returned. So the turn's span stays open when its block exits and `finish()` closes it; ending it with the block sent an empty output. A caller that never calls `finish()` passes `ends_with_block=True` (deep research does).
- **The top span is marked as a root.** Its real parent is the HTTP request span, which is not sent, and LangSmith drops a span whose parent it never received.

Not checked: running the general OTLP export and LangSmith at the same time against a real backend.

## Uptime check and alerts

Production has no metrics service (see the next section for why), so alerting is built from two things that cost nothing: the turn records the app already stores, and a scheduled GitHub Actions workflow.

```
GitHub Actions, every 10 minutes (.github/workflows/monitor.yml)
        │  scripts/prod_monitor.py
        ├── GET /health/ready    is the site up?            (3 tries, 20 s apart)
        └── GET /health/alerts   is the agent in trouble?   (the app judges its last hour of turns)
        │
        ▼
one GitHub issue labelled `prod-alert`, assigned to the repository owner
   opened when something is wrong · commented when the problem changes · closed on recovery
```

**Why two questions.** Readiness says the process and the database are up. It cannot see every chat failing, the model account running out of credits, or spend running away, because the API answers 200 through all of those. On 2026-11-15 the OpenAI credits ran out and nothing noticed; `/health/alerts` is the check for that.

**What `/health/alerts` checks** (`application/services/alerts.py`), over the last 60 minutes of `turn_traces`:

| Code | Fires when | Setting |
|---|---|---|
| `no_credits` | **One** turn was refused by the model provider for lack of credits | |
| `key_rejected` | **One** turn was refused because the provider rejected the API key | |
| `model_unreachable` | At least 2 turns used no model tokens, and they are at least half of all turns (and neither rule above already explains it) | |
| `turn_failures` | At least 3 turns ended in an error, a timeout or the step limit, and they are at least 30% of turns | `ALERT_FAILED_TURNS_MIN`, `ALERT_FAILED_SHARE` |
| `slow_turns` | At least 3 successful turns and their p95 is over 120 s | `ALERT_P95_MS` |
| `spend_hour` | Model spend in the last hour is over $5 | `ALERT_SPEND_HOUR_USD` (0 = off) |
| `spend_day` | Model spend in the last 24 hours is over $20 | `ALERT_SPEND_DAY_USD` (0 = off) |

**Which build made a turn.** Each saved trace carries `build`: the deployed commit (`GIT_SHA`), one digest over the wording of every tool the model was offered ([Tool wording](ci.md#tool-wording)) and, since 2026-12-10, one over the wording of every system prompt ([Prompt wording](ci.md#prompt-wording), [prompts.md](prompts.md#versioning)). Turns from before and after a change can be told apart without matching timestamps to deploys. Traces saved before 2026-12-04 have no `build`.

**Answering, but badly: the per-turn checks.** The rules above look at how a turn ended. They cannot see an agent that answers every time and answers badly, such as a search provider returning nothing. So every turn is also checked in code when its trace is saved (`evals/turn_checks.py`), and the result is stored in `turn_checks`: one row per turn with its flags (`turn_error`, `tool_failed`, `search_empty`, `search_ungrounded`) and the counts needed for rates. No model is called. Turns stored before the checks existed are checked once at startup, keeping their own dates.

`/health/alerts` reads the last 24 hours of that table (`evaluate_quality`). A day, not an hour, because an hour of a small app holds too few searches for a share to mean anything.

| Code | Fires when |
|---|---|
| `search_empty` | At least 5 web searches, and at least 30% of them returned no results |
| `tool_failures` | At least 3 tool calls reported failure, and they are at least 20% of all tool calls |
| `search_ungrounded` | At least 3 turns searched for a number the model was not given |

A flag is a reason to read a turn, not a verdict: the search check has known false flags and misses. The review queue's default order, "Flagged first", lists flagged conversations ahead of a shuffle of the rest, so the likeliest failures are read first and the rest is still a fair sample.


Every count-based rule has a minimum count as well as a share. This is a single-user app: an hour may hold three turns, and a share alone would fire on one bad turn out of one.

`no_credits` and `key_rejected` are the exception, and fire on a single turn. The provider states the reason, the condition does not fix itself, and it stops every model feature, so waiting for a second or third failure only delays the page. The cause is read from the provider's status and error code when a turn fails (`llm/failures.py::failure_cause`) and stored on the turn's trace as `error_cause`.

They exist because of a miss. On 2026-11-26 the credits ran out in the middle of a turn. That hour held four turns: two good, one that failed after using tokens, and one that failed with none. `model_unreachable` needed two turns without tokens and saw one; `turn_failures` needed three failures and saw one. Nothing fired. With the cause recorded, the same hour alerts on the first refused turn.

Covered: the single-loop chat, the journal and recipe pitches, which share the failure handling. Not covered: the state-machine chat engine, Deep Research and dish pictures, which fail through their own paths and are still caught only by the count-based rules.

The endpoint always returns 200 with `status: ok` or `alerting`, so a monitor can tell "down" (no answer) from "up and alerting". It needs no login, like the other health endpoints, so it returns alert codes and fixed descriptions only. The numbers behind an alert are logged as an `alert_firing` event:

```bash
kubectl -n agent-system logs deploy/agent-system-backend --since=2h | grep alert_firing
```

**What the monitor adds from outside:** `site_down` (no answer after three tries), `not_ready` (readiness returned an error, with which dependency), and `alerts_unreadable`.

**How you hear about it.** The workflow keeps one issue in step with the state. Opening, changing and closing it each send GitHub's normal notification email to the assignee. While nothing changes it does nothing, so a two-hour outage is two emails (opened, recovered), not twelve. Make sure GitHub notifications for the repository reach an inbox you read.

**Limits, stated plainly.**

- GitHub runs schedules late under load, often by 5 to 20 minutes, so detection takes 10 to 30 minutes. This is a personal-app alarm, not a pager.
- GitHub switches a schedule off after 60 days with no activity in the repository. A commit or a manual run turns it back on.
- If GitHub is down, nothing checks.
- The alert rules only see chat, group and journal turns. Deep Research spend and failures, HTTP error rates and refused logins are not covered; those need request metrics.
- The daily Houston events job (a different app) is not covered. It fails silently today.
- Spend is priced from token counts at list prices, so it is an estimate.

**Try it.** `python3 scripts/prod_monitor.py --url https://agent.macdonml.com --dry-run` prints what the monitor sees without touching GitHub. The workflow can also be run by hand from the Actions tab.

## What to alert on if a metrics backend is added

The list above is what the turn records can answer. With request metrics these become possible too:

- Server error ratio above 1% for 10 minutes.
- p95 latency of non-streaming routes above a threshold.
- A sharp rise in refused requests (credential stuffing, or a broken client).

## Why the stack is not in the cluster

Measured in November 2026: the cluster is two `Standard_B2s` nodes with about 2.8 GB of allocatable memory each, at 62% and 76% in use (Neo4j alone reserves 2 GB). A Prometheus + Loki + Tempo + Grafana + Collector stack was estimated at 1.7–2 GB under real load, which does not fit without risking eviction of the app.

Options considered:

| Option | Cost | Outcome |
|---|---|---|
| Dedicated 8 GB monitoring node pool (`Standard_B2as_v2`), tainted | about $62/month plus disks | Right layout; not worth it for a personal app |
| Third `B2s` node | about $36/month plus disks | Fits only with tight limits and short retention |
| Collector in-cluster, Grafana Cloud free tier as backend | $0 | Same pipeline; telemetry leaves Azure. The fallback if production telemetry is wanted |
| Stack local only, structured logs in production | $0 | **Chosen** |

A node pool can be created for a few days and deleted if a live production demo is ever needed.
