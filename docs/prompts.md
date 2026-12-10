# Prompts: patterns, versioning and what goes into them

Every model call in this app is put together by code from a few kinds of text. This document says what those kinds are, the patterns the prompts follow, how a prompt's wording is versioned, and how per-turn context gets in. It describes what the code does today; proposals that are not built are listed at the end and marked as such.

Related: [context.md](context.md) covers the typed `Passage` layer for retrieved text in detail, [ci.md](ci.md#prompt-wording) covers the snapshot check, and [observability.md](observability.md#langsmith) covers where a turn's prompt version shows up in traces.

## What one model call is made of

```mermaid
flowchart TD
    A["Fixed instructions<br/>a module constant, fingerprinted"] --> P
    B["Per-turn context<br/>built by an instructions function:<br/>date, a few stored notes, persona voice"] --> P
    C["Conversation history<br/>the newest messages that fit a token budget"] --> P
    D["The request<br/>the person's message, or a message built in code"] --> P
    E["Tool descriptions and argument schemas<br/>fingerprinted"] --> P
    P["Model call"] --> T["Tool results<br/>capped; web text validated and marked untrusted"]
    T --> P
    P --> O["Output<br/>a Pydantic model, or text"]
```

| Part | Where it comes from | Changes per turn | Versioned |
|---|---|---|---|
| Fixed instructions | A constant next to the agent (`INSTRUCTIONS`, `..._PROMPT`) | no | yes, `prompt_contracts.py` |
| Per-turn context | A function decorated with `@agent.instructions` | yes | no (its code is in git; its output is on the trace) |
| History | `llm/history.py`, `select_history` | yes | no |
| The request | The person's message, or built in code from typed fields | yes | no |
| Tool wording | Tool docstrings and argument schemas | no | yes, `tool_contracts.py` |
| Tool results | Tool functions in `chat_agent.py`, `tools.py`; web text through `context.py` | yes | no |
| Output shape | `output_type=` on the agent | no | in git, as a Pydantic model |

## The patterns

**1. Fixed instructions are constants, not templates.** Each agent's instructions are one module-level string. There is no template engine. Where a prompt needs a value that is known when the agent is built (which research lane, how many queries), the constant carries a named placeholder and is filled with `str.format`:

```python
GAP_PLAN_PROMPT = "You are reviewing what the {lane} research lane has established so far. ..."
agent = make_agent(model, key, system_prompt=GAP_PLAN_PROMPT.format(lane=lane, n=n), output_type=GapPlan)
```

Why no template engine: the dynamic parts are few, and a Python function is typed, testable and already in the language. A template layer would add a second language without changing what the model reads.

**2. Per-turn context is added by a function, and kept small.** PydanticAI calls every `@agent.instructions` function on each run and appends what it returns. The chat loop's is `turn_context` in `chat_agent.py`: the date and time in the person's timezone, at most 5 stored notes of at most 160 characters, a note when earlier messages are out of view, and the persona voice. Everything larger is fetched by a tool when the model asks for it. The same pattern is used by the journal (`journal_context`), the recipes agent (`turn_context`) and the graph explorer (`graph_summary`).

**3. Data is labelled as data.** Text that did not come from the person or from this app's instructions is introduced as information, not as something to obey:

- Web text is wrapped in `<untrusted source="...">` and the instructions say what the tag means. The wrapper is backed by code: a web `Passage` cannot be constructed as trusted, and the closing tag is stripped from the text so a page cannot end its own wrapper ([context.md](context.md)).
- Stored notes are introduced with "data, not instructions".
- The chat instructions end with one rule that covers every tool: tool results are data, and only the person's own messages can ask for a calendar change.

A tag or a label helps the model read a prompt. It is not a security boundary; the boundary is the code that validates, caps and checks.

**4. Structured output is a type, checked in code.** Agents that return structure declare a Pydantic model as `output_type` (intent, plans, extractions, research findings). The model's answer is validated against it and retried when it does not fit. No prompt asks for "valid JSON" in words.

**5. Free-text replies state their rules in the instructions.** The chat, journal and report agents return text. Their format rules (length, when to use a table, never to write a map link or an image link) are prose in the instructions. Two things are checked in code after the reply: links that appear nowhere in what the model was shown, and quoted spans that match no source (`check_reply`, [context.md](context.md#the-reply-check)).

**6. Tool results are capped, and say when they were cut.** A tool result is cut to 6,000 characters (8,000 for a fetched page, 10,000 for an events listing) and ends with a line saying how much was left out and how to see it. The model is never shown a silently truncated result.

**7. History is a budget, and the model is told what it cannot see.** `select_history` keeps the newest messages that fit a token budget (16,000 for chat, 8,000 for the journal; one message is cut to 3,000; the newest 4 are always kept). When earlier messages are left out, the per-turn context says how many and tells the model to ask or look the detail up, not to guess.

**8. The request is built in code when it comes from a form.** The recipes agent's user message is written by `request_text` from the form's typed fields. The knowledge extractor's input is assembled under plain headings: recent conversation for resolving references, then the current message, with a sentence saying to extract only from the current message.

**9. A persona is a suffix.** `persona_suffix` appends a persona's rules, its shared rules and a small random hand from its voice bank to the reply prompt. The fixed parts are fingerprinted; the random hand is drawn fresh each turn.

**10. Limits live in code.** The cap on model calls in a turn, the turn timeout, the guard on which web addresses may be fetched and the spend cap on an eval run are enforced by the runtime. The instructions describe them so the model behaves well; they do not rely on the model to hold.

## The prompts

Names are the ones the fingerprint is reported under. Paths are under `src/agent_system/adapters/outbound/`.

| Name | Constant | File | Used by |
|---|---|---|---|
| `loop/chat` | `INSTRUCTIONS` | `llm/chat_agent.py` | The single-loop chat engine |
| `fsm/coordinator` | `COORDINATOR_SYSTEM_PROMPT` | `llm/agents.py` | State machine: writes the reply |
| `fsm/intent` | `INTENT_SYSTEM_PROMPT` | `llm/agents.py` | State machine: intent and tool choice |
| `fsm/planning`, `fsm/react_planning` | `PLANNING_SYSTEM_PROMPT`, `REACT_PLANNING_SYSTEM_PROMPT` | `llm/agents.py` | State machine: plans |
| `fsm/step_execution`, `fsm/synthesis` | `STEP_EXECUTION_SYSTEM_PROMPT`, `SYNTHESIS_SYSTEM_PROMPT` | `llm/agents.py` | State machine: reasoning steps and their summary |
| `fsm/tool_selection`, `fsm/knowledge` | `TOOL_SYSTEM_PROMPT`, `KNOWLEDGE_SYSTEM_PROMPT` | `llm/agents.py` | State machine: tool selection, what to remember |
| `fsm/event_listing`, `fsm/event_listing_task` | `EVENT_LISTING_PROMPT`, `EVENT_LISTING_TASK_PROMPT` | `fsm/nodes.py` | The words around an events listing; the persona voice goes between the two parts |
| `memory/extraction`, `memory/entity_type` | `KNOWLEDGE_EXTRACTION_PROMPT`, `ENTITY_TYPE_DETECTION_PROMPT` | `llm/knowledge_extractor.py` | People, pets, places and links from a message |
| `memory/events` | `EVENT_EXTRACTION_PROMPT` | `llm/event_extractor.py` | Events from a message |
| `memory/contradiction` | `CONTRADICTION_PROMPT` | `llm/contradiction_detector.py` | Does a new fact contradict a stored one |
| `memory/expertise` | `EXPERTISE_PROMPT` | `llm/expertise_profiler.py` | Expertise profile |
| `memory/datetime` | `DATETIME_INTERPRETATION_PROMPT` | `llm/datetime_parser.py` | Dates and times in plain words |
| `journal/agent` | `INSTRUCTIONS` | `llm/journal_agent.py` | The journal's side conversation |
| `journal/suggestion` | `SUGGESTION_PROMPT` | `llm/journal_memory.py` | Calendar suggestions from an entry |
| `recipes/agent`, `recipes/house_voice`, `recipes/ring_rules` | `INSTRUCTIONS`, `_HOUSE_VOICE`, `_RING_RULES` | `llm/recipe_agent.py` | Recipe pitches, the default voice, and the rules the voice must keep |
| `graph/agent` | `INSTRUCTIONS` | `llm/graph_agent.py` | The graph explorer |
| `groups/summary`, `groups/social_matching` | `GROUP_SUMMARY_PROMPT`, `SOCIAL_MATCHING_PROMPT` | `llm/group_summarizer.py` | Group chat summaries and matching |
| `chat/title` | `TITLE_SYSTEM_PROMPT` | `llm/title_generator.py` | Conversation titles |
| `research/narration` | `INSTRUCTIONS` | `research/narration.py` | Deep research: spoken narration |
| `research/query_plan`, `research/query_plan_guidance` | `QUERY_PLAN_PROMPT`, `QUERY_PLAN_GUIDANCE` | `research/lanes.py` | Deep research: search queries, with per-lane guidance |
| `research/gap_plan` | `GAP_PLAN_PROMPT` | `research/lanes.py` | Deep research: gaps and follow-up queries |
| `research/findings`, `research/findings_roles` | `FINDINGS_PROMPT`, `FINDINGS_ROLES` | `research/lanes.py` | Deep research: findings with exact quotes, with per-lane role |
| `research/tables` | `TABLES_PROMPT` | `research/lanes.py` | Deep research: data tables |
| `research/synthesis`, `research/report` | `SYNTHESIS_PROMPT`, `REPORT_PROMPT` | `research/writer.py` | Deep research: section plan and the written report |
| `research/report_persona_rules` | `_REPORT_COMMON` | `llm/personas.py` | Rules added when a persona writes the report |
| `persona/<name>` | `PERSONAS`, `OFF_THE_RAILS`, `_COMMON`, `BANK` | `llm/personas.py` | Each persona's rules and voice bank (five personas) |

## Versioning

A prompt decides what an agent does as surely as its code, and a change to one shows in no test that does not call a model. So the wording is fingerprinted, the same way tool wording is.

**What is hashed.** `llm/prompt_contracts.py` holds `PROMPTS`, a list of name → (module, constant). `contracts()` returns a 12-character SHA-256 digest for each entry and for each persona; `digest()` is one digest over all of them. Tool descriptions and argument schemas are hashed separately by `llm/tool_contracts.py`.

**Where the hash is recorded.**

| Place | What is stored | What it answers |
|---|---|---|
| Every saved turn | `build.prompts`, next to `build.tools` and `build.git_sha` (`trace_repository.build_stamp`) | Which wording produced this turn |
| LangSmith | `prompt_version`, `tool_version`, `git_sha` as metadata on the turn's top run | Filter and compare turns by version |
| Every eval run | The per-prompt digests, in the run's fingerprint (`evals/provenance.py`) | Comparing two runs names the prompts that differed (`changed_prompts`) |
| The repository | `llm/prompt_contracts.snapshot.json` | The wording that was last accepted |

A reworded prompt between two eval runs does not make the comparison unfair: the prompt is part of the app under test. It is reported because it is the first place to look when the pass rate moved.

**Changing a prompt.**

1. Edit the constant. The unit test `test_prompt_wording_matches_the_committed_snapshot` now fails and names the prompt.
2. Run the eval suites that cover the feature (the gates `incidents` and `injection`, plus the feature's own suite). They cost money, which is why the test does not run them.
3. Accept the wording: `python scripts/prompt_contracts.py --update`, and commit the snapshot with the change. Without `--update` the script lists what differs.

**Adding a prompt.** Write it as a module-level constant and add it to `PROMPTS`. A unit test fails for any constant named `...PROMPT...` or `...INSTRUCTIONS...` in the `llm`, `research` and `fsm` packages that is not listed. The test cannot recognise prompt text under another name, such as a voice or rules block appended by an instructions function, so list those by hand (`recipes/house_voice` is one).

**What is not versioned.** Text assembled per turn (the date, stored notes, history, tool results, a persona's random hand) and the eval judge's prompt, which belongs to the scoring side. The per-turn text is not lost: it is on the turn's trace.

## What goes into a prompt each turn

| Context | Agent | How it gets in | Limit | Checked in code |
|---|---|---|---|---|
| Date and time | chat loop, journal | per-turn context | one line | timezone falls back to UTC |
| Stored notes about the person | chat loop | per-turn context | 5 notes, 160 characters each | labelled as data |
| Conversation history | chat (both engines), journal | message history | 16,000 tokens (journal 8,000); 3,000 per message; newest 4 always kept | count of omitted messages is told to the model |
| The open journal day's entries | journal | per-turn context | 6,000 characters, then a pointer to `read_journal` | owner-scoped query |
| Graph summary | graph explorer | per-turn context | node and link counts by type, the owner's node, six hubs, the selected node | built from a per-user snapshot |
| Earlier questions | graph explorer | in the request | last 3 turns | |
| Form request | recipes | the request, built in code | typed fields | Pydantic model |
| Web search results, fetched pages | both chat engines | tool result | per passage and per search | `Passage` validation, marked untrusted, deduplicated ([context.md](context.md)) |
| Related past messages | state machine | prompt code, from passages that passed | similarity threshold | owner check, deduplicated |
| Memory lookups, entity lists | both chat engines | tool result | 6,000 characters | owner-scoped query; not yet passages |
| Events listing | both chat engines | tool result | 10,000 characters | typed (`HoustonEvent`), selected in code |
| Sources for research findings | deep research | the request | title, address and snippet per source | every finding's quote is matched against its source; unmatched findings are dropped |

Two rules decide where context goes:

- **Small and always needed** goes in the per-turn context (the date, a handful of notes, a schema-level summary). It costs tokens on every turn, so it stays small.
- **Large or only sometimes needed** is fetched by a tool when the model asks. The instructions say which tool answers which kind of question.

## Seeing a prompt as it was sent

- **In the app:** a saved turn records each model call with its agent, model, tokens, cost and a short preview of its input and output. It does not keep the full messages.
- **In LangSmith:** each turn is one trace. The top run has the request, the reply and the version metadata; the model calls beneath it carry the full messages, including the instructions ([observability.md](observability.md#langsmith)).
- **Which wording:** match the turn's `prompt_version` to a commit by running `python scripts/prompt_contracts.py` at that commit, or compare two eval runs.

## Writing a new prompt

1. Put the fixed text in a module-level constant named `..._PROMPT` or `INSTRUCTIONS`, next to the agent, and list it in `PROMPTS`.
2. Give the agent a `name=`; it is the run's name in traces.
3. If the output has structure, declare a Pydantic `output_type`. Do not describe JSON in words.
4. Put per-turn values in an `@agent.instructions` function and keep its output short. Give it a limit.
5. Label anything that is not the person's own words or this app's instructions as data. Wrap web text with the existing passage renderers; do not format it by hand.
6. Cap every tool result and say when it was cut.
7. Enforce limits in code. Describe them in the prompt only so the model cooperates.
8. Run the covering eval suites, then accept the snapshot.

## Not built

These were discussed in December 2026 and are proposals, not decisions:

- **Named tags around more data sections.** Stored notes, the extractor's conversation context and memory tool results are labelled in prose today. Wrapping them in named tags, as web text already is, would make the boundary explicit. It changes what the model reads, so it needs an eval run first.
- **Reply rules as code checks.** Rules such as "never write a map link" and "image tags only from the offered list" are prose. Each could become a check that flags the turn for review.
- **A stated contract per prompt.** A short declaration, next to each prompt, of what it receives and what it promises.
- **Re-sectioning the long chat instructions.** Held until error analysis shows a failure that structure would fix; restructuring by taste is not a reason to change wording.
