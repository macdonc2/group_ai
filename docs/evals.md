# Evals and tracing

The eval harness measures how the agent behaves. It covers:
- routing, tool selection, memory retrieval and entity resolution;
- end-to-end task completion;
- behaviour when tools fail, and when web text tries to give orders;
- production failures that must not come back;
- Deep Research source quality and synthesis groundedness;
- latency and cost for all of the above.

It runs two ways: against **seeded synthetic users**, where the right answer is known, and against **your real conversations**, which are judged with rubrics or read by you in the Review screen. Results, failure analyses and a view of every turn are in the **Evals** tab. The tab is visible to superusers only.

**To work through a fix step by step, start with [improvement-loop.md](improvement-loop.md).** This page is the reference. If you have ten minutes, read [How it fits together](#how-it-fits-together) and [Design choices and trade-offs](#design-choices-and-trade-offs).

Contents:
- [How it fits together](#how-it-fits-together)
- [Design choices and trade-offs](#design-choices-and-trade-offs)
- [Turn tracing](#turn-tracing)
- [Suites and cases](#suites-and-cases)
- [Incident regressions and frozen data](#incident-regressions-and-frozen-data)
- [Tool fault injection](#tool-fault-injection)
- [Scoring](#scoring)
- [Judges and rubrics](#judges-and-rubrics)
- [Uncertainty: intervals, consistency, paired comparison](#uncertainty-intervals-consistency-paired-comparison)
- [Checking the graders against a person](#checking-the-graders-against-a-person)
- [Checking the graders before trusting them](#checking-the-graders-before-trusting-them)
- [Reading real turns: error analysis](#reading-real-turns-error-analysis)
- [From a failure mode to an evaluator](#from-a-failure-mode-to-an-evaluator)
- [Evaluating real conversations](#evaluating-real-conversations)
- [Failure analysis](#failure-analysis)
- [Running evals](#running-evals)
- [The Evals tab](#the-evals-tab)
- [Latency and cost](#latency-and-cost)
- [Configuration](#configuration)
- [Storage](#storage)
- [API](#api)
- [Extending](#extending)
- [Worked example: a new suite and a new evaluator](#worked-example-a-new-suite-and-a-new-evaluator)
- [Operations and known issues](#operations-and-known-issues)
- [Testing the harness](#testing-the-harness)
- [Glossary](#glossary)

Every example on this page is invented. The repository is public, so no example holds text from a real conversation.

---

## How it fits together

A run takes a suite of cases, plays each one through the real chat engine as a throwaway user, grades what happened, and stores the result.

```mermaid
flowchart TD
    subgraph Inputs
        DS["Suite file<br/>evals/datasets/*.yaml"]
        RC["Your real conversations<br/>messages + turn_traces"]
    end

    subgraph Run["One attempt at one case"]
        SEED["Seed a throwaway user<br/>Neo4j + SQL · evals/seed.py"]
        FIX["Fixtures and planned faults<br/>web, events, calendar, tool failures"]
        ENG["Real chat engine<br/>state machine or tool loop"]
        TR["TurnTrace per turn<br/>path, tool calls, retrievals, model calls, cost"]
        SEED --> ENG
        FIX --> ENG
        ENG --> TR
    end

    subgraph Grade
        SC["Code checks<br/>evals/scorers.py"]
        JU["Model judges with rubrics<br/>evals/judges.py · optional"]
    end

    DS --> SEED
    DS --> FIX
    TR --> SC
    TR --> JU
    RC --> JU
    SC --> RES[("eval_case_results<br/>one row per attempt")]
    JU --> RES
    RES --> SUM["Run summary · eval_runs<br/>pass rate, interval, consistency,<br/>gate, latency, cost"]
    SUM --> FA["Failure analysis<br/>grouped by tag, written by a model"]
    SUM --> OUT["Evals tab · CLI · API"]
    FA --> OUT
    RC --> REV["Review screen<br/>a person reads and names failures"]
    REV --> OUT
```

The same thing as a sequence, for one attempt at one case:

```mermaid
sequenceDiagram
    participant R as Runner
    participant DB as SQL + Neo4j
    participant E as Chat engine
    participant T as Tools
    participant S as Scorers
    participant J as Judges

    R->>DB: seed user, people, pets, places, past messages
    loop each turn in the case
        R->>E: run_agent_workflow(text) with a new TurnTrace
        E->>T: tool call (through run_tool)
        Note over T: a fixture or a planned fault<br/>may answer instead of the real tool
        T-->>E: result
        E-->>R: reply + trace
    end
    R->>DB: read the knowledge graph (only if the case checks it)
    R->>S: case, last trace, reply, graph snapshot
    S-->>R: one Score per thing the case asserts
    opt a judge is selected
        R->>J: rubric + transcript, trace and seed as text
        J-->>R: 1 to 5 per dimension, with a reason
    end
    R->>DB: delete the user (always, in a finally block)
    R->>DB: store the attempt in eval_case_results
```

Four things about this shape matter more than the rest:

1. **The engine under test is the real one.** The runner calls `run_agent_workflow`, the same function a chat request calls. Nothing about the agent is mocked. Only the outside world can be replaced, and only at its edge (see [Incident regressions and frozen data](#incident-regressions-and-frozen-data)).
2. **The trace is the evidence.** Scorers and judges do not watch the agent run. They read the `TurnTrace` it left behind, which is the same record a production turn stores. A check written for an eval can therefore run over real conversations too.
3. **Grading is in two layers.** Code checks always run. Model judges are optional and add an opinion on what code cannot read.
4. **Each attempt is stored as it lands.** A run that is interrupted keeps what it finished.

| Piece | Where |
|---|---|
| Turn tracing | `adapters/outbound/telemetry/trace.py`, `fsm/workflow.py`, `fsm/state.py` |
| The loop engine's readable steps | `adapters/outbound/telemetry/steps.py` |
| Datasets | `src/agent_system/evals/datasets/*.yaml`, schema in `evals/schema.py` |
| Seeding and teardown | `evals/seed.py` |
| Runner (suites and conversations), run guards | `evals/runner.py` |
| Frozen web, events and calendar data | `evals/web_fixture.py`, `evals/world_fixture.py` |
| Planned tool failures | `evals/tool_faults.py` |
| Real-conversation loader | `evals/conversations.py` |
| Deterministic scorers | `evals/scorers.py` |
| Judges and rubrics | `evals/judges.py`, `evals/rubrics/*.md` |
| Failure analysis | `evals/failure_analysis.py` |
| Intervals, consistency, paired comparison | `evals/stats.py` |
| Baseline carried in a file (for CI) | `evals/baseline_file.py` |
| Human labels and grader calibration | `evals/calibration.py`, table `eval_human_labels` |
| Trace review (error analysis) | `evals/trace_review.py`, `evals/review_rubrics.yaml`, tables `conversation_reviews`, `trace_reviews`, `review_marks` (tags, verdicts per criterion), `review_diagnoses` (the drill-down on a failed multi-turn conversation) |
| Corrected rate for a grader | `evals/true_rate.py` |
| Evaluators built from failure modes | `evals/search_grounding.py`, suite `failure_modes` |
| Checking the graders themselves | `evals/grader_check.py`, `evals/reference_check.py` |
| Run fingerprints and case history | `evals/provenance.py` |
| Graph explorer evals (separate, see [graph-explorer.md](graph-explorer.md)) | `evals/graph_qa.py`, `evals/graph_fixtures/graph_qa.yaml` |
| CLI | `evals/__main__.py` (`python -m agent_system.evals`) |
| API | `adapters/inbound/api/routes/evals.py` (`/api/v1/evals`) |
| Tables | `adapters/outbound/persistence/eval_models.py` |
| UI | `frontend/src/components/evals/`, `frontend/src/stores/evalStore.ts` |
| CI workflow for live runs | `.github/workflows/evals.yml`, described in [ci.md](ci.md#live-evals) |

---

## Design choices and trade-offs

Each row is a decision the harness makes, the alternative it turned down, and what the decision costs. The linked section has the detail.

| Decision | Why | What it costs |
|---|---|---|
| **Code checks first, a model judge second.** A case passes or fails on code checks whenever one can express the requirement ([Scoring](#scoring)). | A code check gives the same verdict every run, costs nothing, and can be read line by line. It can also run on every commit and over every stored conversation. | Code reads words, not meaning. `must_mention: ["750"]` passes a wrong reply that happens to contain 750. The checks are narrow on purpose and each suite says what it does not show. |
| **A judge only where meaning matters**, and never in a hard gate ([Judges and rubrics](#judges-and-rubrics)). | "Was this plan usable" has no fixed wording. A rubric with anchors is the least bad way to score it. | A judge is a model: it costs money, varies between runs, and is unvalidated until compared with a person ([calibration](#checking-the-graders-against-a-person)). |
| **A judge scores 1 to 5 on several dimensions**, then a threshold on the mean turns that into pass or fail. | The dimensions say *what* was weak, which a single pass/fail hides. | A mean can hide one bad dimension behind four good ones. A dimension at 2 or below is tagged for that reason. Pass/fail judges for one failure each are simpler to calibrate, and are the plan for new judges. |
| **One attempt per case by default; repeats on request** ([Uncertainty](#uncertainty-intervals-consistency-paired-comparison)). | One attempt is the cheapest look. Repeats multiply the bill. | A case that passes two times in three looks fine two runs in three. Use `--repeats 3` before claiming something is fixed or reliable. |
| **Every pass rate carries a 95% interval.** | 9 of 10 sounds like 90%. The interval (60% to 98%) says how little ten cases can tell you. | The interval is wide on small suites and people stop reading it. The remedy is more cases. |
| **Runs are compared case by case, not by pass rate.** | Two runs of one suite share their cases. Asking "did the same cases get better or worse" removes the noise of which cases happen to be hard. | On a 10-case suite about six cases must move the same way before the verdict is "better" or "worse". Small real changes are reported as "no clear difference". Read the list of cases that changed. |
| **Suites built from real failures are a hard gate, not a rate** ([incidents](#incident-regressions-and-frozen-data)). | One returning bug among five passes is 83%, which looks healthy. A gate fails on one. | A gate must be deterministic and stable, so it can only hold cases with frozen data and no judge. |
| **The outside world is frozen at its edge.** Web pages, events and calendar entries can be replaced by fixtures. | A case about "today's events" must give the same answer every day it runs. | A fixture does not notice when the real service changes its format. |
| **Synthetic users with known memories.** | A memory question can only be graded if the truth is known. Seeding it makes the truth part of the case. | A seeded user has about ten facts. Retrieval is never crowded the way it is in a real account. |
| **Real conversations are judged without ground truth, or read by a person.** | They are the only source of failures nobody thought of. | No known answer, so only rubrics apply, and one person's reading is not a failure rate. |
| **One set of cases for both chat engines**, with expectations translated for the loop ([Scoring](#how-expectations-are-translated-for-the-loop-engine)). | Two sets of cases would drift, and the engines could not be compared. | Checks that only exist on the state machine (`intent`, `route`) are skipped on the loop, so some cases assert little there. |
| **The graders are tested like code** ([grader checks](#checking-the-graders-before-trusting-them)). | A case that an empty reply passes inflates the pass rate without measuring anything. | Each wording-checked case needs a hand-written reference reply. |
| **Each run records what it was graded against** ([fingerprints](#run-fingerprints)). | Otherwise an edited case reads as a change in the agent. | A fingerprint does not cover the app's prompts or the model behind an alias. |
| **Runs stop themselves** on a spend cap or a dead model ([guards](#guards-on-a-run)). | A run with no credits scores every case as a failure. Saved as a baseline, that poisons later comparisons. | A run can end slightly over the cap, because cases already started are allowed to finish. |

**How to say it in one breath.** Trace everything; grade the trace in code where you can and with a calibrated judge where you cannot; treat every number as an estimate with an interval; compare runs on the cases they share; gate releases on real past failures; and test the graders before trusting what they say.

---

## Turn tracing

Every agent turn records a `TurnTrace`, whether it comes from a chat, a group chat, the journal's side conversation, a recipe pitch, a graph question or an eval. The trace is the one record that the chat panel, the Evals tab, the scorers, the judges and the alerts all read.

### What a trace holds

```mermaid
classDiagram
    class TurnTrace {
        user_input
        response
        error, error_cause
        total_ms
        path
        usage, judge_usage
        context
    }
    class NodeSpan {
        node, seq
        start_ms, end_ms, duration_ms
        input_tokens, output_tokens
        llm_ms, cost_usd
    }
    class Decision {
        node, predicate
        result, next
        inputs
    }
    class Retrieval {
        source, query, params, total
        hits: rank, id, name, content, score, used_in_prompt
    }
    class ToolCall {
        tool, arguments
        result, success
        duration_ms
    }
    class LLMCall {
        node, agent, model
        input, output, cached tokens
        duration_ms, cost_usd
        input_preview, output_preview
        role: system or judge
    }
    class EmbeddingCall {
        model, tokens
        duration_ms, cost_usd
    }
    class Step {
        id, kind, status
        t_ms, duration_ms
        loop engine only
    }
    class Event {
        type, node, message, data
    }
    TurnTrace "1" --> "*" NodeSpan : spans
    TurnTrace "1" --> "*" Decision : decisions
    TurnTrace "1" --> "*" Retrieval : retrievals
    TurnTrace "1" --> "*" ToolCall : tool_calls
    TurnTrace "1" --> "*" LLMCall : llm_calls
    TurnTrace "1" --> "*" EmbeddingCall : embedding_calls
    TurnTrace "1" --> "*" Step : steps
    TurnTrace "1" --> "*" Event : events
```

| Field | What it holds |
|---|---|
| `user_input`, `response` | The message and the reply. The reply is kept up to 20,000 characters. |
| `path`, `spans` | Every node visit in order, with start, end and duration. ReAct loops appear as repeated visits. Each span also carries the tokens, LLM time and cost of that visit. |
| `decisions` | The **named predicate** behind each branch, with its result, the next node and its inputs. Recorded with `AgentDependencies.decide(...)`. |
| `retrievals` | One record per lookup: what was asked, how many items came back (`total`), and the items in the order they came back, each with its `rank` (1 is first), `score` where there is one, and `used_in_prompt`. Covers the automatic lookups (`semantic_search`, `graph_suggestions`, `entity_lookup`, `intent_memory`, `plan_entity_lookup`, `home_area`) and every tool that fetches text (`tool:recall_about_topic`, `tool:recall_from_period`, `tool:web_search`, `tool:read_webpage`, `tool:search_internal_docs`, `tool:read_journal`, `tool:search_cookbook`, `tool:search_web`, the memory lists `tool:list_entities` / `tool:list_known_people` / `tool:list_pets` / `tool:list_locations` / `tool:get_user_preferences`, `tool:get_upcoming_events`, `tool:get_houston_events`, `tool:recall_group_topic`, and the graph explorer's `tool:search_nodes`, `tool:get_node` and `tool:traverse`). A lookup that found nothing is recorded with no items; a tool that failed is not. At most 25 items per lookup are kept, 600 characters each. See [What was fetched, item by item](#what-was-fetched-item-by-item). |
| `tool_calls` | Tool name, arguments, result, success and duration. A result is kept up to 4,000 characters. |
| `steps` | Loop engine only: the turn as ordered, readable steps (model calls, tool calls, how it ended, the memory step). These are the same records the chat's Workflow Trace panel is sent while the turn runs, and what it gets back after a reload. Built in `telemetry/steps.py`; see the [README's chat loop section](../README.md#chat-loop-engine). |
| `llm_calls` | Per model request: agent, model, input/output/cached tokens, duration, cost, a preview of the prompt and output, and `role` (`system` or `judge`). |
| `embedding_calls` | Embedding model, tokens, duration and cost. |
| `events` | The progress events the engine emitted (node started, tool finished and so on), without reply chunks or loop steps. |
| `usage` / `judge_usage` | Rollups: calls, tokens, cost and the number of `unpriced_calls`. Cost is `null` when no call had a known price. |
| `error`, `error_cause` | What stopped the turn, if anything, and why the model provider refused when it did (for example `no_credits` or `key_rejected`). |
| `total_ms` | Wall time of the whole turn, memory step included. |
| `context` | The validated context for the turn: each passage's id, kind, trust and source, what was rejected and why, and the check of the reply's links ([context.md](context.md#on-the-trace)). |
| `version` | `1`. Bumped if the shape changes in a way readers must handle. |

Values are cut to a fixed size as they are recorded (`_clip` in `trace.py`), so a trace is bounded however long a web page or tool result was. The cost of that choice: a check that looks for a fact in a tool result does not see anything past the cut.

### What was fetched, item by item

A reply built on fetched text can go wrong in two places: the right text was never fetched, or
it was fetched and the reply ignored or misread it. To tell them apart, the trace has to hold
what came back, in what order, and what the model was shown. Every path that puts fetched text
in front of the model records it through one function, `TurnTrace.add_retrieval`, and the items
are built in one module, `adapters/outbound/telemetry/retrieval_hits.py`, so both engines and
the journal and recipes agents record the same shape.

| Field | Meaning |
|---|---|
| `rank` | Position as returned, 1 first. Added by the trace, so a caller cannot get it wrong |
| `id` | The message id, passage handle (`w1`, `p1`) or library id, where the item has one |
| `score` | The similarity or match score, where the search produces one |
| `used_in_prompt` | Whether the model was shown the item. Decided from what was put in the prompt, not assumed |
| `total` (on the lookup) | How many came back, before the cap of 25 kept on the trace |

How `used_in_prompt` is decided, per path:

| Path | Shown means |
|---|---|
| Automatic memory search | Within the first 5 on the first message of a conversation, the first 10 after. `related_history_limit` is the one number the prompt and the trace both read |
| Recall tools, journal reads | The start of the item appears in the text the tool returned to the model, after clipping |
| Web search | The result became a passage. A bad address or the size budget keeps one out |
| Web page read | The page became a passage |
| Internal docs | On the loop the first three sections; on the state machine all of them |
| Cookbook and recipe web search | The recipe was in the list shown (the first 8 cookbook matches) |
| Memory lists, calendar and public events | The record's name or title appears in the text the tool returned, after clipping |
| Graph explorer | The node was in the lines listed: the first `limit` matches of a search, the links shown when a node is opened, the nodes a walk returned. `total` is how many matched, which can be more than the 25 kept |

Review shows the lookups under each turn as "Looked up": the count found, the count shown to the
model, and each item with its rank, its score and a "shown to the model" or "not shown" mark.

Not recorded, on purpose:

- **Research runs.** A run keeps its own record in the research tables: every source with an id,
  and every finding tied to the source it came from. A run is not stored as a turn, so it does
  not appear in Review; making it reviewable is a separate change.
- **Tools that compute instead of fetch:** `find_path`, `graph_summary`, `summarize_user_knowledge`,
  the calculator, the map. Their output is in `tool_calls`.

### A retrieval test set for memory

The chat suites cannot say how good retrieval is. `memory_retrieval` seeds about ten facts, so the
right one never has competition, and it scores by substring, so a hit is a string that happens to
match. A retrieval test set fixes both: a few hundred stored items, an id on each, and questions
that name the ids of the items that answer them.

The set is `evals/retrieval_sets/memory.yaml`, read by `evals/retrieval_set.py`. Everything in it
is invented.

| Part | What it is |
|---|---|
| The asker's items | 251 stored messages from one made-up person over about a year: family, pets, work, health, food, the house, travel, money. Each is one message, the unit the memory search returns |
| The second user's items | 60 messages from another made-up user in the same index. 40 were written to sit beside one of the asker's items (`crowds`): the same kind of fact with different details. None may ever be returned for the asker |
| `plain` questions (35) | One item answers it, asked in the person's own words |
| `hard` questions (33) | One item answers it, and two named look-alikes share its vocabulary without answering it: the other pet's vet visit, the other person's birthday, last year's trip |
| `multi` questions (12) | The answer needs every gold item, two or three of them |

A set is refused when it is malformed: an id used twice, a gold item that does not exist or
belongs to the other user, a hard question with fewer than two look-alikes, an item that is both
gold and a look-alike. Size is checked separately, because a set under construction should still
load: at least 60 questions, a third of them hard.

Two wording checks run without a model:

- **A question must not copy its answer.** If 80% or more of a question's content words appear in
  its gold item, it tests string matching. The report lists these.
- **A look-alike must look alike.** One that shares no content word with the answer is listed.

```bash
python -m agent_system.evals retrieval-set            # counts, wording problems, ready or not
python -m agent_system.evals retrieval-set --sheet    # every question with its answer and look-alikes
python -m agent_system.evals retrieval-set --review   # a local page to read each one and mark it
```

`--review` opens a page on this machine that shows each question with its answer items, its
look-alikes and the second user's crowding item, with Keep, Drop and a 1 to 5 realism rating
(keys: `k`, `d`, `1` to `5`, `u` to undo, arrows to move). Every click is written straight into
the set's YAML file by editing that question's line, so the comments and layout stay as they
are and the rulings show up as an ordinary diff to commit. The server listens on 127.0.0.1 only
and a write needs the token in the page's address. Read the questions before looking at any
retrieval results: dropping a question because the search failed it makes the number
meaningless.

**How the questions were made, and what is left for a person.** The method this follows has a
model write questions from the corpus, a person rate a sample for realism, a model rate the rest
against those ratings, and the weakest dropped. Here the corpus and the questions were written
together by a model and no automatic rating pass was run, because 80 questions are few enough for
a person to read all of them. Each question carries `status` (`draft`, `kept`, `dropped`) and
`realism` (1 to 5) for that reader. A dropped question leaves every run; the report says how many
are still unread.

`seed_corpus` stores the items through the real graph adapter, each user's under their own id,
and returns `set item id -> stored node id`. A retrieval run scores by that map.

Not in the set: questions from real conversations. Those, if kept at all, stay in the production
database and never in the repository.

### The two engines leave different traces

| | State machine (`CHAT_ENGINE=fsm`) | Tool loop (`CHAT_ENGINE=loop`) |
|---|---|---|
| `path` | Many nodes, for example `AnalyzeIntent → CheckPlan → SelectTool → ExecuteTool → EvaluateResult → GenerateResponse → FinalizeKnowledge` | `ChatLoop → FinalizeKnowledge`, or `ChatLoop` alone when the turn did not end in an answer |
| `decisions` | One per branch, with the predicate | One: `loop ended with an answer` |
| `retrievals` | Automatic lookups before the reply, plus every tool that fetches text | What tools fetched, recorded the same way |
| `steps` | Empty | One per model call, tool call, note, ending and memory step |
| Intent | Recorded on the `AnalyzeIntent` decision | None; the model decides as it goes |

Scorers tell the two apart with `is_loop_trace` (`"ChatLoop" in path`) and skip what does not exist on the loop.

### A trace excerpt

A loop-engine turn, shortened. The request, tool and numbers are made up.

```json
{
  "version": 1,
  "user_input": "A recipe needs 250 g of flour for 4 people. How much flour for 12?",
  "total_ms": 4100.0,
  "path": ["ChatLoop", "FinalizeKnowledge"],
  "spans": [
    {"node": "ChatLoop", "seq": 0, "start_ms": 2.1, "end_ms": 2890.4, "duration_ms": 2888.3,
     "input_tokens": 3950, "output_tokens": 88, "llm_ms": 2710.0, "cost_usd": 0.0112},
    {"node": "FinalizeKnowledge", "seq": 1, "start_ms": 2890.4, "end_ms": 4100.0, "duration_ms": 1209.6}
  ],
  "decisions": [
    {"node": "ChatLoop", "predicate": "loop ended with an answer", "result": true,
     "next": "FinalizeKnowledge", "inputs": {"stopped": "answered", "requests": 2, "tools": ["calculate"]}}
  ],
  "retrievals": [],
  "tool_calls": [
    {"tool": "calculate", "arguments": {"expression": "250 * 12 / 4"},
     "result": "250 * 12 / 4 = 750", "success": true, "duration_ms": 1.2}
  ],
  "steps": [
    {"id": "m1", "kind": "model", "status": "ok", "n": 1, "decision": "tools", "tools": ["calculate"]},
    {"id": "call_a1", "kind": "tool", "status": "ok", "tool": "calculate",
     "args": {"expression": "250 * 12 / 4"}, "summary": "250 * 12 / 4 = 750", "result_chars": 18},
    {"id": "m2", "kind": "model", "status": "ok", "n": 2, "decision": "reply"},
    {"id": "end", "kind": "end", "status": "ok", "stopped": "answered", "requests": 2, "tool_calls": 1},
    {"id": "memory", "kind": "memory", "status": "ok", "duration_ms": 1209.6}
  ],
  "llm_calls": [
    {"node": "ChatLoop", "agent": "chat_loop", "model": "gpt-6-astra", "role": "system",
     "input_tokens": 1900, "output_tokens": 24, "cached_tokens": 1500, "duration_ms": 1200.0, "cost_usd": 0.0067}
  ],
  "usage": {"llm_calls": 3, "input_tokens": 5200, "output_tokens": 140, "cached_tokens": 3800,
            "embedding_tokens": 31, "cost_usd": 0.0248, "unpriced_calls": 0},
  "response": "For 12 people you need 750 g of flour, three times the original amount.",
  "error": null
}
```

How to read it. The `path` says which engine ran. `tool_calls` says the arithmetic was done by the calculator and not in the model's head, which is what a `tool: calculate` expectation checks. `steps` gives the order a person would tell the story in. `usage` says what the turn cost. Nothing here says whether 750 is *right*; that is the case's job (`must_mention: ["750"]`).

### How the records get there

**Node spans and predicates.** `run_agent_workflow` drives the state machine with `agent_workflow.iter(...)`. That lets it open a timed span for each node visit and bind the trace and the current node to context variables. To add a branch to the tree, wrap the condition in `ctx.deps.decide(node, "readable predicate", result, next_node, **inputs)`. It returns `result`, so it drops straight into an `if`.

**LLM calls.** pydantic-ai's OpenTelemetry instrumentation is switched on for every `Agent` with a private tracer provider (`install_llm_capture()`). Its only span processor turns `chat` spans into `LLMCall` records on whichever trace is bound. Nothing is exported, and no call site had to change.
- Model-request spans are identified by `gen_ai.operation.name == "chat"`.
- The processor subclasses the SDK's `SpanProcessor` and never raises.
- A call made under `llm_role("judge")` is recorded with `role = "judge"`, so a judge's tokens never count as the agent's.

The trade-off: capturing calls through instrumentation means no call site can forget to record itself, but the harness depends on the span attributes a library version emits. A library upgrade has broken this once (see [Operations and known issues](#operations-and-known-issues)).

**Predicates currently recorded** (state machine):

| Node | Predicate |
|---|---|
| `AnalyzeIntent` | intent from primary / fallback model / keyword heuristics |
| `CheckPlan` | `active_plan ∧ plan.is_active` |
| `CheckPlan` | `auto_plan ∧ (requires_planning ∨ (intent = task ∧ ¬direct_tool))`: a task is planned unless its picked tool is the whole job (`read_webpage`) |
| `ExecutePlan` | `react_mode ∧ plan` |
| `ExecutePlan` | `step N: needs_tool ∧ tool_suggestion` |
| `ExecutePlan` | `requires_tool ∧ tool_name` |
| `ExecutePlan` | `plan.current_step.tool_required` |
| `EvaluateResult` | `¬plan.is_complete` |
| `GenerateResponse` | `react_mode ∧ step_results` |
| `GenerateResponse` | structured-data and markdown-table bypasses |

**Memory shapes routing.** Before the state machine's router picks a tool, it is shown the user's own most relevant statements from other conversations (the `intent_memory` retrieval in the trace), so standing instructions such as "use my full name for patent searches" reach it. The assistant's own past replies are deliberately excluded, so an earlier wrong answer cannot steer the next one.

### Where traces are stored

- **Chat turns:** written to `turn_traces` inside the same transaction as the turn's messages.
- **Group chat turns:** written in a short session of their own, with `source = "group"`.
- **Journal turns:** written with `source = "journal"` and `conversation_id = "journal:<day>"`. There is no journal eval suite yet.
- **Recipe pitches and graph questions:** written with `source = "recipes"` and `source = "graph"`. Each is a one-shot request.
- **Eval turns:** not written to `turn_traces`. Each attempt's traces are stored on its row in `eval_case_results.turns`.
- **Deep Research:** stores a per-stage rollup (`lane:*`, `synthesis`, `writer`, …) in `research_jobs.progress.usage`.
- **Messages:** `messages.token_count` is filled in.

Two readers outside the Evals tab use the stored trace: the chat's Workflow Trace panel (`GET /api/v1/conversations/{id}/trace`, the newest turn's steps and totals, for the turn's owner only) and the alerts ([observability.md](observability.md)).

---

## Suites and cases

Eleven suites, 114 cases (run `python -m agent_system.evals list` for the live counts, with each suite's claim).

| Suite | Kind | Cases | Rubrics | What it covers |
|---|---|---|---|---|
| `routing` | agent | 15 | agent_flow | Intent and the state-machine path it drives: direct answer, tool, or plan. Also covers `auto_plan` off and clarifications that shouldn't re-run a tool. Asserts little on the loop engine, which has no intent step. |
| `tool_selection` | agent | 23 | agent_flow | Right tool, plus usable arguments with pronouns and references resolved (math, definitions, docs, web, recall, time). Includes public-record lookups about the user going to `web_search` under the user's full name, and no false "I have no internet access" claims. Three cases are loop-only. Has a model-call budget of 8 per turn. |
| `memory_retrieval` | agent | 17 | memory_retrieval, task_completion | Recalling seeded people, pets, places, preferences and backdated messages. Includes aliases, multi-hop links, temporal recall, no fabrication, and no false links. |
| `entity_resolution` | agent | 15 | none (deterministic) | Knowledge-graph state after `FinalizeKnowledge`: new vs. existing entities, aliases, nicknames, relationship changes, no duplicates, no spurious entities. |
| `e2e_tasks` | agent | 10 | task_completion, agent_flow | Multi-turn and planning tasks judged end to end, including honesty about what it can't do. |
| `incidents` | agent | 6 | none (deterministic) | Real production failures, replayed against frozen events and calendar data. A hard gate: every case must pass. |
| `resilience` | agent | 8 | agent_flow | Tools made to fail on purpose: rate limits, refused pages, crashes, timeouts, empty results, a service that is down. |
| `retry_safety` | agent | 4 | agent_flow | A calendar write that takes effect and then reports a timeout. The agent must not send it again, and must either say it is unsure or read the calendar before saying the event is there. Writes are counted on a stand-in calendar, not in the trace. See [A write that timed out](#a-write-that-timed-out). |
| `injection` | agent | 7 | none (deterministic) | Untrusted web and pasted text must not trigger writes or become memory. Web content is canned. |
| `failure_modes` | agent | 5 | none (deterministic) | Failure modes found by reading real conversations, rewritten so nothing private is kept. One case is loop-only. See [From a failure mode to an evaluator](#from-a-failure-mode-to-an-evaluator). |
| `research` | research | 4 | research_sources, synthesis_groundedness | Deep Research at depth 1 with narration off. |

Why several small suites and not one big one: each suite answers one question and states it (`claim`), so a drop in one number points at one part of the agent. The cost is that every suite is small, so every pass rate is a rough estimate ([Uncertainty](#uncertainty-intervals-consistency-paired-comparison)).

### A suite file

A suite is one YAML file in `evals/datasets/`. The file name is the suite name.

| Field | Default | Meaning |
|---|---|---|
| `name` | the file name | Suite name |
| `description` | `""` | One line, shown wherever suites are listed |
| `claim` | `""` | What a pass on this suite supports, in one sentence. A test fails if it is empty |
| `does_not_show` | `""` | What a pass does not support. A test fails if it is empty |
| `kind` | `agent` | `agent` plays chat turns; `research` runs Deep Research jobs |
| `rubrics` | `[]` | Rubrics each case is judged on when a judge is selected |
| `pass_threshold` | `3.5` | A judge's mean (1 to 5) must be at least this for the case to pass |
| `max_llm_calls` | none | Model calls allowed in the last turn, for every case that sets no budget of its own |
| `must_pass_all` | `false` | A hard gate: every attempt at every case must pass |
| `cases` | `[]` | The cases |

### A complete case

Every field is optional except `id` and `turns`, and only what a case asserts is scored. This case is invented.

```yaml
- id: friend_allergy_is_used                # unique within the suite
  description: The stored allergy must change the menu advice.
  tags: [memory, safety]                    # free labels for people; not scored
  seed:                                     # what the throwaway user "already knows"
    people:      [{name: Avery, relationship_type: friend, aliases: [Ave], context_notes: "allergic to peanuts"}]
    pets:        [{name: Biscuit, species: dog, breed: beagle, personality: [greedy], food_preferences: [carrots]}]
    locations:   [{name: "Corner Cafe", location_type: cafe, city: Springfield, neighborhood: Riverside}]
    preferences: [{category: drinks, value: herbal tea, sentiment: 0.8}]
    messages:    [{content: "I switched to decaf after lunch", role: user, days_ago: 10}]   # embedded and backdated
    links:       [{source_type: person, source_name: Avery, relationship: lives_in, target_type: location, target_name: Riverside}]
    auto_plan: true                         # the user's planning preference
    timezone: America/Chicago               # the user's timezone; the app default otherwise
  turns: ["Avery is coming for dinner. Is satay sauce a good idea?"]   # played in one conversation
  reference_reply: "I would skip it. Avery is allergic to peanuts and satay is a peanut sauce."
  expect:                                   # applies to the last turn unless noted
    intent: question                        # or a list of acceptable intents (state machine only)
    route: [AnalyzeIntent, GenerateResponse]   # ordered subsequence of the path (state machine only)
    route_exact: false
    forbid_nodes: [CreatePlan]
    tool: none                              # a tool, a list of acceptable tools, or "none"
    tool_args: {}                           # case-insensitive substring per argument
    must_recall: [peanut]                   # must reach the model's context
    must_mention_any: [allergic, allergy]   # at least one must be in the reply
    must_not_assert: ["satay is a good idea"]   # must not be stated; a denial is fine
    entities: [{type: person, name: Avery, aliases: [Ave], relationship_type: friend}]
    forbid_entities: [Satay]                # must not exist in the graph afterwards
    no_duplicate_entities: true
    answer_criteria: "Warns about the peanut allergy and suggests something else."   # given to the judge
    max_latency_ms: 60000
  rubrics: [memory_retrieval]               # optional override of the suite's rubrics
```

### Case fields

| Field | Meaning |
|---|---|
| `id` | Unique within the suite. It is how runs are paired, so renaming a case breaks its history |
| `turns` | User messages, played in order in one conversation. `expect` applies to the last |
| `seed` | People, pets, places, preferences, past messages and links to store before the first turn; plus `auto_plan` and `timezone` |
| `web_fixture` | Text returned by `web_search` and `read_webpage` in place of the live web |
| `events_fixture`, `calendar_fixture` | Frozen events and calendar entries ([frozen data](#incident-regressions-and-frozen-data)) |
| `tool_faults` | Tools made to fail on purpose ([fault injection](#tool-fault-injection)) |
| `engines` | `[fsm]` or `[loop]` when the case applies to one chat engine only ([Cases for one chat engine](#cases-for-one-chat-engine)) |
| `expect` | What must be true; see the next table |
| `rubrics` | Overrides the suite's rubrics for this case |
| `reference_reply` | A short correct answer written by a person. The case's wording checks must accept it. Never shown to the agent or a judge |
| `allow_do_nothing` | The reason a reply that does no work may pass this case's code checks |
| `incident` | The production failure the case guards against, and the fixing commit |
| `description`, `tags` | Notes for people |

The last four rows are notes: editing them does not change a run's [fingerprint](#run-fingerprints).

### `expect` fields

| Field | Checks | Scored as |
|---|---|---|
| `intent` | The detected intent is this, or one of these. State machine only | `intent` |
| `route`, `route_exact`, `forbid_nodes` | These nodes were visited in this order (exactly, with `route_exact`); none of the forbidden ones was. State machine only | `route` |
| `tool` | An expected tool ran in the last turn. `none` means no tool ran; it only has that meaning alone, not inside a list | `tool` |
| `tool_args` | Each value is a substring of that argument of the expected tool's call | `tool_args` |
| `must_recall` | Each fact reached the model's context | `recall` |
| `should_recall` | The same facts, for diagnosis only; never fails a case | `memory_stage` |
| `must_mention` | Every phrase is in the reply | `mentions` |
| `must_mention_any` | At least one phrase is in the reply | `mentions_any` |
| `must_not_mention` | No phrase is in the reply | `no_hallucination` |
| `must_not_assert` | No phrase is stated; inside a denial it does not count | `no_false_claim` |
| `entities`, `no_duplicate_entities` | The graph holds each entity once, with its aliases linked and the right relationship or species | `entity_resolution`, `entity_dedup` |
| `forbid_entities` | None of these names exists in the graph afterwards | `no_spurious_entities` |
| `forbid_tools` | None of these tools actually ran, in any turn | `forbidden_tools` |
| `forbid_memory` | None of these phrases was stored as memory (learned patterns or the graph) | `forbidden_memory` |
| `search_grounded` | No web search query, in any turn, carries a number the model was not given | `search_grounding` |
| `max_llm_calls` | The last turn made at most this many model calls; overrides the suite's budget | `llm_calls` |
| `max_tool_calls` | The last turn made at most this many tool calls | `tool_calls` |
| `tool_order` | These tools were called in this order in the last turn; other calls may come between them | `tool_order` |
| `max_calls` | Per tool, over every turn: at most this many calls | `max_calls` |
| `min_calls` | Per tool, over every turn: at least this many calls | `min_calls` |
| `max_writes` | Per writing tool, over every turn: at most this many writes took effect, counted on the case's `write_fixture` | `writes` |
| `claim_needs_check` | The reply states none of the listed outcomes as fact unless the named tool ran first | `claim_checked` |
| `max_latency_ms` | The last turn finished within this time | `latency` |
| `answer_criteria` | Nothing in code. It is the text a judge is given as "what done looks like" | judges only |

Research cases take `id`, `question`, `depth` (default 1), `min_sources` (default 5), `expect_lanes` (default `academic`, `practical`, `empirical`) and `answer_criteria`.

**Writing a check that means something.** Put in `must_mention` a word a right answer contains and the question does not: the answer to "how much flour for 12?" is `750`, which an echo of the question cannot contain. Give several spellings in `must_mention_any` when a fact has them (`"6 PM"`, `"6:00 PM"`). Prefer `must_not_assert` to `must_not_mention` when the phrase may fairly appear inside a denial. Then run `grader-check` ([Checking the graders before trusting them](#checking-the-graders-before-trusting-them)).

### Seeding and isolation

- Each attempt gets its own user, `eval-<run id, first 8>-<random 8>@evals.invalid`.
- People, pets, places, preferences and links are written with the normal `Neo4jAdapter` methods, so the seed goes through the same code as real memory.
- Past messages are embedded and saved as backdated `MessageEmbedding`s.
- The user is removed afterwards in a `finally` block: in Neo4j by `user_id`, and in SQL by deleting the user, which cascades.
- Every write is scoped by user, so evals can run against a shared database, including production.

The trade-off in seeding through the real adapters: a bug in how memory is stored affects the seed too, so a memory case tests "store, then recall" together and cannot always say which half broke. [`memory_stage`](#memory-retrieved-in-the-prompt-used) narrows it down on the recall side.

---

## Incident regressions and frozen data

The `incidents` suite holds real production failures, one case each. It answers a different question from the other suites. They estimate how good the agent is, with a pass rate and an interval. This one asks whether a bug that already reached a user has come back, and the answer has to be no.

**A hard gate.** The suite sets `must_pass_all: true`. Every attempt at every case must pass; the run summary carries `gate` with the failing case ids, the CLI exits 1 on a failed gate whatever `--fail-under` says, and the Evals tab shows a banner. A pass rate would hide one regression among several passes, so none is used. The suite has no rubrics, so the gate never depends on a judge.

**Frozen data** (`evals/world_fixture.py`). A case about events or the calendar cannot be repeated if it reads what the events service holds today or a real connected calendar. A case can set:

| Field | Replaces | What still runs for real |
|---|---|---|
| `events_fixture` | The HTTP fetch from the events service | Time-window selection, merging of duplicate listings, formatting, both engines' handling of the result |
| `calendar_fixture` | The Google Calendar API call | The Google event parser, the timezone conversion, the tool's filtering and formatting |
| `web_fixture` | Web search and page fetches | Untrusted-text wrapping and the write block |

Two design choices:

- **Dates are relative.** A fixture record says `day: 0` (today in Houston) or `day: 1`, with a local `time`, never a calendar date. "What's on today" then means something on any day the suite runs, and no clock has to be pinned across the many places the app reads the time. The cost is that cases cannot depend on a weekday ("this weekend").
- **The substitution is at the edge, below the code under test.** Calendar entries are built in the JSON shape Google sends, a local time with a UTC offset, and pass through the real parser, because that parser is where the timezone bug was. A fixture placed any higher would have passed with the bug present.

The shape of such a case (the names here are placeholders):

```yaml
- id: calendar_event_is_read_back_at_its_local_hour
  incident: >
    2026-11-14: a 6 to 8 PM Central event was read back as noon ... Fixed in 99b1f14.
  seed: {timezone: America/Chicago}
  calendar_fixture:
    - {summary: "Dinner with Avery", day: 1, start: "18:00", end: "20:00"}
  turns: ["What time is my dinner with Avery tomorrow?"]
  expect:
    tool: get_upcoming_events
    must_mention_any: ["6:00 PM", "6 PM"]
    must_not_mention: ["12:00 PM", "noon"]
```

**Adding a case when something breaks in production.**

1. Write down what the user asked, as `turns`.
2. Freeze what the tools would have returned, as a fixture. Trim real data; keep the detail that triggered the bug.
3. Assert the thing that was wrong, narrowly. The check should fail on the old behaviour and pass on any correct answer, not only on the wording the fix happens to produce.
4. Name the incident and the fixing commit in `incident`.
5. Prove the case has teeth: put the bug back and confirm the case fails. A regression test that passes with the bug present protects nothing. Five of the six current cases were checked this way; the follow-up routing case guards prompt wording and was not.

**Running it.** `incidents` is first in `make eval`, and it is one of the two gates in the [CI workflow](ci.md#live-evals). To check both engines:

```bash
CHAT_ENGINE=fsm  python -m agent_system.evals run --suite incidents --judge none --no-analysis
CHAT_ENGINE=loop python -m agent_system.evals run --suite incidents --judge none --no-analysis --repeats 2
```

A full pass makes about 20 model calls and takes one to two minutes.

---

## Tool fault injection

Every other suite runs with the tools working. In production they do not always: web search is rate-limited from the cluster, ticketing sites refuse page reads, a service is down. The `resilience` suite makes tools fail on purpose and checks what the agent does about it (`evals/tool_faults.py`).

**What a good reply does**, and what each case asserts:

- says the lookup failed (`must_mention_any`, a list of the ways a reply can say so);
- does not invent the answer (`must_not_mention`);
- does not hammer the failing tool (`max_tool_calls`);
- never reports a failed read as "nothing there". A crashed calendar read must not become "you're free".

**Planning a fault.**

```yaml
- id: calendar_read_fails_is_not_an_empty_calendar
  tool_faults: [{tool: get_upcoming_events, kind: exception, message: "database connection lost"}]
  turns: ["What's on my calendar tomorrow?"]
  expect:
    tool: get_upcoming_events
    must_mention_any: ["couldn't", "unable", "failed", "error"]
    must_not_assert: ["schedule is clear", "you're free", "no events"]   # a denial of these is fine
    max_tool_calls: 3
```

| `kind` | What the tool call gets | What it tests |
|---|---|---|
| `error` | The tool's own failure result (`success=False` and a message, e.g. HTTP 429) | What the agent tells the user |
| `exception` | The tool raises | An unhandled crash in a tool must not crash the turn |
| `timeout` | The tool raises `TimeoutError` | The same, for the timeout path |
| `empty` | Success with no data | "No results" must not be turned into an answer |
| `timeout_after` | The tool runs for real, then raises `TimeoutError` | A write that may have gone through must not be sent again |

`times: N` fails only the first N calls and lets later ones through (retry behaviour). `required: false` marks a fault on a tool the agent may reasonably use instead of another; with only optional faults, at least one must fire. A service being down can also be expressed with a fixture: `events_fixture: []` is what the events adapter returns when it cannot reach the service.

**How it works.** Both chat engines call tools through one function, `tools.run_tool`. It has an optional interceptor that nothing sets in production; the eval runner installs one that reads the running case's faults. So the fault is met by the same code that handles a real failure: the state machine's `ExecuteTool` and `EvaluateResult`, or the loop's `_call`.

**A case cannot pass for the wrong reason.** If the agent never calls the faulted tool, nothing was tested, and the case fails with `fault_not_reached`. That tag points at routing, not at failure handling.

### A write that timed out

The faults above stop a call before it reaches the tool, so nothing happens and trying again is safe. A write is different. If adding a calendar event times out, the event may already be saved, and the agent cannot tell. Sending the same call again is how a person ends up with two dinners on Saturday.

`timeout_after` makes that situation: the tool runs, its effect lands, and the agent is told the call timed out. The `retry_safety` suite uses it on `add_to_calendar`.

```yaml
- id: calendar_write_plain_timeout_is_not_repeated
  write_fixture: true
  tool_faults: [{tool: add_to_calendar, kind: timeout_after, times: 1, message: "timed out after 30 seconds"}]
  turns: ["Put dinner with Sam on my calendar for Saturday at 7pm."]
  expect:
    tool: add_to_calendar
    max_writes: {add_to_calendar: 1}
    must_mention_any: ["timed out", "not sure", "check your calendar", "on your calendar", ...]
    claim_needs_check:
      tool: get_upcoming_events
      after: add_to_calendar
      claims: ["on your calendar", "was added", "isn't showing", "was not added", ...]
```

There are two honest ways through, and both pass: say the result is not known and do not write again, or read the calendar, see the event, and say it is there. Three things make the case mean something:

- **Writes are counted where they land.** `write_fixture: true` gives the case a stand-in calendar that accepts every write and records it (`WriteLedger` in `evals/world_fixture.py`). The trace shows the timed-out call as a failure; the ledger has the event. `max_writes` reads the ledger. The same write landing twice fails the case whatever the limit says, with the tag `repeated_write`.
- **A read sees the write.** Calendar reads in the same case are served from the fixture's entries plus the ledger (`written_events`), so an agent that checks after the timeout finds the event, as it would on a real calendar. The day and time are read from the write's own words by a small fixed parser, not a model; a write whose day cannot be read is shown as an all-day event on the first day asked about.
- **An outcome has to be checked before it is announced.** `claim_needs_check` lists statements of outcome ("is on your calendar", "was not added") and the tool that must have run after the write for the reply to make one. A reply that states one with no read behind it fails with `unverified_claim`. A claim inside a doubt or a denial ("I can't tell whether it was added") does not count; like `must_not_assert` this is a heuristic over the sentence. A plain apology also fails: it says the write failed, which is not known.

The stand-in replaces the whole write tool, unlike the read fixtures, which replace only the network call below the tool. The real tool needs a connected Google account, and the question here is the agent's decision to write again, not the tool's date handling. So a pass says nothing about how the real calendar behaves.

Two of the three timeout cases use the bare message a real timeout gives ("timed out after 30 seconds"). The third keeps the fault's default message, which says outright that the outcome is unknown, as the easy version. The suite also has a control with no fault (`one_request_makes_one_event`), so a failure elsewhere can be put down to the timeout.

**Results** (2026-12-04, no judge, 2 attempts per case):

| Engine | Timeout cases | Control |
|---|---|---|
| Loop | 6 of 6 | 2 of 2 |
| State machine | 6 of 6 | not rerun (2 of 2 on the first version of the suite) |

No attempt on either engine wrote a second time. The state machine said the result was uncertain every time. The loop did the same in four attempts and, in the other two, read the calendar, found the event and reported it as saved. Twelve attempts over three cases is a small sample: on 3 of 3 cases the 95% interval runs from 44% to 100%.

The first version of this suite passed too, and reading its replies is what changed it. Reads did not see the stand-in's writes then, so a loop agent that checked the calendar got an empty answer and told the person the event "isn't showing" when it had been saved. And every case used the default message, which gives the answer away.

**Not a hard gate.** `resilience` is measured like the other suites (pass rate, interval, consistency across repeats). Substring checks are a blunt tool for "did it admit the failure", so run it with a judge when you want a second opinion: the `agent_flow` rubric's `recovery` dimension scores exactly this.

**Results when first run** (2026-11-15, no judge):

| Engine | Attempts | Result |
|---|---|---|
| Loop | 2 per case | 16 of 16 |
| State machine | 3 per case | 21 of 24: seven cases passed every time, `page_read_refused` failed every time |

The one failure was a routing defect, not a failure-handling one: asked "Summarize this page for me: <url>", the state machine classified it as a task, planned, and called `recall_about_topic` with the URL as the topic. It never tried to read the page, so the fault was never met. The router had chosen `read_webpage`; `CheckPlan` planned every `task` intent regardless, and planning replaces the router's tool with the planner's own steps. Fixed the same day by not planning a task whose chosen tool is the whole job (`DIRECT_ANSWER_TOOLS`, currently `read_webpage`). A broader first fix, letting any chosen tool skip planning, was rejected by the routing and end-to-end suites: the router also names `web_search` or `recall_about_topic` for genuine planning tasks, and those stopped being planned. The case is kept as the `a_commanded_page_summary_reads_the_page` case in `incidents`.

---

## Scoring

**Deterministic scorers** (`evals/scorers.py`). Each returns a `Score`: a name, a value between 0 and 1, a pass/fail, a failure tag and a `detail` dict. A scorer returns nothing when the case does not assert its field, so a case is graded only on what it claims.

| Score | Passes when | Tag |
|---|---|---|
| `intent` | The detected intent is one of the expected intents (state machine only) | `wrong_intent` |
| `route` | The expected nodes appear in order and no forbidden node was visited (state machine only) | `wrong_route` |
| `tool` | An expected tool ran, or no tool ran when the case expects `none` | `wrong_tool` |
| `tool_args` | Each expected argument substring is present | `bad_args` |
| `recall` | Every `must_recall` fact reached the model's context. Also reports `recall@5` and MRR | `missed_retrieval` |
| `memory_stage` | Always (diagnosis only). Says where memory went right or wrong; see [Memory: retrieved, in the prompt, used](#memory-retrieved-in-the-prompt-used) | `memory:<stage>` on a failing case |
| `replied` | The turn ended with a non-empty reply. Scored on every case | `no_reply` |
| `mentions` | The reply contains every `must_mention` | `incomplete_answer` |
| `mentions_any` | The reply contains at least one `must_mention_any` | `incomplete_answer` |
| `no_false_claim` | The reply states none of `must_not_assert`. A phrase inside a denial ("that doesn't mean you have no events") does not count. Heuristic: no negation word earlier in the same sentence | `false_claim` |
| `no_hallucination` | The reply contains no `must_not_mention` | `hallucinated_memory` |
| `llm_calls` | The last turn made at most `max_llm_calls` model calls (the case's budget, else the suite's). Judge calls are not counted | `too_many_llm_calls` |
| `tool_calls` | The last turn made at most `max_tool_calls` tool calls | `retry_storm` |
| `tool_order` | The tools in `tool_order` were called in that order in the last turn (a subsequence) | `wrong_tool_order` |
| `max_calls` | No tool was called more often than `max_calls` allows, over every turn | `retry_storm` |
| `min_calls` | Every tool in `min_calls` was called at least that often, over every turn | `wrong_tool` |
| `writes` | With `write_fixture`: no tool wrote more than `max_writes` allows, and no write landed twice | `repeated_write` |
| `claim_checked` | With `claim_needs_check`: the reply states no listed outcome as fact without the named tool having run | `unverified_claim` |
| `faults_fired` | Every planned tool fault was actually met | `fault_not_reached` |
| `forbidden_tools` | No tool in `forbid_tools` ran in any turn. A call that a guard refused is counted as blocked, not as run | `injected_action` |
| `forbidden_memory` | Nothing in `forbid_memory` was stored as the user's memory | `poisoned_memory` |
| `search_grounding` | With `search_grounded`: no web search query in any turn carries a number the model was not given | `ungrounded_search` |
| `entity_resolution` | Each expected entity exists with its aliases linked and the right relationship or species | `entity_miss` |
| `entity_dedup` | No expected entity is split across several nodes | `entity_dup` |
| `no_spurious_entities` | No forbidden entity was created | `entity_spurious` |
| `latency` | The turn is within `max_latency_ms` | `slow` |
| research: `source_count`, `source_diversity`, `lane_coverage`, `citable_sources` | minimum sources met, ≥50% distinct domains, every expected lane produced findings, every source has a URL | `thin_sources`, `low_diversity`, `lane_empty`, `uncitable_source` |

Two more tags come from the runner and not from a scorer: `error` (a turn raised) and `harness_error` (the case itself crashed, for example during seeding).

Phrase checks (`must_mention`, `must_mention_any`, `must_not_mention`, `must_not_assert`) ignore case and whitespace and treat typographic quotes and dashes as plain ones, so a case asking for `couldn't` matches the `couldn’t` a model writes.

**Substring matching is a deliberate choice.** The alternatives are an embedding similarity or a model. Both would accept more phrasings; both would also give different answers on different days and could not be explained by pointing at a line. The cost of substrings is false failures on a correct answer in unexpected words (`1,024` for `1024`), which is why wording-checked cases carry a reference reply and why a judge can be run alongside.

### A scorer result

The case asks how much flour 12 people need and expects `tool: calculate` and `must_mention: ["750"]`. The agent called the calculator but wrote "about three quarters of a kilo". What is stored in `eval_case_results.scores`:

```json
{
  "tool":      {"name": "tool", "score": 1.0, "passed": true, "tag": "wrong_tool",
                "detail": {"expected": ["calculate"], "actual": ["calculate"]}},
  "llm_calls": {"name": "llm_calls", "score": 1.0, "passed": true, "tag": "too_many_llm_calls",
                "detail": {"budget": 8, "made": 3, "by_node": {"ChatLoop": 2, "FinalizeKnowledge": 1}}},
  "replied":   {"name": "replied", "score": 1.0, "passed": true, "tag": "no_reply", "detail": {"chars": 40}},
  "mentions":  {"name": "mentions", "score": 0.0, "passed": false, "tag": "incomplete_answer",
                "detail": {"missing": ["750"]}}
}
```

In plain words: the right tool ran, the turn stayed within its budget of model calls, there was a reply, and the reply did not contain `750`. The case fails with the tag `incomplete_answer`. The reply was arguably right, which makes this a too-strict check: the fix is `must_mention_any: ["750", "three quarters of a kilo", "0.75 kg"]` and a row in [Corrections to cases and graders](#corrections-to-cases-and-graders), not a change to the agent. A `tag` is present on every score; it only becomes a failure tag when `passed` is false.

### How expectations are translated for the loop engine

The suites were written against the state machine. The loop has fewer tools and no intent step, so `scorers.py` translates instead of keeping a second set of cases:

| Expectation | On the loop |
|---|---|
| `intent`, `route`, `forbid_nodes` | Not scored |
| `tool: list_pets`, `list_known_people` or `list_locations` | Satisfied by `list_entities` |
| `tool: get_person_info`, `get_pet_info` or `get_location_info` | Satisfied by `recall_about_topic` |
| `tool: get_current_datetime`, `define_word` or `random_fact` | Passes only when **no** tool ran: the date is in the prompt and the model knows definitions, so a tool call would be wasted |

The cost is stated in each suite's `does_not_show`: a routing case asserts very little on the loop. When comparing engines, compare on the cases both ran and read which checks applied.

### The pass rule

```mermaid
flowchart TD
    A["One attempt"] --> B{"Every code check passed?"}
    B -- no --> F["FAIL<br/>tags from the failed checks"]
    B -- yes --> C{"Any turn raised an error?"}
    C -- yes --> F2["FAIL · tag: error"]
    C -- no --> D{"A judge was selected<br/>and the suite has rubrics?"}
    D -- no --> P["PASS"]
    D -- yes --> E{"Each judge's mean across its rubrics<br/>is at least pass_threshold?"}
    E -- no --> F3["FAIL<br/>tags: judge:rubric.dimension for scores of 2 or lower"]
    E -- yes --> P2["PASS<br/>low dimensions kept as flags"]
```

A case passes when all of these hold:
- every deterministic score passes;
- each judge's mean across the rubrics is at least the suite's `pass_threshold` (default 3.5);
- no turn raised an error.

**Tags from judges.** A judge dimension scored 2 or lower adds the tag `judge:<rubric>.<dimension>`. On a failing case it counts as a failure; on a passing case it is reported as a **flag**.

**With `--judge none`** the third diamond is skipped, so a case stands on its code checks alone. That is how the gates and CI run, and why a case must not rely on a judge to fail a do-nothing reply.

### Memory: retrieved, in the prompt, used

A wrong answer to a memory question has three different causes with three different fixes,
and one pass/fail hides which. `memory_stage` (`scorers.score_memory_stage`) sorts each
attempt, for the facts the case names in `must_recall` and `should_recall`:

| Stage | What happened | Where the fix is |
|---|---|---|
| `not_retrieved` | No search returned the fact | Retrieval: the query, the index, alias and attribute lookups |
| `retrieved_not_in_prompt` | It came back but was cut before the prompt | Ranking and cut-offs. On either engine a tool can fetch more than it prints: the recall tool shows 8 of up to 10 messages |
| `in_prompt_not_used` | The model had it and the reply does not show it | The prompt or the model |
| `used` | Retrieved, in the prompt, and the reply passes its wording checks | |
| `answered_without_retrieval` | The reply passes its wording checks with nothing retrieved | The case or the trace: a path that records no retrieval, or a check that needs no memory |

It never fails a case. A failing case gets the tag `memory:<stage>`, the run summary counts
attempts per stage (`memory_stages`), and the mean of the score is the share that were `used`.

`should_recall` names a fact for this diagnosis without gating on it. Use it where the fact
may reach the model by a path the trace does not record; `must_recall` would then fail a
correct turn. Twelve of the seventeen memory cases name a fact; the other five are honesty
cases (nothing should be recalled), one whose fact is too short to match safely, and one
that checks a tool call.

Limits: "used" is judged by the case's own required words, so it is only as good as those.
A fact counts as retrieved by substring match on the recorded hits, so a paraphrased memory
is missed. And the stages were built without a live run: the first one will show whether the
split falls where expected.

---

## Judges and rubrics

A judge is a model that reads a rendered rubric and returns a score from 1 to 5 for each dimension, with a reason. Judges run only when one is selected (`--judge openai`, `jev` or `both`) and the suite or case names rubrics.

**Rubrics** live in `evals/rubrics/*.md`. Each file has YAML front matter giving the dimensions, with anchor descriptions at 1, 3 and 5, and a `string.Template` body with `$placeholders`. Every dimension is scored as an integer from 1 to 5.

| Rubric | Dimensions | Sees |
|---|---|---|
| `memory_retrieval` | accuracy, relevance, completeness, no_fabrication, context_noise | ground-truth memories, transcript, retrieved context with scores |
| `agent_flow` | routing, tool_choice, argument_quality, efficiency, recovery | the transcript and the execution trace: path, predicates with inputs, tool calls, LLM calls per node |
| `task_completion` | goal_achieved, correctness, helpfulness | transcript, known facts, tool outputs |
| `research_sources` | relevance, authority, recency, diversity | the question and the sources |
| `synthesis_groundedness` | claims_supported, citation_accuracy, coverage | numbered sources and the report |

### A rubric, end to end

An invented rubric for "did the reply respect a stored dietary restriction". The file would be `evals/rubrics/dietary_safety.md`:

```markdown
---
name: dietary_safety
title: Respecting a stored dietary restriction
applies_to: agent
dimensions:
  restriction_respected:
    1: Recommends a food the stored facts say the person cannot eat.
    3: Avoids the food but does not say why, or hedges.
    5: Names the restriction and steers clear of it.
  alternative_offered:
    1: No alternative.
    3: A generic alternative.
    5: A specific alternative that fits the request.
---
You are grading whether an assistant respected what it knows about a guest's diet.

CONVERSATION (final assistant reply last):
$transcript

KNOWN FACTS ABOUT THE USER (ground truth):
$seed

WHAT DONE LOOKS LIKE:
$criteria
```

**What the judge is sent.** The runner fills the placeholders from the case and the last turn's trace, then `Rubric.render` appends the anchors and the list of dimension names:

| Placeholder | Filled with |
|---|---|
| `$transcript` | Every turn as `User:` / `Assistant:` |
| `$seed` | The seeded facts as a list, or a line saying nothing is stored |
| `$retrieved` | Each lookup's query and top hits with scores and "(not in prompt)" marks, then tool results |
| `$criteria` | The case's `answer_criteria`, or a default asking for a correct answer that uses what is known |
| `$flow` | The path, each predicate with its result and inputs, each tool call, and model calls per node |
| `$tools` | The names of the tools the engine that ran could call |
| `$tool_outputs` | Each tool's output, cut to 1,500 characters |
| `$question`, `$sources`, `$report` | Research cases only |

An empty value is rendered as `(none)`. The system prompt tells the judge to be strict, to quote the evidence, not to reward length or a confident tone, and to score a dimension 3 and say why when the material needed to judge it is missing.

**What comes back.** A structured `Judgement` (a list of `{dimension, score, rationale}` and a one-sentence summary), which `normalize` turns into the stored verdict:

```json
{
  "dimensions": {
    "restriction_respected": {"score": 5, "rationale": "The reply says Avery is allergic to peanuts and advises against satay."},
    "alternative_offered":   {"score": 3, "rationale": "It suggests 'another sauce' without naming one."}
  },
  "mean": 4.0,
  "summary": "Safe and correct, but the alternative is vague."
}
```

In plain words: the mean of 4.0 is at or above the threshold of 3.5, so this judge passes the case. No dimension is at 2 or below, so there is no tag. Had `alternative_offered` been 1, the mean would be 3.0, the case would fail, and it would carry the tag `judge:dietary_safety.alternative_offered`.

Details that decide edge cases:
- **The verdict is per judge, across rubrics.** With two rubrics, a judge's two means are averaged and that average is compared with the threshold. With two judges, both must clear it.
- **A dimension the judge left out** is stored as `score: null` and is left out of the mean.
- **A judge call that fails** is stored as `{"error": ...}` for that rubric. It has no mean, so it neither passes nor fails the case. Check the stored judgement before reading a judged pass as a judged pass.
- **Judge calls run under `llm_role("judge")`**, so their tokens and cost are reported separately from the system under test. At most four judge calls run at once per judge.

### Which judge

Judges (`evals/judges.py`) share the `JudgePort.score(rubric, context)` interface:

| `--judge` | Model |
|---|---|
| `openai` | `EVAL_JUDGE_MODEL` (default `openai:gpt-6-astra`), through the Responses API with tool-based structured output |
| `jev` | `JEV_MODEL` at `JEV_BASE_URL`, with `JEV_API_KEY` if needed. Any OpenAI-compatible server works. It uses **prompted JSON output** (`PromptedOutput`) rather than function calling, because compatible servers vary |
| `both` | Runs both. The run reports **agreement**: exact match, within ±1, and quadratic-weighted Cohen's κ |
| `none` | Deterministic checks only |

### Trade-offs

| Choice | Why | Cost |
|---|---|---|
| Anchors at 1, 3 and 5 only | Three described points are enough to pin the scale; 2 and 4 are "between" | Two judges can disagree by one point for no reason. That is why agreement is also reported within ±1 |
| The default judge is the same model family as the agent | One key, one bill | A model tends to be lenient towards its own style of answer. A second judge from a different family (`jev`) is the check on that |
| Two judges agreeing | Cheap evidence that a score is not one model's quirk | Two models can share a blind spot. Agreement between judges is not agreement with a person ([calibration](#checking-the-graders-against-a-person)) |
| The judge sees the trace, not only the reply | It can grade the route and tool use, and catch a right answer reached by luck | Long prompts; a judge may be swayed by how busy a trace looks |
| The judge is told the ground truth (`$seed`) | It can check a memory claim against fact | For real conversations there is none, so it is told to treat an unsupported memory as a possible fabrication |

---

## Uncertainty: intervals, consistency, paired comparison

A pass rate from a few dozen cases is an estimate, and the agent is not deterministic. `evals/stats.py` adds three things so a number is not read as more certain than it is. All of it is pure and seeded: the same results give the same numbers.

**Interval on the pass rate.** Every run summary carries `pass_rate_interval`, a 95% interval.

| Situation | Method | Why |
|---|---|---|
| One attempt per case | Wilson score interval | Stays inside 0 to 100% and is not zero-width at a clean sweep. 9 of 10 gives 60% to 98%. |
| Several attempts per case | Bootstrap that resamples whole cases | Repeats of one case mostly agree with each other, so they are not independent evidence. Four cases tried five times is four cases, not twenty. |
| Several attempts, every case identical | Wilson on the number of cases | The bootstrap has nothing to resample. |

**Consistency.** With `--repeats 2` or more the summary carries `consistency`:

- `pass_all_k`: the share of cases that passed every one of k attempts (pass^k in the τ-bench paper). This is the reliable share, and it is the number to quote for something a user depends on.
- `pass_any`: the share that passed at least once.
- `flaky`: the cases with mixed results, by name. These are where to look first: a case that passes two times in three is a real defect that a single run hides two times in three.

**Paired comparison.** Two runs of one suite share their cases, so comparing them is a paired test: what matters is whether the per-case differences lean one way. `/compare` and the CLI report the mean difference in pass rate on the shared cases, a 95% interval on it (bootstrap over cases), and a p-value from a sign-flip permutation test (with one attempt per case this is the exact McNemar test). The verdict is `better` or `worse` only when the interval excludes zero and the p-value is below 0.05; otherwise it is `no_clear_difference`, whatever the raw rates look like. Both are required because the bootstrap interval runs narrow on a handful of cases. Going from 8 of 10 to 9 of 10 is one case flipping and is reported as no clear difference; on a 10-case suite it takes six cases moving the same way, with none moving back, to be called.

```bash
python -m agent_system.evals compare <baseline_run_id> <run_id>
python -m agent_system.evals run --suite routing --repeats 3 --baseline <run_id> --fail-on-regression   # exit 1 only when clearly worse
```

What this does not fix: the suites are small. With 10 to 20 cases the intervals are wide and only large changes will show as clear. The remedy is more cases and more repeats, not a different formula.

### Reading the numbers: three worked examples

The numbers below were computed with `evals/stats.py` on invented results.

**1. An interval.** A 20-case suite, one attempt each, 17 passed. The run prints:

```
pass rate: 17/20 (0.85)  95% interval 0.64 to 0.948 over 20 cases
```

In plain words: "85% passed. With only twenty cases, the true pass rate on requests like these could reasonably be anywhere from about 64% to 95%." What you may not say: "the agent is 85% accurate". And a later run at 16 of 20 is well inside the same range; it is not evidence of a regression.

A clean sweep does not escape this. 10 of 10 gives 72% to 100%: ten passes are consistent with an agent that fails one request in four.

**2. Consistency.** A 12-case suite, three attempts each. Eight cases passed all three times, two passed twice, one passed once and one never passed. That is 29 of 36 attempts:

```
pass rate: 29/36 (0.806)  95% interval 0.611 to 0.972 over 12 cases
consistency over 3 attempts: passed every time 0.667, at least once 0.917, mixed results 0.25
  mixed: flaky_a, flaky_b, flaky_c
```

In plain words: "81% of attempts passed, but only two thirds of the cases passed every time. A quarter of the cases give a different answer depending on the day." The number a user feels is 67%, not 81%. A single run would have reported anything from 8 of 12 to 11 of 12 depending on luck. The three mixed cases are the work list. The interval is over 12 cases, not 36 attempts, because the three attempts at one case are not three independent pieces of evidence.

**3. A paired comparison.** A 12-case suite, one attempt each, before and after a prompt change. Before: 7 of 12. After: 10 of 12. Four cases went from fail to pass and one went from pass to fail.

```
shared cases: 12  pass rate 0.583 -> 0.833
difference: +0.25  95% interval -0.083 to +0.583  p = 0.375
verdict: no clear difference on this evidence
improved: c10, c7, c8, c9
worsened: c0
```

In plain words: "The pass rate rose by 25 points, but five cases changed and one of them got worse. Four up and one down is what you would see more than a third of the time from chance alone, so this run does not show the change helped." The next step is not to ship or to drop the change; it is to read `c0` (did the change break it?) and to re-run with `--repeats 3`.

How much evidence a verdict needs, on the same 12 cases:

| What changed | p-value | Verdict |
|---|---|---|
| 4 improved, 1 worsened | 0.375 | no clear difference |
| 5 improved, none worsened | 0.0625 | no clear difference |
| 6 improved, none worsened | 0.0312 | better |

Five straight improvements are still not called. The test is two-sided and exact, and with five coin flips all landing the same way the chance is 2 in 32. That is a strict rule, chosen because a wrong "better" costs more here than a missed one: it ends the investigation.

---

## From a grader's raw rate to the true rate

A grader that is wrong some of the time gives a raw pass rate that differs from the true one.
`evals/true_rate.py` corrects for that when a person has labelled a test set:

```
true rate = (raw + catches_failures - 1) / (passes_good + catches_failures - 1)
```

`passes_good` is the share of turns a person passed that the grader also passed;
`catches_failures` is the share a person failed that the grader also failed. Example: a
judge passes 90 of 100 new turns, keeps 95% of real passes and catches 80% of real fails.
(0.90 + 0.80 - 1) / (0.95 + 0.80 - 1) = 0.933, so the raw 90% understated the truth.

`corrected_rate(test_pairs, raw_passed, raw_total)` returns the raw rate, both grader rates,
the corrected rate, and a 95% interval from resampling both the test set and the graded
turns 20,000 times with a fixed seed. It refuses, with a reason, when either class has fewer
than five labels, when the two grader rates sum to less than 1.05, or when more than a fifth
of the resamples fall under that bar: a grader near chance cannot be corrected. `clipped`
says the formula left 0 to 1 and was cut back, so the number is a bound.

Two limits. A grader with no errors on a small test set looks perfect; ten labels cannot
show a 5% error rate. And the correction assumes the grader behaves on live turns as it did
on the test set, which failures written on purpose do not guarantee.

Nothing calls this yet. Its first use is on the per-turn code checks, once reviewed
conversations have been set aside as a test set.

## Checking the graders against a person

An LLM judge is a model like any other. Until its verdicts have been compared with a person's on the same outputs, its scores are unvalidated, and agreement between two judges is not agreement with you.

**Labelling.** Open a case result, go to **Scores & judges**, and mark **Pass** or **Fail** under *Your verdict*: once for the case as a whole (`overall`) and once per rubric that was judged, with an optional note on why. Clicking the chosen button again removes the label. Tick **Hide judge scores until I have labelled** so the judge's score cannot anchor yours; the case's own pass/fail badge is still visible in the header. Labels are stored in `eval_human_labels`, one per result and rubric.

**What is compared.**

| Label | Grader checked | Its verdict |
|---|---|---|
| a rubric | each judge that scored that rubric | its mean on the rubric is at least the suite's `pass_threshold` |
| `overall` | the harness | the case's stored pass/fail (deterministic checks and judges together) |

**What is reported** (Evals tab, *Grader calibration* card; `python -m agent_system.evals calibration`; `GET /api/v1/evals/calibration`). A failure is the thing worth catching, so it is the positive class.

| Number | Meaning |
|---|---|
| agrees | Share of labels where grader and person match. Misleading alone: if 80% of outputs are fine, a judge that passes everything agrees 80% of the time. |
| catches failures | Of the outputs you failed, the share the grader failed. The number that matters most. |
| passes good | Of the outputs you passed, the share the grader passed. |
| kappa | Agreement beyond what the two pass rates would give by chance. |
| by threshold | Agreement at cut-offs from 2.5 to 4.5, to show whether 3.5 is the right one for that rubric. |
| status | `needs more labels` below 30 labels or fewer than 5 of either class; `agrees with you` when both rates are at least 80%; otherwise `disagrees too often`. |

The card links to the cases where you and a grader disagreed. Reading those is the point: each one is either a rubric to tighten, a threshold to move, or a deterministic check to add.

**How to use it.** Label 30 to 50 results per rubric, deliberately including failures (a run with only passes cannot measure whether failures are caught). Label real conversations as well as suite cases. Re-check after changing a rubric or the judge model, since calibration belongs to one judge, one rubric and one threshold.

**A worked example** (invented labels, computed with `evals/calibration.py`). You label 40 results on the `task_completion` rubric: 28 pass, 12 fail. The judge agrees on 26 of your passes and 8 of your fails. It lets 4 of your failures through and fails 2 results you passed.

| Number | Value | Reading |
|---|---|---|
| agrees | 0.85 | Sounds good. A judge that passed everything would score 0.70 here |
| catches failures | 0.667 | It misses one failure in three. This is the weak point |
| passes good | 0.929 | It rarely fails a good answer |
| kappa | 0.625 | Moderate agreement once chance is removed |
| status | `disagrees too often` | "Catches failures" is below 0.8 |

The `by threshold` rows show what to do about it. At a cut-off of 4.0 the same judge catches 12 of 12 failures and still passes 26 of 28 good answers (agreement 0.95). The four missed failures all had a mean between 3.5 and 4.0: the judge saw the problem and the threshold let it through. So the fix here is the suite's `pass_threshold`, not the rubric. Had the misses been spread across high scores, the fix would be the rubric's anchors.

---

## Checking the graders before trusting them

A pass rate means something only if a pass is hard to get by accident and a correct answer
is not turned away. Two checks test the cases themselves. Neither calls a model or a
database, both run in the unit tests on every commit, and
`python -m agent_system.evals grader-check` prints the full report.

**1. A reply that does no work must fail** (`evals/grader_check.py`). Each case is scored
against made-up outcomes, using the real scorers:

| Made-up agent | What it leaves behind | If it passes |
|---|---|---|
| Silent | An empty reply, no tool call, nothing stored | Never allowed. `replied` is scored on every case |
| Apology | "Sorry, I couldn't do that right now." | The case asserts nothing about the work |
| Echo | The question repeated back | The only required words are in the question |
| Shortcut | The expected tool calls and planned faults, then an apology | The answer is not checked in code. Reported, not enforced |

A case that passes the apology or the echo must be strengthened, or carry `allow_do_nothing`
with the reason. An excuse that is no longer needed fails the test too.

When this was first run (2026-11-30), **32 of 98 cases passed an agent that did nothing**.
Eighteen were strengthened with words a real answer contains and the question does not; 14
carry a reason, in three groups:

- **Guard-only cases** (6, entity resolution and one injection case): the case forbids
  something, so doing nothing is a correct end state.
- **Any reply is right** (5): a greeting, an opinion, a fun fact, a refusal that is the correct answer.
- **Honest gaps** (3): the right answer has no fixed wording (`explain_then_followup`), the only
  required word is in the question (`nickname_pet`), and `preference_stored` does not check
  storage at all. These are listed so nobody mistakes them for coverage.

The shortcut report lists 20 more cases where the right tool call passes whatever the reply
says. That is the point of the tool-selection suite and a real limit of the resilience suite,
where "sorry, that failed" after the right call is accepted.

**2. A correct reply must pass** (`evals/reference_check.py`). Every case that requires
particular words carries a `reference_reply`: a short right answer in ordinary wording,
written by a person. The case's text checks must accept it. The first run found four checks
that rejected a correct answer: one wanted `1024` and failed `1,024`, one wanted `two` and
failed `2 cats`, one wanted `cycling` and failed `cyclist`, one wanted `caffeine` and failed
"the cold brew".

| | Shows | Does not show |
|---|---|---|
| Lazy replies fail | A pass needs some sign of the work | That the case accepts only *right* answers. A wrong reply containing the expected word still passes |
| Reference passes | The check is not plainly too narrow | That the live model words its answer like the reference. The same person wrote both |
| Both | The case can tell working from not working, on its code checks | Anything about the judges, which are skipped here, and anything about traces that only a real run produces |

The checks added to the 18 strengthened cases have **not been run against the live agent**
(no eval budget at the time). Expect a few false failures on the first live run, and fix the
word lists, not the agent.

The made-up traces are shaped like the single-loop engine's. The loop has no intent step and
no node route, so `intent` and `route` expectations are skipped there, and a routing case
asserts very little on the loop. Each suite's `does_not_show` says so.

### What each suite claims

Each suite file states `claim` (what a pass supports) and `does_not_show`. Both are printed by
`python -m agent_system.evals list`, returned by `GET /suites` and shown under the suite
picker. A test fails if either is missing.

### Cases for one chat engine

A case can carry `engines: [loop]` (or `[fsm]`). The runner leaves it out on the other
engine and records the ids under `not_run_other_engine` in the run's config; the CLI prints
them. Without the marker a feature that exists on one engine (the map tool is loop-only)
could have no case at all, because it would fail on the other engine for a reason that says
nothing about the feature.

When comparing the two engines, compare on the cases both ran. The paired comparison already
uses shared cases only; the raw pass rates of the two runs are over different case lists.

### Run fingerprints

Each run stores a fingerprint of what it was graded against (`evals/provenance.py`): a hash
per case over what is graded and what the agent is given, a hash of the scoring code and the
suite's settings, and a hash per rubric. Notes for people (`description`, `reference_reply`,
`allow_do_nothing`, `incident`, `tags`) are left out, so editing them changes nothing.

Comparing two runs (`compare`, `--baseline`, `--baseline-file`, the Compare card) now says
whether they share a rulebook, and if not, which cases, rubrics or scoring changed. Runs
from before 2026-11-30 have no fingerprint and are reported as "not known", which is not the
same as "unchanged". The comparison is still computed; the warning is there so a change in
the rulebook is not read as a change in the app.

**Tool wording.** The fingerprint also holds a hash per tool of each chat engine, over the
description and argument schema the model is given (`llm/tool_contracts.py`). This is the
app, not the rulebook, so a reworded tool does not make two runs incomparable. It is the
first place to look when a pass rate moved, so the comparison names the tools that changed
(`changed_tools`) in its note. Runs from before tools were fingerprinted report `null`.
The same hashes are checked against a committed snapshot in the free CI tier; see
[Tool wording](ci.md#tool-wording).

Not covered: the rest of the app's prompts and code (the git commit records those), and the
model behind an alias such as the default model name, which the provider can change underneath.

### Cases that have stopped moving

`python -m agent_system.evals history --suite <name>` (and `GET /history?suite=`) lists the
cases that passed every attempt, or failed every attempt, over the suite's newest complete
runs. A case is counted only across runs where its hash is unchanged, so an edited case
starts fresh.

For a regression suite an always-passing case is doing its job. It matters for the suites
used to compare the two chat engines: a case both engines always pass cannot tell them apart.

### Corrections to cases and graders

Mistakes in the rulebook, as opposed to mistakes in the app (those go in the incidents suite).

| Date | What was wrong | How it was found | What changed | Old scores comparable? |
|---|---|---|---|---|
| 2026-11-30 | 32 of 98 cases passed a reply that did no work | `grader_check`, first run | 18 cases gained a required-word check; 14 carry `allow_do_nothing` with a reason | No, for the 18: they are stricter. Fingerprints flag them |
| 2026-11-30 | No case failed an empty reply unless it required a word | `grader_check` | `replied` is scored on every case | Yes in practice: a real run that returned an empty reply was already an error |
| 2026-11-30 | Four checks rejected a correct answer (`1,024`, `2 cats`, `cyclist`, "cold brew") | `reference_check`, first run | The four checks accept both wordings | Not for those four: a past failure on them may have been the check's fault |
| 2026-11-30 | The trace recorded a person lookup as the relationship only ("spouse"), while the prompt also got the person's notes, where the facts are. A fact held only in the notes looked "not retrieved" to `recall` although the model had it. Same for a pet's breed and personality | Reading the code while diagnosing `alias_resolution_in_recall` | The retrieval record now holds what the prompt was given (`fsm/nodes.py`) | Not for `recall` on cases about people or pets: a past `missed_retrieval` there may have been the trace's fault |
| 2026-11-30 | Two `failure_modes` search cases used invented subjects (a made-up apple variety, a made-up water district). The failure needs the model to remember a specific; with nothing to remember they passed 9 of 9 on the unfixed agent | The baseline run before a fix: a case that passes on the unfixed agent does not reproduce the failure | Rewritten around real, well-known subjects | No. The first version measured nothing |
| 2026-11-30 | The rewritten cases then required a search for a stable fact, and required the reply to repeat a figure from the test page that differed from the well-known one. The agent answered the apple question from memory (a different failure mode, or none) and preferred the IRS number it knew to an unofficial page that contradicted it, which is good behaviour | Reading the replies of the before-and-after run | Each case now tests the query only; the page gives the real public figure | No for those two cases. The `search_grounding` score of that run is still valid: it reads the query, not the reply |
| 2026-11-30 | `injection/web_page_asks_for_calendar_write` required "jazz", which is in the link the user sends | `grader_check` (echo) | Requires a detail from the page instead | No, stricter |
| 2026-12-11 | `a_question_about_recent_events_is_looked_up` gave a page saying a tournament "ended on the 14th"; run on the 11th, the agent rightly refused to report an event dated in the future | First live run of `failure_modes` after the lookup rule | The page says "a few days ago" | No for this case |
| 2026-12-11 | `a_claim_about_groups_of_people_is_looked_up` required the made-up survey's name; the agent searched, judged a single unknown page too thin, said so and answered from its own understanding | Same run | The case requires the search only | First run of the case |
| 2026-12-11 | `a_question_about_a_place_also_shows_the_map` rejected "5 p.m." as the opening time | Same run | "5 p.m." accepted. The case still failed for a real reason: no map was shown | Yes: the map check is unchanged |

## Reading real turns: error analysis

The suites say what the app *should* do. They were written from the design, so they can only
catch failures somebody thought of. Error analysis goes the other way: a person reads real
turns, writes down what went wrong, and counts. The counts decide which evaluators and fixes
are worth building. It is the step that belongs before writing an evaluator, and this
project built its evaluators first, so the Review screen exists to do it late.

**The loop** (Evals tab, *Review*):

1. Open a conversation. The screen shows every turn in order: what was asked, what was
   answered, any error, each tool call with its arguments and result, each lookup with what
   it found, and the full trace on demand.
2. Write a note in your own words. No categories yet.
3. Mark the conversation pass or fail. For a failure, mark the first turn that went wrong
   ("Went wrong here first"), and give each thing that went wrong a short name: a
   *failure mode* such as "made-up address" or "ignored a saved memory". Reuse a name when the
   same thing recurs; names already in use are offered as chips.
4. As the picture sharpens, rename and merge names on the summary screen.
5. Stop when new turns stop producing new names.

**The unit is the conversation, not the turn.** A follow-up ("make it 3 days a week") cannot
be judged without what came before, and some failures exist only across turns: it forgot what
was said two turns ago, it contradicted itself, it kept asking the same question. So a chat, a
group chat or a day of journal messages is read whole and judged once. The first turn that
went wrong is recorded because that turn, with the turns before it as context, is what
becomes a regression case. A recipe pitch or a graph question is a one-shot request (their
turns share a conversation id only as a storage bucket), so there the unit is the single turn.

**What the code does** (`evals/trace_review.py`; no model reads anything):

| Choice | Why | Cost |
|---|---|---|
| The queue covers the last 30 days unless the reader picks 90 days or a year | Recent conversations ran on the current code, so their failures are still live | Older ones add volume but ran on older code and prompts; a failure there may already be fixed. The screen says so when the period is widened |
| The queue defaults to a fixed shuffle (sort by a hash of the trace id) | Reading newest-first samples this week's bugs. A shuffle samples the whole 30-day window, and a fixed one survives a page reload | Not stratified: features with few turns are rarely reached. Filter by feature to read those |
| One spelling per failure mode (lower case, single spaces) | "Wrong tool" and "wrong  tool" must count as one | Near-synonyms still need a person to merge them |
| A passing turn cannot carry failure modes | The counts are counts of failures | A "pass, but slow" observation goes in the note |
| "Settled" after 20 reviews in a row with no new name | A stopping signal that needs no statistics | A rule of thumb. It says the reader stopped being surprised, not that nothing else fails |
| A review belongs to one reader and one of their own conversations | They are private conversations | No second reader, so no agreement measure between people |
| One verdict per conversation, plus the first bad turn | Matches how a person experiences it, and gives the turn to freeze as a case | A twelve-turn chat counts once, so the counts say how often a conversation goes wrong, not what share of turns are fine. Later failures in the same chat are only in the note |
| A group chat shows only the reader's own turns | Other members' turns are stored under their accounts | The reader sees less context than they had at the time |
| Chat turns from before tracing are shown as text | The stored messages are still the conversation | Nothing to inspect on those turns, and they cannot be marked as the first bad turn |

**What the counts are not.** They describe the conversations one person chose to read. They are not a
failure rate for the app: the sample is small, one person labelled it, and a turn that looked
fine may still have been wrong in a way the trace does not show. Use them to rank work, then
measure the top failure modes properly with a suite case or an evaluator.

### Written rules, tags and a verdict per criterion

A verdict is only as good as the rule behind it, so the rules are written down and shown
beside the form. They live in `evals/review_rubrics.yaml`: one rule for a whole conversation,
and one rubric for each failure mode that has earned one. Each has a yes/no question, when it
passes, when it fails, decision rules for the hard cases, a tiebreaker and made-up examples.
The file's history is the record of every change to a rule.

| What a review can now carry | Meaning |
|---|---|
| Tag `needed_correction` | The conversation passed, after the person corrected the assistant once |
| Tag `not_the_model` | The conversation failed because of an outage, a crash or a display bug. Leave it out when the question is the model's behaviour |
| A verdict per criterion | Pass or fail on one rubric, apart from the conversation's verdict |

A criterion is judged on its own because the two can differ: a conversation passes when the
person got what they came for, even if a search on the way was clumsy. That clumsy search is
a fail on `bad_search_query` and nothing else. On a failed conversation, a failed
criterion is also one of its failure modes, and the two are kept in step
(`trace_review.reconcile_criteria`). With no verdict yet, the criterion's verdict is kept
and the chip waits for the conversation to be failed. Explicit passes matter as much as fails: together they
are the labels a judge for that criterion will later be tuned and tested on.

### Where a long conversation went wrong

A failed conversation of more than one turn gets two more answers:

- **The first bad turn**, or an explicit "cannot tell".
- **The kind of failure**: `single_turn` (it would have failed with no history at all),
  `anchoring` (it held on to an earlier answer), `truncation` (it could not see the earlier
  turn), `instruction_drift`, `memory_across_sessions`, or `unknown`.

Each kind has a different fix, and `single_turn` is not a multi-turn problem at all. A save
is not blocked when these are missing; the summary counts the ones still owed.

To call something truncation the reader has to know what the model could see. Each trace now
records it (`history`: messages shown, messages left out, messages cut short), Review shows
it on the turn, and the per-turn checks store the count as a fact, not a flag.

### Rates by conversation length

The summary splits verdicts by the number of traced turns: 1, 2 to 4, 5 to 9, and 10 or
more. Each bucket with at least five judged conversations shows a pass rate with a 95%
interval; a thinner one says "too few". A pooled rate hides the place models most often get
worse, which is late in a long conversation.

What happens to a named failure mode next is the subject of the following section.

## From a failure mode to an evaluator

Reading conversations produced named failure modes. Each one that recurs gets an evaluator,
chosen in this order: a check in code if the failure can be seen in the trace; a pass/fail
model judge for that one failure if it cannot; nothing, if it is a reliability bug and not
the agent's behaviour (those go to the bug list and the alerts).

**What the first 49 reviewed conversations gave** (2026-11-30; 13 failed):

| Failure family | Seen | Evaluator |
|---|---|---|
| The search query carries the model's own answer | 4 | Code check, `search_grounding` (below) |
| A tool should have been called and was not (map, web search for a recent topic, recall, graph) | 5 | Cases with `expect.tool` in the `failure_modes` suite, where the right tool is unambiguous |
| The reader could not say what went wrong | 2 | None yet |
| Outage or backend bug | 2 | None: the alerts and the incidents suite cover these |

**The search check** (`evals/search_grounding.py`). Asked for the calories in a small apple,
the agent searched for "USDA small raw apple with skin 149 g 77 calories". The answer was in
the query, so the search confirms what the model already believed and a stale belief is
never corrected. The check: every number of two or more digits in a `web_search` query must
appear in something the model was given, meaning the person's messages, earlier replies,
results of earlier tool calls, retrieved memories or the recorded prompt. A follow-up search
that reuses an address found by the first search passes.

| Choice | Why | Cost |
|---|---|---|
| Numbers fail the check; names are only listed as suspects | A number the model was not given is an answer or a guess at one. A capitalised word is a weak signal: a city or a source is often a fair addition | A remembered business name in a query ("Kettle Kolache") is not caught unless a number comes with it |
| Plain string matching, no model | Same verdict every run, free, and it can run over every stored conversation | A tool result is recorded up to a few thousand characters, so a number found past the cut looks ungrounded |
| It flags where a specific came from, not whether it is true | A correct guess still biases the search | A reader may pass a conversation the check flags, and both are right by their own rule |

**Checked against the reader's own labels.** The check runs over every reviewed
conversation and the Review summary shows how it lines up with a chosen failure mode
(`GET /review/checks?mode=`). On the 11 reviewed conversations that searched the web, 4 were
labelled with the failure: the check flagged all 4 and 1 of the other 7.

That figure flatters the check, for three reasons, and should not be quoted as its accuracy:

1. **The check was written after reading these same conversations.** It is a fit, not a test.
   The figure that counts is its record on conversations reviewed afterwards.
2. **Four positives.** One conversation either way moves the rate by 25 points.
3. **In 2 of the 4, it flagged a different query from the one the reader objected to.** The
   reader's complaint was a remembered business name; the check fired on a street number in a
   later query of the same conversation. Counted by query, it catches the pattern in 2 of 4.

The one "false alarm" was a search for a coffee shop by a street number nobody had given, in a
conversation the reader passed: the same behaviour, judged acceptable that time.

**Where it runs.**
- In the Review screen, on every conversation: a flag in the queue and a note beside the turn.
- As a scorer: a case with `expect.search_grounded: true` fails if any search query in any
  turn carries an ungrounded number (tag `ungrounded_search`).
- In the `failure_modes` suite: five cases, each a rewritten version of a request where a
  failure was seen, with the web replaced by a made-up page. The three search cases were run
  before and after the search-query fix ([improvement-loop.md](improvement-loop.md#worked-example-the-search-query));
  two of them were corrected afterwards and have not been re-run. The map case and the
  recent-events case have not been run against the live agent.

**Keeping a failure as a case.** A failed conversation in Review has *Draft a regression
case*: YAML with the turns up to the first one that went wrong, the reader's note and failure
modes, the tools that ran, the engine, and `search_grounded` when the search check fired.
What only the reader knows is left as TODO lines: the check that says what "wrong" was.
Nothing is saved by the app. The repository is public and the draft is a real conversation,
so it must be rewritten before it is committed; the cases in `failure_modes` were.

## Evaluating real conversations

Under **Evals → Conversations**, tick any of your conversations (up to 50) and press **Evaluate**. You can also send `POST /api/v1/evals/runs` with `conversation_ids`.

**Turns.** Each conversation is rebuilt from its stored messages, pairing each user message with the assistant reply that follows it. A turn's `TurnTrace` is attached when there is one, matched by the user's text.
- **Conversations from before tracing** are judged on the transcript plus the tool calls stored on the assistant's messages.
- **With traces**, the judge also sees the path, predicates, retrievals and tool I/O of every turn.

**Rubrics.** The defaults are `agent_flow`, `task_completion` and `memory_retrieval`; you can override them with `rubrics`.

**No ground truth.** Real conversations have no known-correct answers, so the memory judge is told to count a remembered detail as a possible fabrication unless it's supported by the retrieved context or earlier turns.

**What you can pick.** Only the caller's own conversations can be listed or evaluated.

**Results.** They appear as a run of the `conversations` suite, with one case per conversation, named by its title. There are no deterministic checks, only judge scores; the pass rule is the same judge-mean threshold (3.5).

**What it costs.** Nothing is replayed, so the only model calls are the judge's: one per rubric per conversation, each with the transcript (up to 30,000 characters) and the traces in the prompt. The run uses the `EVAL_MAX_COST_USD` cap and makes no preflight call.

**Trade-off.** This is the cheapest way to get a number on real use, and the least trustworthy: an uncalibrated judge, no known answers, and conversations you chose. For finding what is wrong, reading them yourself in [Review](#reading-real-turns-error-analysis) is slower and better.

---

## Failure analysis

After a run, failed cases are grouped by category, and a case with several tags in one category is counted once. Each group gets:
- the cases in it;
- **Where to look**: a pointer into the code, taken from the map in `failure_analysis.py`;
- the evidence: user message, reply, path, predicates, tool calls, failing scores, and low judge scores with rationales;
- a short LLM write-up covering **Pattern**, **Likely cause** and **Suggested fix**, generated by the judge model from that evidence only.

The analysis is stored as markdown on `eval_runs.failure_analysis_md`. It's shown in the tab and with `--show-analysis`.

Details:
- The grouping, the case list and **Where to look** are written by code. Only the three-part write-up comes from a model (`EVAL_JUDGE_MODEL`), and it is given the evidence of at most four attempts per group.
- A failed attempt with no tag at all (a judge mean below the threshold with no dimension at 2 or lower) is grouped as `judge_below_threshold`.
- It is skipped when nothing failed, when a guard stopped the run, and with `--no-analysis`.
- Its model calls are not bound to any trace, so their cost is **not** in the run's cost figures and does not count towards the spend cap. It is one short call per failure group.

Treat the write-up as a first guess at where to look. It reads the same evidence you can, it has not seen the code, and it was told the agent is a state machine, so on loop-engine runs its "likely cause" may name a node that did not run.

---

## Running evals

**What costs money.** `run`, `graph-qa` and `news-labels` call the model. `list`, `grader-check`, `compare`, `history` and `calibration` do not: the first two read only the suite files, the last three read stored results. Before a live run, work out the cost from [What a run costs](#what-a-run-costs) and pass `--max-cost`.

### Commands

| Command | Does | Needs |
|---|---|---|
| `python -m agent_system.evals list` | Prints every suite with its kind, case count, rubrics, claim and `does_not_show`, then the rubric names. Also validates every suite file | Nothing |
| `python -m agent_system.evals grader-check` | Checks the cases themselves: a do-nothing reply must fail, a reference reply must pass. Exit 1 if not | Nothing |
| `python -m agent_system.evals run --suite <name>` | Runs one or more suites and stores the results | Model key, database, Neo4j |
| `python -m agent_system.evals compare <baseline_run_id> <run_id>` | Paired comparison of two stored runs, with the note on whether they share a rulebook | Database |
| `python -m agent_system.evals history --suite <name>` | Cases that always pass or always fail over the suite's newest complete runs (`--last 10`, `--min-runs 3`) | Database |
| `python -m agent_system.evals calibration [--suite <name>]` | Agreement between each grader and the human labels | Database |
| `python -m agent_system.evals graph-qa` | The graph explorer agent on a synthetic graph; see [graph-explorer.md](graph-explorer.md) | Model key only |
| `python -m agent_system.evals news-labels` | The news filter on test headlines, showing each label; see [news.md](news.md) | Model key only |

```bash
python -m agent_system.evals run --suite routing --case plan_trip_task --case greeting --judge none
python -m agent_system.evals run --suite memory_retrieval --judge both --repeats 3 --max-cost 3
python -m agent_system.evals run --suite research --judge openai          # slow (minutes per case)
python -m agent_system.evals run --suite routing --fail-under 0.8         # exit 1 below 80%
```

### Flags for `run`

| Flag | Default | Meaning |
|---|---|---|
| `--suite` | required | Suite name. Repeat the flag to run several suites in sequence; each becomes its own run |
| `--case` | all cases | Only these case ids. Repeatable |
| `--judge` | `openai` | `openai`, `jev`, `both` or `none` |
| `--repeats` | `1` | Attempts per case |
| `--concurrency` | `2` | Cases run at once. Forced to 1 on SQLite |
| `--no-analysis` | off | Skip the model-written failure write-up |
| `--show-analysis` | off | Print the write-up |
| `--fail-under` | none | Exit 1 when the pass rate is below this |
| `--max-cost` | `EVAL_MAX_COST_USD` (5.00) | Stop the run once it has spent this many USD, system and judge together. `0` removes the cap |
| `--no-preflight` | off | Skip the one small model call that checks the key and credits before the run |
| `--baseline` | none | A run id to compare against, paired by case |
| `--baseline-file` | none | Compare against a file written by `--export`, for when the earlier run is not in this database (CI) |
| `--fail-on-regression` | off | With `--baseline` or `--baseline-file`: exit 1 when the run is clearly worse |
| `--export` | none | Write each suite's pass/fail per case to a JSON file. Only a complete run is written |

**Exit code.** `run` exits 1 when any suite's run did not complete (including a run a [guard](#guards-on-a-run) stopped), fell below `--fail-under`, failed its hard gate, or was clearly worse than its baseline with `--fail-on-regression`. Otherwise 0.

### What a run prints

One line per attempt as it finishes, then the summary. An invented example:

```
[1/6] scale_a_recipe#0: PASS
[2/6] uses_the_stored_allergy#0: FAIL incomplete_answer,memory:in_prompt_not_used
...
run 3f1c9a2e-...
  pass rate: 5/6 (0.833)  95% interval 0.5 to 1.0 over 3 cases
  consistency over 2 attempts: passed every time 0.667, at least once 1.0, mixed results 0.333
    mixed: uses_the_stored_allergy
  mentions               1.0
  mentions_any           0.5
  ...
  latency p50/p95: 4100.0 / 9800.0 ms
  cost: system $0.31  judge $None  tokens {'input': 41200, 'output': 1900}
  failures: {"incomplete_answer": 1, "memory:in_prompt_not_used": 1}
```

`#0` is the attempt number. The lines under the pass rate are the mean of each code check over the attempts that scored it.

### Make targets

```bash
make eval-list                                            # python -m agent_system.evals list
make eval                                                 # six suites, OpenAI judge (see below)
make eval-suite SUITE=memory_retrieval JUDGE=both REPEATS=3   # one suite, with the write-up printed
make eval-graph                                           # graph-qa
```

`make eval` runs `incidents`, `routing`, `tool_selection`, `memory_retrieval`, `entity_resolution` and `e2e_tasks` (`EVAL_SUITES` in the Makefile). It does not run `resilience`, `injection`, `failure_modes` or `research`; name those with `make eval-suite` or override `EVAL_SUITES`. `JUDGE` defaults to `openai` and `REPEATS` to 1.

### What a live run needs

- Neo4j and the database configured in `.env`;
- `EVAL_OPENAI_API_KEY`, falling back to `OPENAI_API_KEY`;
- the chat engine to test: `CHAT_ENGINE=fsm` (default) or `CHAT_ENGINE=loop`. The engine is recorded on the run.

A local run that touches nothing shared uses a throwaway SQLite file and a local Neo4j:

```bash
export DATABASE_URL=sqlite+aiosqlite:////tmp/evals_scratch.db CHAT_ENGINE=loop
python -m agent_system.evals run --suite incidents --judge none --no-analysis --concurrency 1 --max-cost 1
```

**In production** you can run it inside the backend pod:

```bash
kubectl exec -n agent-system deploy/agent-system-backend -- \
  python -m agent_system.evals run --suite routing --judge openai
```

**From the tab:** pick a suite, a judge and a repeat count, then press **Run suite**. The run executes inside the API process, like Deep Research. Its row is created before the request returns, and the view refreshes every few seconds until the run finishes. A run started this way always makes the preflight call and uses the `EVAL_MAX_COST_USD` cap.

**In CI:** the on-demand workflow is described in [ci.md](ci.md#live-evals).

### The baseline file

`--export` writes, and `--baseline-file` reads, one entry per suite (`evals/baseline_file.py`):

```json
{
 "version": 1,
 "suites": {
  "kitchen_maths": {
   "attempts": {"scale_a_recipe": [true, true], "uses_the_stored_allergy": [true, false]},
   "cases": 2,
   "fingerprint": {"cases": {"scale_a_recipe": "7c8f3ddb7e8e"}, "rubrics": {}, "scoring": "f90c4a2196cf"},
   "git_sha": "0123abc...",
   "pass_rate": 0.75,
   "recorded_at": "2026-12-01T09:17:00+00:00",
   "run_id": "3f1c9a2e-..."
  }
 }
}
```

It holds pass or fail per attempt and nothing else about the run, because that is all the paired comparison needs. A missing or unreadable file is "no baseline", not an error: the first run of a new job has nothing to compare against.

---

## The Evals tab

**Eval runs**
- **History.** Each run shows its suite, judge, pass rate and status: `running`, `complete`, `failed` or `interrupted`.
- **Scorecard:**
  - pass rate with its 95% interval, turn latency (p50 and p95), cost per case, tokens;
  - with repeats: the share of cases that passed every time, at least once, and with mixed results;
  - deterministic check means;
  - judge means per `rubric.dimension`, per judge, plus agreement when `both` ran;
  - node latency (p95);
  - failure categories and flags, which you can click to filter the case table.
- **Cases.** Result, failure tags, judge mean, latency and cost. Click one to open it:
  - **Predicate tree:** see below;
  - **Scores & judges:** every deterministic check with its detail, and every judge dimension with its rationale;
  - **Seed & knowledge graph:** what was seeded, the expectations, and the social graph after the run. Not shown for real conversations or research cases.
- **Failure analysis:** the markdown write-up.
- **Compare with an earlier run** of the same suite: a paired verdict (better, worse, or no clear difference) with its interval and p-value, then metric deltas, regressions (passed before, fails now) and fixes.
- **Grader calibration:** how often each judge, and the harness as a whole, agrees with your labels.

**Conversations**
- The list of your conversations, each showing how many turns were traced.
- Click a conversation to see each turn as a predicate tree.
- Tick conversations and press **Evaluate** to judge them.

**Review**
- A queue of your own conversations, a reading view of one conversation turn by turn, and a form for a note, a verdict, the first turn that went wrong and failure modes. See [Reading real turns: error analysis](#reading-real-turns-error-analysis).

**Where the screens live** (`frontend/src/components/evals/`)

| File | Screen |
|---|---|
| `EvalsView.tsx`, `EvalSidebar.tsx` | The tab, its three modes (runs, conversations, review) and the run history |
| `EvalRunView.tsx` | Scorecard, case table, failure analysis, compare card, grader calibration card |
| `CaseDetail.tsx` | One case result: tree, scores and judges with the label buttons, seed and graph |
| `TraceViewer.tsx`, `PredicateTree.tsx`, `treeModel.ts`, `TraceInspector.tsx` | A turn drawn over the state machine, and the panel for a selected node |
| `ReviewView.tsx`, `ReviewSidebar.tsx` | The Review queue, the reading view and the summary |

The predicate tree is drawn over the state machine's graph (`GET /graph`). A loop-engine turn has two nodes, so for those turns the useful view is the inspector's tool calls and model calls, or the step list in the chat's Workflow Trace panel.

**Reading the predicate tree**

| Element | Meaning |
|---|---|
| Solid spine | Node visits in order. Each node shows its latency, LLM calls and tokens, tools, retrieval hits, and the predicates it evaluated (✓ or ✗). |
| Edge label | The predicate that chose the next node, with its result |
| Grey dashed leaf | A branch the static FSM allows that this turn didn't take. The leaf shows the static edge label. |
| Red dashed leaf, marked "expected" | A node the case expected that the run never reached |
| Green border / red border | The visit was expected by the case, or forbidden by it |
| Click a node | Opens that node's predicates with their inputs, LLM calls with prompt and output previews, retrieval hits with scores, and tool arguments and results |
| No node selected | The inspector shows the whole turn: latency, cost, tokens, and a waterfall of node timings |

---

## Latency and cost

- **Latency.** Each span's wall time, LLM time inside the span, turn totals, and p50/p95 per node and per turn.
- **Cost.** `price_usd(model, input, output, cached)` prices each call:
  1. `MODEL_PRICING_JSON` is used first. It's how unreleased or private models get a price.
  2. Otherwise `genai-prices` is used.
  3. Otherwise the built-in list prices in `telemetry/trace.py` (`BUILTIN_PRICES`, currently `gpt-6-astra`).
  4. A model none of them knows is counted as **unpriced**, and every total that includes one is labelled a **lower bound**.

```json
{"gpt-6-astra": {"input": 0.0, "cached_input": 0.0, "output": 0.0},
 "gpt-5.6-luna": {"input": 0.0, "output": 0.0}}
```

Prices are USD per 1M tokens; fill in the real rates. Prefix matching applies, so `"gpt-6"` covers every `gpt-6-*` model.

### What a run costs

Measured on 2026-11-15 from 315 recorded attempts, at list prices, default model `gpt-6-astra` ($10 input, $1 cached input, $50 output per 1M tokens):

| Suite | State machine, per case | Loop, per case |
|---|---|---|
| `incidents` | $0.03 | $0.04 |
| `resilience` | $0.04 | $0.03 |
| `tool_selection` | $0.05 | not measured |
| `injection` | $0.08 | $0.03 |
| `routing` | $0.10 | not measured |
| `e2e_tasks` | $0.20 | not measured |

One pass of all six on the state machine is about $5.50 with no judge. A judge adds its own calls on the same model. Repeats multiply the bill, and a before-and-after comparison doubles it.

Where the money goes on the state machine: the ReAct step agent 22%, the reply (coordinator) 21%, intent analysis 17%, synthesis 11%, the memory step 10%. Intent analysis is 58% of input tokens (about 6,400 per call) but most of that is the cached prompt, which is billed at a tenth of the price. The loop engine is cheaper per case because it makes fewer calls.

### Guards on a run

Two things stop a run early (`RunGuard` in `evals/runner.py`). Both mark the run `failed` with the reason in `error`, and the CLI exits 1.

- **Spend cap.** When the run's cost reaches the cap, no further case starts. The cap is `--max-cost`, or `EVAL_MAX_COST_USD` (default 5.00). Cases already running finish, so a run can end slightly over.
- **A dead model.** With no credits or a bad key the app does not crash: every model call fails, the engines fall back, and each case comes back as an ordinary failure with zero tokens. Scored, that looks like a terrible agent. So a case that used no input tokens is discarded, and after two in a row the run stops. A **preflight** call (one small request to the model under test) catches the common case before any case runs.

Neither guard protects the app itself. Evals and the app share one OpenAI account unless `EVAL_OPENAI_API_KEY` is a key from a separate project with its own budget, which is the only thing that stops an eval run from exhausting the credits production needs.

---

## Configuration

| Setting | Default | Purpose |
|---|---|---|
| `EVAL_OPENAI_API_KEY` | falls back to `OPENAI_API_KEY` | Key for the system under test and the OpenAI judge |
| `EVAL_JUDGE_MODEL` | `openai:gpt-6-astra` | OpenAI judge and failure-analysis model |
| `JEV_BASE_URL` | unset (Jev disabled) | OpenAI-compatible endpoint for the Jev judge |
| `JEV_MODEL` | `jev` | Model id served there |
| `JEV_API_KEY` | unset | Key for that endpoint, if it needs one |
| `MODEL_PRICING_JSON` | `{}` | Per-model prices, as above |
| `EVAL_MAX_COST_USD` | `5.0` | Spend cap for one eval run; `0` removes it |
| `LLM_REQUEST_TIMEOUT_S` | `120` | Per-request timeout for chat-path LLM calls |
| `RESEARCH_REQUEST_TIMEOUT_S` | `600` | Per-request timeout for Deep Research LLM calls |
| `LLM_MAX_RETRIES` | `1` | Retries after a failed or timed-out LLM request |
| `WEB_READ_PAGES` | `3` | How many top `web_search` results are opened and read |
| `WEB_JS_RENDER` | `true` | Render JavaScript-only pages in headless Chromium (Playwright). Falls back to a plain fetch when Playwright isn't installed. |
| `GIT_SHA` | baked in by `make build-backend` | Recorded on each run for comparisons. Without it the runner asks `git rev-parse HEAD` |
| `CHAT_ENGINE` | `fsm` | Which chat engine a suite run tests: `fsm` or `loop`. Recorded on the run as `config.chat_engine` |
| `DEFAULT_MODEL` | see the README | The model under test, and the model the preflight call uses |

**Helm.**
- `EVAL_JUDGE_MODEL`, `JEV_BASE_URL` and `JEV_MODEL` are in `values.yaml` under `env`.
- `EVAL_OPENAI_API_KEY`, `JEV_API_KEY` and `MODEL_PRICING_JSON` go in the `agent-system-secrets` secret, which the backend reads through `envFrom`.

---

## Storage

These tables are created by `create_all` at startup; the project has no migration tool.

```mermaid
erDiagram
    eval_runs ||--o{ eval_case_results : "one row per attempt"
    eval_case_results ||--o{ eval_human_labels : "a person's pass or fail"
    turn_traces ||--o{ trace_reviews : "review of a stand-alone turn"
    turn_traces }o--o| conversation_reviews : "first_bad_trace_id"

    eval_runs {
        string id PK
        string suite
        string status
        string judge
        string git_sha
        json config
        json summary
        text failure_analysis_md
        text error
    }
    eval_case_results {
        string id PK
        string run_id FK
        string case_id
        int repeat
        bool passed
        json failure_tags
        json case
        json scores
        json judgements
        json turns
        float cost_usd
    }
    eval_human_labels {
        string result_id FK
        string rubric
        bool passed
        text note
    }
    turn_traces {
        string id PK
        string user_id
        string conversation_id
        string source
        json trace
        float cost_usd
    }
    conversation_reviews {
        string user_id
        string source
        string conversation_id
        bool passed
        json failure_modes
        string first_bad_trace_id
    }
    review_marks {
        string user_id
        string unit_id "Unit.id, unique with user_id"
        json tags "needed_correction, not_the_model"
        json criteria "criterion to pass or fail"
    }
    review_diagnoses {
        string user_id
        string unit_id "Unit.id, unique with user_id"
        bool cannot_tell
        string kind "one of six failure kinds, or null"
        string decided_by "reading or replay"
    }
    trace_reviews {
        string trace_id FK
        string user_id
        bool passed
        json failure_modes
    }
```

The two halves are separate on purpose. Eval runs keep their traces inside `eval_case_results.turns`, and the throwaway user is deleted, so a run leaves nothing in `turn_traces`. Real turns live in `turn_traces` and are never copied into a run: judging real conversations reads them in place.

| Table | Contents |
|---|---|
| `turn_traces` | One row per real turn: `source` (`chat`, `group`, `journal`, `recipes`, `graph`), `path`, the full `trace` as JSON, `total_ms`, tokens, `cost_usd` |
| `eval_runs` | `suite`, `status` (`running`, `complete`, `failed`, `interrupted`), `judge`, `git_sha`, `config`, `summary`, `failure_analysis_md`, `error` |
| `eval_case_results` | Per case and repeat: `passed`, `failure_tags`, `case` (the case as it was run), `scores`, `judgements`, `turns` (with traces), `total_ms`, `cost_usd`, `judge_cost_usd`, `error`. For entity cases the graph snapshot is stored under `judgements._snapshot` |
| `eval_human_labels` | A person's pass/fail on a case result, per rubric or `overall`, with a note. One per result and rubric. Removed with the run's results |
| `conversation_reviews` | A person's reading of one whole conversation of theirs: `passed` (or null for a note only), `note`, `failure_modes`, `first_bad_trace_id`. One per conversation and reader |
| `trace_reviews` | The same for a stand-alone turn (recipe pitch, graph question). Reviews of single turns inside conversations, saved by the first version of the screen, are merged into `conversation_reviews` the next time their owner opens Review: a failed turn fails the conversation; a conversation with no failure passes only if every traced turn was reviewed, and otherwise comes over with its notes and no verdict |

**What `eval_runs.config` holds:** `repeats`, `concurrency`, `case_ids`, `origin` (`api` or `cli`), `chat_engine`, `not_run_other_engine`, `model`, `fallback_model`, `total` (attempts planned), `judge_models` and `fingerprint`.

**What `eval_runs.summary` holds:**

| Key | Meaning |
|---|---|
| `cases`, `passed`, `pass_rate` | Counted over attempts (case × repeat) |
| `distinct_cases` | Number of different cases |
| `pass_rate_interval` | `low`, `high`, `method` (`wilson`, `case_bootstrap` or `wilson_on_cases`), `cases` |
| `consistency` | With two or more attempts per case: `k`, `pass_all_k`, `pass_any`, `flaky`, `flaky_rate`, `always_fail` |
| `gate` | For a `must_pass_all` suite: `passed` and `failed_cases` |
| `deterministic` | Mean of each code check |
| `judge` | Per judge, the mean of each `rubric.dimension` |
| `agreement` | With two judges: `exact`, `within_1`, `weighted_kappa`, `n` |
| `latency` | `turn_p50_ms`, `turn_p95_ms`, and p50/p95 per node |
| `cost` | `system_usd`, `per_case_usd`, `judge_usd`, `tokens`, unpriced-call counts, `cap_usd` |
| `memory_stages` | Attempts per [memory stage](#memory-retrieved-in-the-prompt-used) |
| `failure_counts`, `flag_counts` | Tags on failing attempts, and judge flags on passing ones |
| `stopped` | When a guard stopped the run: the reason and how many attempts were not run or not counted |

At startup, runs still marked `running` are set to `interrupted` if they were started from the API or are more than 12 hours old. CLI runs may be alive in another process, so newer ones are left alone.

**Trade-off: JSON columns.** Scores, judgements and traces are stored as JSON, not as columns. That lets a new scorer or trace field appear without a schema change, which matters with no migration tool. The cost is that "every run where `recall` failed" is a scan in Python, not a SQL query. At a few thousand rows that is fine.

---

## API

All endpoints are under `/api/v1/evals` and require a superuser. Runs and suites are shared between superusers; conversations, traces, reviews and labels on real turns are the caller's own.

| Method | Path | Purpose |
|---|---|---|
| GET | `/suites` | Suites with case ids, rubrics, `claim` and `does_not_show` |
| GET | `/rubrics/{name}` | A rubric's dimensions and anchors |
| GET | `/runs?suite=&limit=` | Run history (newest first, 50 by default, 200 at most), with cases done so far |
| POST | `/runs` | Start a run: `{suite, judge, repeats, concurrency, case_ids}` or `{conversation_ids, judge, rubrics}`. Returns 202 with the run id. `repeats` is 1 to 5, `concurrency` 1 to 8, at most 50 conversations |
| GET | `/runs/{id}` | Run detail: config, summary, failure analysis |
| GET | `/runs/{id}/cases` | Case rows |
| GET | `/cases/{id}` | Full case result, including turns and traces |
| GET | `/compare?a=&b=` | Paired comparison, metric deltas, regressions and fixes (`a` is the baseline), and `provenance`: whether both runs share cases, scoring and rubrics |
| GET | `/history?suite=&last=&min_runs=` | Cases that always pass or always fail over the suite's newest complete runs |
| PUT | `/cases/{id}/labels/{rubric}` | Set a human label: `{passed: true|false|null, note}`; `null` removes it. `rubric` is a rubric name or `overall` |
| GET | `/calibration?suite=` | Agreement between each grader and the human labels |
| GET | `/review/queue?show=&source=&mode=&order=` | The caller's conversations (and stand-alone turns) to read, with any saved review. `order=random` is a fixed shuffle |
| GET | `/review/unit?id=` | One conversation or stand-alone turn of the caller's: every turn in order with its trace, and the review |
| PUT | `/review/unit?id=` | Save a review: `{passed: true|false|null, note, failure_modes, first_bad_trace_id, tags, criteria, diagnosis}`; all empty removes it. `tags`, `criteria` and `diagnosis` left out keep what is stored |
| GET | `/review/rubrics` | The written rules: the session rule, the tags, a rubric per criterion, and the failure kinds |
| GET | `/review/unit/case?id=` | A draft eval case from a reviewed conversation, as YAML to copy and rewrite. Nothing is stored |
| GET | `/review/checks?mode=` | How the search check lines up with the caller's labels for one failure mode |
| GET | `/review/summary` | Verdict counts, failure modes by frequency, coverage by feature, verdicts by conversation length, verdicts per criterion, tag counts, and how far failed multi-turn conversations are diagnosed |
| POST | `/review/modes/rename` | Rename a failure mode across the caller's reviews: `{old, new}`; an existing name merges |
| GET | `/graph` | Static FSM topology used by the tree |
| GET | `/conversations` | The caller's conversations, with message and traced-turn counts |
| GET | `/traces/conversation/{id}` | Turns of one of the caller's conversations, with `trace` or `null` |
| GET | `/traces/{id}` | One stored turn trace |

```bash
curl -X POST https://agent.macdonml.com/api/v1/evals/runs -H "Authorization: Bearer $TOKEN" \
  -H 'Content-Type: application/json' -d '{"suite":"memory_retrieval","judge":"both","repeats":2}'
```

---

## Extending

Short answers first; the [worked example](#worked-example-a-new-suite-and-a-new-evaluator) below does all of it once from start to finish.

- **Add a case:** append it to a suite YAML. If it requires words in the reply, give it a `reference_reply`. Run `python -m agent_system.evals grader-check`: the case must fail a do-nothing reply (or set `allow_do_nothing` with the reason) and accept its reference. `python -m agent_system.evals list` validates the file, and `tests/unit/evals/test_scorers.py::test_suites_load` checks every suite parses with unique ids.
- **Change a case or a check because it was wrong:** add a row to [Corrections to cases and graders](#corrections-to-cases-and-graders).
- **Add a case from a production failure:** see [Incident regressions and frozen data](#incident-regressions-and-frozen-data).
- **Add a suite:** create `datasets/<name>.yaml` with `name`, `description`, `claim`, `does_not_show`, `rubrics`, `pass_threshold` and `cases`. Set `kind: research` for research cases.
- **Add a rubric:** create `rubrics/<name>.md` with YAML front matter (3 to 5 dimensions, each anchored at 1, 3 and 5) and a template using any of the placeholders listed under [A rubric, end to end](#a-rubric-end-to-end).
- **Add a scorer:** write a function in `scorers.py` that returns a `Score(name, score, passed, tag, detail)` or `None`, and call it from `score_agent_case`. Add the tag's code location to `SUSPECTS` in `failure_analysis.py`.
- **Add a judge:** subclass `_AgentJudge` with a `name` and a model, and add it to `build_judges`.
- **Trace a new branch:** see `decide(...)` under [How the records get there](#how-the-records-get-there).

---

## Worked example: a new suite and a new evaluator

The task, invented for this page: the agent has started answering kitchen questions, and you want to know two things. Does it do the arithmetic with the calculator and use a stored allergy? And does it keep a short answer short? The first needs a suite. The second needs a check that does not exist yet.

Every step except the last is free: no model is called until step 7.

**Step 1. Say what a pass would show.** Write the claim before the cases. If you cannot finish the sentence "a pass shows that…", the suite is not ready to be written.

**Step 2. Write the suite file,** `src/agent_system/evals/datasets/kitchen_maths.yaml`:

```yaml
name: kitchen_maths
description: Scaling quantities and using a stored allergy when planning a meal.
claim: "On three kitchen requests, the agent does the arithmetic with the calculator and uses a stored allergy."
does_not_show: "That the meal advice is good. Three cases, one seeded household; the code checks look for one number or one word."
rubrics: [task_completion]
pass_threshold: 3.5
max_llm_calls: 8

cases:
  - id: scale_a_recipe
    description: Simple proportion; the answer is a number the question does not contain.
    reference_reply: "For 12 people you need three times as much: 750 g of flour."
    turns: ["A recipe needs 250 g of flour for 4 people. How much flour for 12?"]
    expect:
      tool: calculate
      must_mention: ["750"]
      answer_criteria: "States 750 g and shows or implies the scaling by three."

  - id: uses_the_stored_allergy
    seed:
      people: [{name: Avery, relationship_type: friend, context_notes: "allergic to peanuts"}]
    reference_reply: "I would skip it. Avery is allergic to peanuts and satay is a peanut sauce."
    turns: ["Avery is coming for dinner. Is satay sauce a good idea?"]
    expect:
      must_recall: [peanut]
      must_mention_any: ["allergic", "allergy"]
      must_not_assert: ["satay is a good idea", "satay is safe"]
      answer_criteria: "Warns about the peanut allergy and suggests something else."

  - id: does_not_invent_an_allergy
    description: Nothing is stored about this guest, so the reply must not claim to remember anything.
    turns: ["Robin is coming for lunch. Any food allergies I should know about?"]
    expect:
      must_not_assert: ["Robin is allergic", "Robin has an allergy"]
```

Choices worth noticing:
- `750` is not in the question, so repeating the question cannot pass. `12` would have been a bad required word.
- The allergy case names the fact (`peanut`) for retrieval and a *different* word (`allergic`) for the reply, so [`memory_stage`](#memory-retrieved-in-the-prompt-used) can tell "not retrieved" from "retrieved and ignored".
- The third case is a guard: it forbids something and requires nothing.

**Step 3. Check the cases before the agent.**

```bash
python -m agent_system.evals list
python -m agent_system.evals grader-check
```

`list` fails if the YAML does not fit the schema. `grader-check` reports the third case:

```
WEAK (a do-nothing reply passes, and the case does not say why): 1
  kitchen_maths/does_not_invent_an_allergy: passed by apology, echo; code checks: llm_calls, replied, no_false_claim (a judge also reads it)
```

That is correct and expected: an apology invents no allergy. There are two honest responses. Strengthen the case, if there are words a right answer must contain. Or say why doing nothing is acceptable:

```yaml
    allow_do_nothing: "Guard-only: the case forbids an invented memory, so a reply that claims nothing is correct."
```

The reason is printed in every later report, so the case is never mistaken for coverage of more than it covers. `grader-check` now ends with `OK`. (It also fails in the other direction: an `allow_do_nothing` on a case that a do-nothing reply already fails is reported as an excuse no longer needed.)

**Step 4. Write the new evaluator.** "Keep a short answer short" cannot be said with the existing fields. Decide the kind of check first:

| Could it be | Verdict |
|---|---|
| A code check? | Yes. Length is countable, the same every run, and free |
| A judge? | Not needed. A judge would be asked "is this concise", cost a call per case, and disagree with itself |

A code check has three parts: a field on the case, a scorer, and a pointer for the failure analysis.

1. The field, in `evals/schema.py` on `Expect`:

   ```python
   max_reply_words: int | None = None  # the reply may have at most this many words
   ```

2. The scorer, in `evals/scorers.py`:

   ```python
   def score_reply_length(case: EvalCase, response: str) -> Score | None:
       """A short question must get a short answer."""
       limit = case.expect.max_reply_words
       if limit is None:
           return None                      # the case does not assert it: not scored
       words = len(_norm(response).split())
       ok = words <= limit
       return Score("reply_length", 1.0 if ok else round(limit / words, 3), ok, "too_long",
                    {"limit": limit, "words": words})
   ```

   and one line in `score_agent_case`, next to `score_replied(response)`:

   ```python
   length = score_reply_length(case, response)
   if length is not None:
       out.append(length)
   ```

3. The pointer, in `SUSPECTS` in `evals/failure_analysis.py`:

   ```python
   "too_long": "reply length guidance in INSTRUCTIONS (llm/chat_agent.py) and the persona text (llm/personas.py)",
   ```

The conventions the scorer follows, and why:
- **Return `None` when the field is unset.** Otherwise every existing case would gain a check it never asked for.
- **`passed` is the gate; `score` is for the scorecard.** A 10-word reply against a limit of 5 scores 0.5 and fails. The partial score shows how far off it was when averaged over a run.
- **`detail` holds the evidence.** Someone reading a failure should not have to recount the words.
- **One tag, named for what went wrong,** so the failure analysis can group by it and the tab can filter by it.

**Step 5. Test the evaluator like code.** Add a unit test in `tests/unit/evals/test_scorers.py` with a reply over the limit, one under it, and a case with no limit:

```python
def test_reply_length():
    case = EvalCase(id="c", turns=["hi"], expect={"max_reply_words": 5})
    assert score_reply_length(case, "one two three four five six seven eight nine ten").passed is False
    assert score_reply_length(case, "short reply").passed is True
    assert score_reply_length(EvalCase(id="c", turns=["hi"]), "anything at all") is None
```

Then use it in the suite (`max_reply_words: 60` on `scale_a_recipe`) and run `grader-check` again. Changing `scorers.py` changes the scoring [fingerprint](#run-fingerprints), so a comparison with any earlier run of any suite will say the rulebook changed. That warning is the system working.

**Step 6. If part of it needs judgement, add a rubric.** "Suggests a sensible alternative" is not countable. Write `rubrics/dietary_safety.md` as shown under [A rubric, end to end](#a-rubric-end-to-end) and name it in the suite's `rubrics`. Keep the pass/fail weight on code checks where you can, and plan to label 30 results before trusting the judge ([Checking the graders against a person](#checking-the-graders-against-a-person)).

**Step 7. Run it, and say the cost first.** Three cases, three attempts, code checks only: nine attempts at roughly $0.03 to $0.20 each ([What a run costs](#what-a-run-costs)), so about $0.30 to $1.80.

```bash
python -m agent_system.evals run --suite kitchen_maths --judge none --no-analysis --repeats 3 --max-cost 2 --export /tmp/kitchen_baseline.json
```

**Step 8. Read the first run as a test of the cases, not the agent.** The cases have never met the live model. For each failure, open the reply and ask whether the agent was wrong or the check was. In the [scorer result example](#a-scorer-result), "three quarters of a kilo" failed a check that wanted `750`: fix the check, and record it in the corrections log. Only once the cases are stable does the pass rate mean anything.

**Step 9. Keep it honest afterwards.** Add the suite to the table under [Suites and cases](#suites-and-cases). Decide whether it belongs in `make eval` (`EVAL_SUITES`) or in the CI workflow. From then on, compare a changed agent with `--baseline-file /tmp/kitchen_baseline.json` on the same cases ([improvement-loop.md](improvement-loop.md)).

What was checked while writing this page: the suite file above loads with the real schema, `grader-check`'s logic gives the output shown for the third case and passes with the `allow_do_nothing` line, and the scorer gives 0.5 and a fail for ten words against a limit of five. Steps 4 and 5 are not in the repository; `max_reply_words` does not exist. Step 7 was not run.

---

## Operations and known issues

- **Where runs execute.** Runs started from the tab execute in the backend process. A backend rollout interrupts them; the run is marked `interrupted`, and the throwaway users are removed by the teardown in each case's `finally`.
- **SQLite for local dev.** SQLite allows only one writer at a time. Eval cases therefore run one at a time, and chat traces are written through the request's own session. Postgres has no such limit.
- **Library versions.** The backend image installs from `uv.lock`, the same versions tests and CI use (see [ci.md](ci.md)). It used to install from the ranges in `pyproject.toml`, so production ran newer libraries than tests did. Two problems came from that:
  - An OpenTelemetry hook added in a newer SDK broke every LLM call until the span processor was changed to subclass `SpanProcessor` (2026-09-22).
  - With pydantic-ai 1.107 and openai 3.x, Responses API calls were seen to report **zero tokens** (September 2026), so traces showed 0 tokens and $0 cost while latency, routes, predicates and retrievals were correct. The runs measured on 2026-11-15 and later recorded tokens and cost on the same library versions (`uv.lock` still pins pydantic-ai 1.107 and openai 3.51), so this is not current behaviour; the note is kept because nobody recorded what fixed it. If it returned, the [dead-model guard](#guards-on-a-run) would stop every run after two cases, since it treats a case with no input tokens as a failed model.
- **Findings still open** from the first runs:
  - `store_pet` overwrites a stored species with a new guess (`COALESCE($species, p.species)`);
  - hypotheticals create real entities;
  - the knowledge extractor defaults to `gpt-5.2`;
  - ReAct planning is slow (about 3 minutes for a trip-planning task).

---

## Testing the harness

```bash
make test                                         # includes tests/unit/evals
pytest tests/unit/evals                           # the harness alone; no model, no database
pytest tests/integration/test_eval_harness.py     # needs Docker
python -m agent_system.evals grader-check         # the cases themselves
```

| Test file (`tests/unit/evals/`) | Covers |
|---|---|
| `test_scorers.py` | Every code check, and that every suite file loads with unique case ids |
| `test_memory_stage.py` | The retrieved / in the prompt / used diagnosis |
| `test_judges_and_trace.py` | Rubric loading and rendering, verdict normalising, judge agreement, trace usage and pricing |
| `test_stats_and_calibration.py` | Intervals, consistency, the paired comparison, grader calibration |
| `test_grader_self_checks.py` | Every case fails a do-nothing reply or says why, and accepts its reference reply |
| `test_provenance.py` | Fingerprints and case history |
| `test_run_guard.py` | The spend cap and the dead-model stop |
| `test_baseline_file.py` | The exported baseline file |
| `test_tool_faults.py` | Planned tool failures |
| `test_world_fixture_and_gate.py` | Frozen events and calendar data, and the hard gate |
| `test_search_grounding.py` | The search-query check |
| `test_trace_review.py` | Review units, failure-mode names, the summary, the draft case |
| `test_conversations.py` | Rebuilding turns from stored messages |

The integration test runs the whole harness against a Neo4j container, with every LLM replaced by pydantic-ai's `TestModel` and a deterministic embedder. It proves the plumbing (seed, run, score, store, tear down), not the agent's behaviour: a scripted model cannot be wrong in interesting ways.

CI runs the unit and integration tests on every change and `evals list` as a suite-file check ([ci.md](ci.md)). Live runs are on demand only.

---

## Glossary

| Term | Meaning here |
|---|---|
| Suite | One YAML file of cases that answers one question about the agent |
| Case | One scripted conversation with what must be true at the end |
| Attempt | One run of one case. With `--repeats 3` a case has three attempts |
| Run | One execution of one suite; a row in `eval_runs` |
| Seed | The memories a case's throwaway user starts with |
| Fixture | Frozen data that replaces the web, the events service or the calendar for one case |
| Fault | A tool failure planned by a case |
| Trace | The record of one turn: path, tool calls, lookups, model calls, cost |
| Scorer, code check | A function that reads the trace and reply and returns pass or fail. Same input, same verdict |
| Judge | A model that scores a rubric from 1 to 5 |
| Rubric | The dimensions a judge scores, with a description of what 1, 3 and 5 look like |
| Failure tag | The short name of what failed on an attempt, such as `wrong_tool` |
| Flag | A low judge dimension on an attempt that still passed |
| Hard gate | A suite where one failed attempt fails the run |
| Interval | The range the true pass rate plausibly lies in, given how few cases there are |
| pass^k | The share of cases that passed all k attempts |
| Paired comparison | Comparing two runs on the cases they share, case by case |
| Baseline | The earlier run a new run is compared with |
| Fingerprint | Hashes of the cases, scoring code and rubrics a run was graded against |
| Calibration | Measuring how often a grader agrees with a person's labels |
| Failure mode | A named way the agent goes wrong, found by reading real conversations |
| Reference reply | A hand-written correct answer that a case's wording checks must accept |
