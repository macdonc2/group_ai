# Agent System

A production-ready agentic AI platform built with **Hexagonal Architecture**, featuring multi-agent reasoning, real-time collaboration, and knowledge graph integration.

## Overview

Agent System is an intelligent conversational platform that combines:
- **Multi-Agent Architecture**: Specialized AI agents for intent analysis, planning, and response generation
- **Real-Time Collaboration**: Group chat with WebSocket support and AI assistance
- **Knowledge Management**: Neo4j-backed knowledge graph for context and memory
- **Journal**: Private dated entries on a calendar, feeding the same memory, with their own tool-using agent
- **Recipes**: Search your own cookbooks, have dishes pitched for what is in the kitchen, keep a list, switch units and scale by exact arithmetic, with dish and ingredient pictures and a wrestling look ([docs/recipes.md](docs/recipes.md))
- **News**: Science, technology, AI, good, funny and Houston news from a fixed list of feeds, without duplicates, politics or rage bait, to browse by topic, save and hide ([docs/news.md](docs/news.md))
- **Evals and the improvement loop**: Read real conversations, name what went wrong, turn each failure into a check, fix one thing and measure it ([docs/improvement-loop.md](docs/improvement-loop.md); reference in [docs/evals.md](docs/evals.md); what we learned, with code and costs, in [docs/evals-field-notes.md](docs/evals-field-notes.md))
- **Modern Frontend**: React TypeScript UI with dark mode and real-time updates

## Architecture

The system follows **Hexagonal Architecture** (Ports & Adapters) for clean separation of concerns:

![System Architecture](docs/images/architecture-diagram.png)

### Project Structure

```
src/agent_system/
├── domain/                    # Core business logic (framework-free)
│   ├── entities/              # User, Conversation, Plan, Group, KnowledgeNode
│   ├── value_objects/         # Identifiers, Messages, Plans, Knowledge
│   ├── ports/                 # Repository, LLM, KnowledgeGraph interfaces
│   ├── services/              # Domain services
│   └── events/                # Domain events
├── application/               # Use cases and orchestration
│   ├── services/              # Application services (incl. graph_explorer: in-memory graph snapshot)
│   └── dtos/                  # Data transfer objects
├── adapters/
│   ├── inbound/api/           # FastAPI REST + WebSocket endpoints
│   └── outbound/
│       ├── persistence/       # SQLAlchemy repositories
│       ├── llm/               # PydanticAI agents + tools (FSM agents, chat loop engine, graph explorer, journal agent and memory)
│       ├── graph/             # Neo4j knowledge graph adapter
│       ├── embedding/         # OpenAI embeddings adapter
│       ├── telemetry/         # Per-turn traces: spans, predicates, retrievals, LLM usage/cost
│       └── fsm/               # pydantic-graph workflow engine; also picks the engine per turn
├── evals/                     # Eval harness: datasets, seeding, scorers, rubric judges, CLI
└── composition_root/          # Dependency injection, config

frontend/
├── src/
│   ├── components/            # React components
│   │   ├── auth/              # Login, registration
│   │   ├── chat/              # Chat interface
│   │   ├── groups/            # Group collaboration
│   │   ├── journal/           # Journal tab: month calendar, day entries, side conversation
│   │   ├── news/              # News tab: stories by day, topics, saved list, source status
│   │   ├── recipes/           # Recipes tab: find, pitch, saved list, recipe sheet with unit switching
│   │   ├── knowledge/         # Knowledge graph explorer: canvas, filters, node panel, ask panel
│   │   ├── evals/             # Evals tab: runs, scorecards, predicate-tree viewer
│   │   ├── settings/          # User settings, API keys
│   │   └── trace/             # FSM workflow trace
│   ├── stores/                # Zustand state management
│   ├── hooks/                 # Custom React hooks
│   └── lib/                   # API client, utilities
```

## Features

### AI Agent System

The platform uses specialized agents powered by **PydanticAI** with structured outputs:

![AI Agent Pipeline](docs/images/agent-pipeline.png)

| Agent | Purpose |
|-------|---------|
| **Intent Agent** | Analyzes user intent, extracts entities, determines tool requirements |
| **ReAct Planning Agent** | Creates reasoning-step plans for complex tasks with visible thought process |
| **Step Execution Agent** | Executes individual reasoning steps with Thought → Action → Observation pattern |
| **Synthesis Agent** | Weaves step results into comprehensive, natural responses |
| **Coordinator Agent** | Generates comprehensive responses using context and tool results |
| **Knowledge Agent** | Extracts facts, topics, and user preferences for learning |

### FSM Workflow Engine

By default every conversation flows through a state machine for consistent, traceable processing. It is one of two chat engines; the other is the [single tool loop](#chat-loop-engine) below.

![FSM Workflow](docs/images/fsm-workflow.png)

**Key States:**
- **ReceiveInput** → Captures user message
- **AnalyzeIntent** → Extracts intent, entities, and tool needs
- **UpdateKnowledge** → Records interaction in knowledge graph
- **CheckPlan** → Routes to planning, tool execution, or response (enables ReAct mode for tasks)
- **CreatePlan** → Creates reasoning steps (uses ReAct Planning Agent when `requires_planning` is set or the intent is a task)
- **ExecutePlan** → Iterates through steps with visible reasoning trace (ReAct mode)
- **SelectTool / ExecuteTool** → Tool invocation and result capture
- **GenerateResponse** → Final response synthesis (uses Synthesis Agent in ReAct mode)
- **FinalizeKnowledge** → Stores embeddings and suggestions

### ReAct Reasoning Mode

For complex questions and tasks, the system uses **ReAct (Reasoning + Acting)** — a step-by-step reasoning approach that shows its thinking process:

![ReAct Workflow](docs/images/react-workflow.png)

**How It Works:**

**What triggers it:** `AnalyzeIntent` sets `requires_planning` for open-ended how-to,
troubleshooting, design, and decision-making questions — anything whose answer has several
phases that build on each other. `CheckPlan` then enters ReAct mode (task intents do too, unless the chosen tool is the whole task, such as reading a page the user gave).
Simple lookups, clarifications, and chit-chat skip it, and so does anything a tool can answer:
reasoning mode bypasses the tool `AnalyzeIntent` picked, so the two are mutually exclusive.
Run `uv run scripts/test_planning_trigger.py` to check the trigger after changing the prompt.

When you ask a question that qualifies (e.g., "How do I make sourdough starter?"), the system:

1. **Creates a Reasoning Plan** (3-6 steps)
   - Breaks down the question into logical reasoning phases
   - Each step is a distinct aspect of the problem to explore

2. **Executes Each Step with Visible Reasoning**
   - **Thought**: What the agent is considering for this step
   - **Action**: `think` (use knowledge), `search` (needs tool), or `recall` (from context)
   - **Observation**: The conclusion or insight from executing the step

3. **Synthesizes into Final Response**
   - The Synthesis Agent weaves all step insights into a comprehensive, natural response
   - Key insights are extracted and follow-up suggestions generated

**Example ReAct Trace:**

```
Question: "How do I make a sourdough starter?"

Step 1/5: Understand the fundamentals of sourdough fermentation
  Thought: Sourdough relies on wild yeast and lactobacillus bacteria...
  Action: think
  Observation: Sourdough starter is a fermented mixture of flour and water 
               that captures wild yeast from the environment...

Step 2/5: Identify required ingredients and equipment
  Thought: The beauty of sourdough is its simplicity...
  Action: think
  Observation: You need only flour (whole wheat or rye recommended for 
               starting), filtered water, and a glass jar...

Step 3/5: Work through the day-by-day process
  Thought: The process takes about 7-14 days...
  Action: think
  Observation: Day 1: Mix 50g flour with 50g water... Day 2: Discard half...

[... continues through all steps ...]

→ Synthesized Response: [400+ word comprehensive guide]
```

**Benefits of ReAct:**
- **Transparency**: See exactly how the agent reasons through complex questions
- **Thoroughness**: Ensures all aspects of a question are considered
- **Quality**: Step-by-step reasoning produces more accurate, detailed responses
- **Debuggability**: Easy to see where reasoning might go wrong

**Event Types in Workflow Trace:**
| Event | Description |
|-------|-------------|
| `react_plan` | Shows the reasoning approach and planned steps |
| `react_step_start` | Beginning of each reasoning step |
| `react_step_complete` | Shows thought, action, and observation for a step |
| `react_synthesis_start` | Beginning of final response synthesis |
| `react_synthesis_complete` | Synthesis finished with key insights |

### Chat Loop Engine

The second chat engine is one PydanticAI agent in one tool loop (`adapters/outbound/llm/chat_agent.py`). Where the FSM decides the route in code (an intent agent picks a tool, code builds the arguments, a coordinator writes the reply), the loop gives the model the tools and lets it decide: it may call none, one or several in a turn, read the results and then answer. It replaces the FSM states from AnalyzeIntent to GenerateResponse. The post-reply step, FinalizeKnowledge, is reused unchanged, so both engines learn from a turn in the same way.

```mermaid
flowchart LR
    In["User message<br/>+ recent messages within a token budget<br/>+ date, up to 5 notes, persona"] --> Loop
    subgraph Loop["ChatLoop · exits: answer, 8 model calls, 120 s"]
        Model["Model"] -- "tool call" --> Tools["10 tools<br/>capped text results"]
        Tools -- "result" --> Model
    end
    Loop -- "answered" --> FK["FinalizeKnowledge<br/>memory, embeddings, suggestions"]
    Loop -- "step_limit · timeout · error" --> End["Plain message,<br/>nothing remembered"]
```

**Selecting it.** `CHAT_ENGINE=fsm` is the default; `CHAT_ENGINE=loop` switches 1:1 chats to the loop. A superuser also gets an FSM/Loop button in the chat input, which sends the choice with each message, so the loop can be tried on the live app without changing anyone else's chats (`requested_engine` ignores the field for other users). Group chats always use the FSM. The journal's agent is separate and does not depend on this setting.

**What the model is given.**

- **Context, just in time.** The prompt holds the recent conversation (as many messages as fit a token budget; see below), the current date and time in the user's timezone, up to five stored notes and the persona voice. Memory, events, docs and web pages are fetched through tools only when the question needs them.
- **Eleven tools** instead of the FSM's twenty-seven: `web_search`, `read_webpage`, `recall_about_topic`, `list_entities`, `summarize_user_knowledge`, `get_upcoming_events`, `get_houston_events`, `add_to_calendar`, `search_internal_docs`, `calculate`, `show_map`. Each has its description on the tool, typed arguments and a capped text result (6,000 characters by default, 8,000 for a web page, 10,000 for an events listing) with a hint for narrowing the request.
- **Maps in the chat** (loop engine only): asked where a place is, the model calls `show_map` with a place name. Code validates the name, builds the Google Maps link and puts it in the reply; the chat draws an embedded map under any message that has such a link. No key and no geocoding, so the app does not confirm the place exists (`llm/maps.py`, `frontend/src/lib/maps.ts`).
- **Images in the chat** (loop engine only): a reply that searched the web can show images from the pages it read, next to the paragraph they illustrate, each with the source's own caption and a link to its page. The model places an image by a tag the tool handed out; code resolves the tag, and the browser loads a checked copy from this app, so the CSP stays `img-src 'self'`. See [docs/chat-images.md](docs/chat-images.md).
- **Provenance in history.** Earlier assistant messages are replayed with a `[Built from: <tools>]` line, so on a follow-up the model can tell a tool-backed answer from one it wrote unaided. The events listing is treated as the source of record: the model is told not to withdraw details that came from it.

**How much history.** Both chat engines and the journal's side conversation send the model the most recent messages that fit a token budget, not a fixed number of them (`llm/history.py`). The defaults are 16,000 estimated tokens for chat (`CHAT_HISTORY_TOKENS`) and 8,000 for the journal (`JOURNAL_HISTORY_TOKENS`); one message is cut to 3,000 tokens before it counts (`CHAT_HISTORY_MESSAGE_TOKENS`). What is kept is one unbroken stretch ending at the latest message, the newest four messages are always kept, and when earlier messages are left out the prompt says how many, so the model can say that part is out of view or look it up, not answer as if it was never said. Before this the limits were 20 messages on the state machine and 12 clipped messages on the loop and in the journal. Older messages are dropped, not summarised: that is the next step.

**How long replies are.** The loop's instructions ask for depth by default: 450 to 700 words for open conversation, advice and explanations, with reasoning, specifics, options weighed and a next step; for lookups, the complete list or table first and then a few paragraphs on what matters. Short replies are for messages that are short by nature (a greeting, a yes or no) or when asked. A persona keeps the same length and must spend at least half of it on substance. There is no per-user length setting yet; the guidance lives in `INSTRUCTIONS` in `llm/chat_agent.py` and `_COMMON` in `llm/personas.py`.

**Exits.** A turn ends in one of four ways, recorded as `ChatLoopOutcome.stopped`: `answered`, `step_limit` (8 model calls, `CHAT_LOOP_MAX_REQUESTS`), `timeout` (120 seconds, `CHAT_LOOP_TIMEOUT_S`) or `error`. The loop never raises for these; the user gets a plain message and nothing from a failed turn is saved to memory. The whole turn, including memory work, is also bound by the limits shared with the FSM (`CHAT_TURN_TIMEOUT_S`, `CHAT_TURN_MAX_LLM_CALLS`).

**Trust.** Web text is wrapped in `<untrusted>` tags and labelled as data. Once a turn has read any web content, the one write tool, `add_to_calendar`, refuses to run for the rest of that turn, so text on a page cannot cause a calendar write.

**Streaming and tracing.** The reply streams as it is written. Each tool call is recorded as a step with its arguments and a summary, and the turn appears in the trace as a `ChatLoop` node followed by `FinalizeKnowledge`, so the Evals tab can compare the two engines on the same suites.

**The Workflow Trace panel for a loop turn.** The panel beside the chat was built for the state machine, where each node is a row. A loop turn is one long node, so the loop reports its own steps and the panel lists them in order while the turn runs:

| Step | What it shows |
|---|---|
| Model step | That the model was asked what to do next, what it decided (which tools it asked for, or that it wrote the reply), how long it took, and the tokens and cost of that call. |
| Tool call | The tool's name, its arguments, whether it succeeded, how long it took and the first 400 characters of what it returned. Arguments the model got wrong are shown as a failed call that was not run. |
| Added by code | Something code put in the reply that the model did not write, such as the map link. |
| How it ended | `answered`, `step_limit`, `timeout` or `error`, with the number of model and tool calls. A step that was cut off is marked as stopped; a model call the step limit prevented is marked as not run. |
| Memory update | The post-reply memory step and how long it took. |

The header gives the whole turn's duration and cost, memory step included. How it works: each step is a small dict built in one place (`telemetry/steps.py`, reported from `chat_agent.report_step`). It is sent to the browser as a `loop_step` stream event when the step starts and again, under the same id, when it ends; the same dicts are kept on the turn's trace (`steps`). After a reload the panel asks `GET /api/v1/conversations/{id}/trace` for the newest turn's steps, so the stored view is the live view, not a second reconstruction of it. Loop turns stored before this are rebuilt from their tool calls only.

Steps contain tool arguments and pieces of tool results, which can hold private data and text from web pages. So the endpoint returns a turn only to the user whose turn it was (a superuser cannot read another user's; that is the same 404 as an unknown id), it returns the steps and totals and never the raw trace, values are size-capped on the server, and the panel renders them as text. Only the newest turn of a conversation can be reopened this way; traces are not linked to individual messages. Earlier turns are in the Evals tab's Review screen. The state machine's view of the panel is unchanged.

**Trade-offs.**

| | FSM | Loop |
|---|-----|------|
| Who routes | Code and an intent agent | The model |
| Tools per turn | Usually one (more in ReAct mode) | Several, chosen as it goes |
| Model calls for a simple turn | Several (intent, reply, memory) | Fewer (the loop, then memory) |
| Predictability | The same path for the same intent; listings can bypass the model and be shown verbatim | The model may summarise or leave out part of a tool result |
| Adding a tool | Intent rules, argument-building code, routing | A function with a docstring |
| Failure modes | Wrong intent sends the turn down the wrong path | Model skips a tool it needed, or curates a long result |

The FSM stays the default until the eval suites show the loop is at least as good.

### Built-in Tools

#### Core Tools

| Tool | Trigger Keywords | Description |
|------|------------------|-------------|
| `web_search` | "search", "look up", "find online" | Search the web via DuckDuckGo (with context-aware location injection) and read the top `WEB_READ_PAGES` result pages, rendering JavaScript pages in headless Chromium |
| `read_webpage` | a pasted URL, "summarize this page" | Read one page, rendering it if it needs JavaScript. Honors robots.txt and reports sites that block automated readers instead of evading them. |
| `calculate` | "calculate", numbers in message | Evaluate math expressions |
| `define_word` | "define", "meaning of" | Look up word definitions |
| `get_current_datetime` | "time", "date", "today" | Get current date/time (in user's timezone) |
| `get_upcoming_events` | "plans", "schedule", "events" | View extracted events from group chats |
| `random_fact` | "interesting", "fun fact" | Get a random fact |
| `add_to_calendar` | "put it on my calendar", "add those as tentative" | Create one or many Google Calendar events, optionally tentative |

#### Knowledge & Memory Tools

| Tool | Trigger Keywords | Description |
|------|------------------|-------------|
| `summarize_user_knowledge` | "what do you know about me" | Summarize all knowledge about the user |
| `recall_about_topic` | "tell me about X", "what about X" | Recall specific topics from past conversations |
| `recall_group_topic` | "what has the group discussed about X" | Search group conversation history |
| `get_user_profile` | "my profile", "my preferences" | View stored preferences |
| `get_conversation_history` | "my conversations", "past chats" | View conversation history |
| `analyze_conversation_patterns` | "analyze", "patterns", "statistics" | Get usage analytics |
| `recall_from_period` | "last week", "in January", "yesterday" | Retrieve messages from a specific time period |
| `get_thread_history` | "about my project", "renovation progress" | Get cross-conversation thread history |

#### Social Graph Tools

| Tool | Trigger Keywords | Description |
|------|------------------|-------------|
| `get_person_info` | "about [name]", "who is [name]" | Get information about a person in your social graph |
| `get_pet_info` | "my dog", "about [pet name]" | Get information about your pets |
| `get_location_info` | "about [place]", "that restaurant" | Get details about a saved location |
| `list_known_people` | "people I know", "who have I mentioned" | List all people you've told the system about |
| `list_pets` | "my pets", "animals I have" | List all your pets |
| `list_locations` | "places I've mentioned", "saved locations" | List all tracked locations |
| `get_user_preferences` | "my preferences", "what I like" | Get your stored preferences by category |

#### Group Intelligence Tools

| Tool | Trigger Keywords | Description |
|------|------------------|-------------|
| `get_shared_interests` | "what do we have in common" | Find topics shared across group members |
| `get_group_consensus` | "what does the group think about X" | Analyze group sentiment on a topic |

**Context-Aware Features:**
- **Pronoun resolution**: "What about his interests?" → automatically resolves "his" to the entity being discussed (e.g., "Zane")
- **Location context**: Searches automatically include location context from conversation (e.g., "Houston") 
- **Entity resolution**: "The brewery" → resolves to "Under the Radar Brewery" from recent context

### Group Collaboration

Real-time group chat with AI assistance:

![Group Collaboration](docs/images/group-collaboration.png)

**Features:**
- Real-time messaging with WebSocket
- AI agent assistance (mention `@agent`)
- Automatic event extraction (meetings, deadlines, activities)
- Member management with owner-only controls
- Privacy controls per member

### Knowledge Graph

Optional Neo4j integration for persistent memory and context:

![Knowledge Graph](docs/images/knowledge-graph.png)

**Capabilities:**
- **Semantic search** using vector embeddings (OpenAI text-embedding-3-small)
- **Context recall** across all conversations (not just current session)
- **Topic relationships** — entities mentioned together are automatically linked
- **User interest tracking** — builds a profile of topics you've discussed
- **Single-node topics** — same topic across conversations becomes one connected node
- **Rich relationship types** — RELATES_TO, INTERESTED_IN, DISCUSSED, LIKES, LOCATED_IN, etc.
- **Interactive visualization** — force-directed graph in frontend with filtering
- **Graph explorer** — filter by node and link type, search, isolate a node's neighbourhood, find paths, and ask an agent about the graph

#### Graph Explorer

The Knowledge Graph window doubles as an explorer with a small agent attached. Manual exploration (type filters, search, N-hop neighbourhood, path between two nodes) runs in the browser with no model call. The **Ask** panel sends a question to a single-loop PydanticAI agent that reads the graph through four tools and returns an answer plus the nodes to highlight and, when asked, a filter to apply.

```mermaid
flowchart LR
    UI["Knowledge Graph window<br/>filters · canvas · node panel · ask panel"]
    API["POST /knowledge/graph/ask"]
    Agent["Graph explorer agent<br/>one loop · exits: answer, 8 requests, 90 s"]
    Tools["search_nodes · get_node<br/>traverse · find_path"]
    Snap["GraphSnapshot<br/>read-only, in memory"]
    Neo[("Neo4j<br/>user-scoped query")]
    LLM["OpenAI Responses API"]
    Trace[("turn_traces")]

    UI --> API --> Agent
    Agent <--> Tools --> Snap --> Neo
    Agent <--> LLM
    Agent -- "validated answer:<br/>node ids + type filter" --> UI
    API --> Trace
```

| Tool | Purpose |
|------|---------|
| `search_nodes` | Find nodes by name or stored details; list every node of a type |
| `get_node` | Open one node: properties and all its links |
| `traverse` | What is reachable within 1-3 hops, filtered by link or node type |
| `find_path` | Shortest chain between two nodes |

How it follows current agent-building guidance: one agent and one loop with explicit exits (structured answer, request cap, timeout); a schema-level summary in the prompt with node contents fetched just in time; short node handles instead of UUIDs; a few read-only tools with capped, high-signal output; graph text treated as untrusted data, with only validated node ids and type names reaching the UI; a per-user scoped query; and evals plus a turn trace for every question. Full reference: [docs/graph-explorer.md](docs/graph-explorer.md).

### Wrestler Themes

The header **Theme** picker dresses the whole app as Macho Man Randy Savage, Hulk Hogan, Bret "The Hitman" Hart, "Mean" Gene Okerlund or The Ultimate Warrior: palette, headshot avatar, welcome copy, and the agent answers **in that wrestler's voice** (persona rules are appended to the response agents' system prompts; substance is unchanged). The choice belongs to the conversation: `Conversation.persona` lives in `metadata.custom_data`, opening a conversation switches the app back to the wrestler it was spoken in, picking one mid-conversation saves it immediately, and themed conversations show the headshot in the sidebar. `PATCH /conversations/{id}` accepts `persona` (`"none"` clears it, unknown keys 422), and list and detail responses expose it. Headshots are CC-licensed crops from Wikimedia Commons (`frontend/public/themes/ATTRIBUTION.md`).

**How the voice works.** `prompts/persona.py` says who each character is and sets the rules; `prompts/persona_voice.py` is the bank they draw on (catchphrases, original riff lines, promo "moves", ways to finish). `persona_suffix()` deals a fresh random hand from the bank every time a prompt is built, and tells the model not to reuse openers, closers or bits from its recent replies, so the voice varies from turn to turn. The characters are meant to be unhinged: the rules ask for a full, wandering promo on open conversation (450 to 700 words, at least half of it the real answer delivered in voice, with the point stated once in bold), one loudly held opinion on matters of taste, and each character has its own way of going off the rails (`OFF_THE_RAILS`). For facts and lists they keep the list, numbers and links exact and put the voice around and between the items. Bad news is said straight in the first sentence, in voice; for truly serious topics the character drops to a quiet, sincere register. A persona never changes facts, tool choice, the trust rules or what is saved to memory. On the state machine engine an events listing bypasses the model, so `_present_listing` in `fsm/nodes.py` frames it instead: a model-written opening promo and sign-off, plus a hand-written line beside each time-of-day header (`EVENT_TAGLINES`); the event lines are shown exactly as the tool returned them. Research overviews use the same characters with a fixed prompt (`report_persona_suffix`), where the voice stays seasoning. To add material, append lines to the bank; to change how loud the personas are, edit `_COMMON` in `personas.py`.

### Deep Research

The **Research** tab runs a durable, multi-lane research job from a plain question and produces an alphaXiv-style overview you can read or listen to.

- **Three lanes in parallel.** *Academic* searches arXiv and Semantic Scholar; *Practical* searches the web and GitHub and reads the pages; *Empirical* mines both for reported numbers and extracts them into data tables with the quoted source span kept for provenance. A lane failing degrades the report instead of killing the run.
- **Synthesis, figures, write-up.** The lanes are reconciled into one section plan, the best tables are charted server-side with matplotlib, and the overview is written in an explanatory academic register with numbered citations and inline figures.
- **Narration.** After the report is saved, an OpenAI text-to-speech narration (default voice `marin`) is generated and a **Listen** button appears.
- **Depth.** *Quick* is one pass per lane. *Standard* and *Deep* add one or two recursive rounds: each lane summarises what it has, names the gaps, plans gap-driven queries, searches again and extracts more findings; the round summaries feed the synthesis.
- **Figures from the papers.** The most-cited arXiv sources are downloaded and their best figures (matched to the paper's own captions with PyMuPDF) are placed in the report with a link back to the paper, alongside charts drawn from extracted numbers.
- **Durable jobs.** Each run is a `research_jobs` row executed by an in-process background task. Every progress event is persisted, so reloading or switching tabs re-attaches and replays. A backend restart marks in-flight runs `interrupted`; figures and audio live in Postgres.

Endpoints: `POST /api/v1/research`, `GET /api/v1/research`, `GET /api/v1/research/{id}`, `GET /api/v1/research/{id}/stream` (SSE, `?token=`), `GET /api/v1/research/{id}/figures/{n}`, `GET /api/v1/research/{id}/audio`, `POST /api/v1/research/{id}/narrate`, `DELETE /api/v1/research/{id}`.

Settings: `DEFAULT_MODEL` (lanes, synthesis, writing), `FALLBACK_MODEL` (query planning), `TTS_MODEL`, `TTS_VOICE`, and optional `SEMANTIC_SCHOLAR_API_KEY` / `GITHUB_TOKEN` for higher rate limits. All agents use the OpenAI Responses API, which the GPT-5.6 and GPT-6 models require for tool use.

### Journal

The **Journal** tab is a private, dated journal. Entries are rows in Postgres (`journal_entries`), filed under a day decided once in the user's timezone, and browsed through a month calendar that marks the days with writing. A day can hold several entries; each can be edited or deleted.

- **Memory.** After a save, a background task turns the entry into the same memory chat uses: one embedding per few paragraphs (stored with a `[Journal entry, <day>]` label so recall can say where it came from), a summary node linked to topics, and the people, pets, places and preferences it mentions. An edit rebuilds the entry's embeddings and summary; a delete removes them, while merged facts stay. Journal text is the user's own words, so it is trusted for memory in the way web text is not.
- **Side conversation.** Each day has a conversation with a separate tool-loop agent (`llm/journal_agent.py`) that is given the day's entries and can call `read_journal`, `recall_about_topic`, `list_entities`, `get_upcoming_events` and `add_to_calendar`. It has no web tools, so untrusted text cannot enter a journal turn. Its replies are never treated as journal text.
- **Calendar.** Definite future plans found in an entry are stored as suggestions and shown with an "Add to calendar" button. Nothing reaches Google Calendar without that click or an explicit request in the side conversation.

Every route is scoped to the signed-in user and returns 404 for another user's entry. Endpoints: `GET /api/v1/journal/days`, `GET|POST /api/v1/journal/entries`, `PUT|DELETE /api/v1/journal/entries/{id}`, `POST /api/v1/journal/entries/{id}/remember`, `POST /api/v1/journal/entries/{id}/suggestions/{sid}/accept|dismiss`, `GET|POST|DELETE /api/v1/journal/chat`. Design and trade-offs: [docs/journal.md](docs/journal.md).

### Calendar

Google Calendar is connected per user from the user menu, and drives three different paths (the third is the journal's click-to-add suggestions, above).

- **Sync.** Events the agent extracts from group chats are pushed to the user's calendar. Each member syncs independently, with a master toggle, a calendar selector, and a confirmed-only option. Events carry a sync status, and a failed one can be retried by hand.
- **The `add_to_calendar` tool.** The agent creates events directly on request, one or many in a single message. `status="tentative"` creates them unconfirmed. A title matching the Houston events database picks up that event's real date, venue and link; otherwise `when` is parsed in the user's timezone. In a multi-event list an undated item becomes an all-day placeholder on the coming Saturday, while a single undated event gets a question instead of a guess.

Endpoints: `GET /api/v1/calendar/status`, `POST /api/v1/calendar/connect`, `POST /api/v1/calendar/disconnect`, `PATCH /api/v1/calendar/settings`, `GET /api/v1/calendar/list`.

### Evals & Tracing

Every agent turn is traced, and an eval harness measures the agent's behaviour against known answers. Results live in the **Evals** tab, which is shown to superusers only. The full reference, with diagrams and worked examples, is [docs/evals.md](docs/evals.md); the working guide for fixing one thing and proving it is [docs/improvement-loop.md](docs/improvement-loop.md).

```mermaid
flowchart LR
    DS["Suite of cases<br/>YAML"] --> SEED["Throwaway user<br/>with known memories"]
    SEED --> ENG["Real chat engine<br/>state machine or loop"]
    ENG --> TR["Turn trace"]
    TR --> SC["Code checks"]
    TR --> JU["Rubric judges<br/>optional"]
    SC --> RES[("Stored results")]
    JU --> RES
    RES --> TAB["Evals tab · CLI"]
    REAL["Real conversations"] --> REV["Review:<br/>read, name failures"]
    REV --> DS
```

- **Turn tracing.** Each turn records its path through the engine, the named predicate behind each state-machine branch, memory lookups with scores and whether they reached the prompt, tool inputs and outputs, and tokens and cost per model call. On the loop engine it also records the readable steps shown in the chat's Workflow Trace panel. Model usage is captured through pydantic-ai's OpenTelemetry instrumentation, so no call site changes. Chat turns are stored in `turn_traces`.
- **Seeded evals.** Ten suites, 110 cases: routing, tool selection, memory retrieval, entity resolution, end-to-end tasks, production incidents (a hard gate), tool failures on purpose, prompt injection, failure modes found in review, and Deep Research. Each case seeds a throwaway user with known memories, plays its turns through the real engine (`CHAT_ENGINE=fsm` or `loop`), and removes the user afterwards. Web pages, events and calendar entries can be frozen so a case gives the same answer every day.
- **Scoring in two layers.** Code checks first (tool and arguments, recall of facts, required and forbidden phrases, graph state, budgets for model and tool calls). Rubric judges second, for what code cannot read. The judge can be OpenAI, **Jev** (any OpenAI-compatible endpoint), or both, in which case the run reports how often they agree.
- **Numbers with their uncertainty.** Every pass rate carries a 95% interval. With repeats, the run reports the share of cases that passed every time. Two runs are compared case by case, and called better or worse only when the evidence is clear.
- **Checks on the graders.** `python -m agent_system.evals grader-check` (no model) requires every case to fail a reply that does no work and to accept a hand-written correct one. Judges can be scored against your own pass/fail labels. Each run stores a fingerprint of its cases and scoring, so a changed rulebook is not read as a changed agent.
- **Real conversations.** Read them in **Review**, mark the first turn that went wrong and name the failure; the counts decide which check to build next. Or tick conversations and press **Evaluate** to have them judged with rubrics.
- **Guards.** A live run stops at a spend cap (`EVAL_MAX_COST_USD`, default $5) and when the model stops answering.
- **Latency and cost.** p50/p95 per node and per turn. Costs come from `MODEL_PRICING_JSON`, then `genai-prices`, then a built-in list; calls to unpriced models are flagged and totals labelled lower bounds.

Run with `python -m agent_system.evals run --suite <name>`, `make eval-suite SUITE=memory_retrieval JUDGE=both`, or from the tab. Live runs call the model and cost money; `list` and `grader-check` are free. Endpoints are under `/api/v1/evals`.

### Observability & Security

Every request gets an ID that is returned in `X-Request-ID` and stamped on every log line it produces, along with the user's ID; logs are JSON in production. `/health` is liveness and `/health/ready` checks the database. OpenTelemetry traces and metrics (HTTP, SQL, outbound calls, and pydantic-ai agent, model and tool spans in one trace) are exported when `OTEL_EXPORTER_OTLP_ENDPOINT` is set, and `infra/observability` has a local Collector + Prometheus + Tempo + Loki + Grafana stack with a dashboard. Design and trade-offs: [docs/observability.md](docs/observability.md).

Security, in full with the reasoning and the known gaps: [docs/security.md](docs/security.md). In short, access control: data is scoped to its owner (another user's conversation or plan returns 404), the group chat socket authenticates with the access token, accounts are re-checked on every request, failed logins are throttled, and the app refuses to start in production with a placeholder `SECRET_KEY`. Web fetching is limited to public addresses: URLs from search results or model output are resolved, refused if any address is loopback, private, link-local (cloud metadata) or otherwise internal, re-checked on every redirect and for every request the headless browser makes, and the connection is pinned to the validated address (`adapters/outbound/web/url_guard.py`).

### Installable App

The frontend ships a web app manifest (`frontend/public/manifest.webmanifest`) with maskable icons, so it installs to a phone home screen and launches standalone in portrait, without browser chrome. On iOS that is Safari's **Share > Add to Home Screen**; the layout accounts for the standalone viewport and safe areas. On wide screens the reading columns scale with the viewport rather than staying fixed.

## Memory & Context Architecture

The Agent System uses a **multi-layer memory architecture** to maintain conversational context, learn user preferences, and enable intelligent recall across sessions. This section explains how PostgreSQL, Neo4j, and vector embeddings work together.

### Overview

![Memory Architecture](docs/images/memory-architecture.png)

**How They Work Together:**

1. **PostgreSQL** stores the authoritative record of all messages, conversations, users, and groups
2. **Neo4j** maintains a semantic graph of extracted knowledge (facts, topics, preferences, relationships)
3. **Vector Embeddings** enable similarity search to find relevant past context

When processing a user message, the system:
1. Loads recent messages from PostgreSQL (immediate context)
2. Queries Neo4j for relevant facts and user preferences (learned context)
3. Performs vector similarity search to find related past discussions (semantic context)
4. Assembles all context for the AI agents to generate informed responses

---

### PostgreSQL: Structured Data Storage

PostgreSQL (or SQLite for local development) serves as the **primary database** for all structured data.

#### What It Stores

| Table | Purpose | Key Fields |
|-------|---------|------------|
| `users` | User accounts | email, hashed_password, encrypted_openai_api_key |
| `conversations` | Chat sessions | user_id, title, active_plan_id, metadata |
| `messages` | All chat messages | conversation_id, role, content, tool_calls |
| `plans` | Multi-step task plans | goal_description, steps, status |
| `groups` | Collaboration groups | name, description, owner_id |
| `group_conversations` | Group chat sessions | group_id, title |
| `journal_entries` | Journal entries, the source of truth for journal text | user_id, entry_date, body, suggestions, memory_status |
| `journal_messages` | The journal's per-day side conversation | user_id, entry_date, role, content |
| `group_messages` | Messages in groups | conversation_id, user_id, content |
| `extracted_events` | Events from group chats | group_id, title, event_datetime, confidence |

#### How It Helps Context

```python
# When loading a conversation, recent messages provide immediate context
conversation = await conv_repo.get(conversation_id)
recent_messages = select_history(conversation.messages, token_budget=16000)  # as many recent messages as fit

# This context is passed to the AI agents
state = WorkflowState(
    user=user,
    conversation=conversation,  # Includes message history
    current_plan=active_plan,
)
```

**Benefits:**
- ✅ Fast, indexed lookups for recent messages
- ✅ ACID compliance for data integrity
- ✅ Efficient storage of structured metadata
- ✅ Supports complex queries (e.g., "all conversations mentioning X")

---

### Neo4j Knowledge Graph: Semantic Memory

Neo4j stores **extracted knowledge** as a graph of interconnected nodes and relationships. The graph is designed to be **interconnected** — topics mentioned across different conversations link together, and entities mentioned together in the same message form relationships.

#### Node Types

**Core Nodes:**

| Node Type | Label | Purpose | Example |
|-----------|-------|---------|---------|
| **User** | `KnowledgeNode` (node_type: 'user') | Anchors all user-specific knowledge | The logged-in user |
| **Topic** | `KnowledgeNode` (node_type: 'topic') | Entities, subjects, people, places | "Zane", "Houston", "Python" |
| **Interaction** | `KnowledgeNode` (node_type: 'interaction') | Conversation turn summary | "Asked about restaurants" |
| **Tool** | `KnowledgeNode` (node_type: 'tool') | Tools that were used | "web_search", "calculate" |
| **MessageEmbedding** | `MessageEmbedding` | Vector-embedded messages for semantic search | Stored user/assistant messages |
| **Group** | `KnowledgeNode` (node_type: 'group') | Group conversation anchor | "Cycling Group" |

**Social Graph Nodes (New):**

| Node Type | Label | Purpose | Key Properties |
|-----------|-------|---------|----------------|
| **Person** | `PersonNode` | People in your social graph | name, relationship_type, aliases, context_notes |
| **Pet** | `PetNode` | Your pets | name, species, breed, personality, food_preferences |
| **Location** | `LocationNode` | Places you mention | name, location_type, city, activities |
| **Preference** | `PreferenceNode` | Your likes/dislikes | category, value, sentiment, confidence |

**Intelligence Nodes (New):**

| Node Type | Label | Purpose | Key Properties |
|-----------|-------|---------|----------------|
| **Pattern** | `PatternNode` | Detected behavioral patterns | pattern_type, frequency, confidence, next_expected |
| **Thread** | `ThreadNode` | Cross-conversation topics | name, description, related_conversations |
| **Expertise** | `ExpertiseNode` | User skill levels | topic, level (novice→expert), evidence_count |
| **Contradiction** | `ContradictionNode` | Conflicting information | old_value, new_value, severity, resolved |

#### Relationship Types

The system uses meaningful relationships to create a rich, traversable graph:

**Core Relationships:**

| Relationship | Direction | Meaning | Example |
|--------------|-----------|---------|---------|
| **FOLLOWED_BY** | User → Interaction | User had this interaction | `(User)-[:FOLLOWED_BY]->(Interaction)` |
| **INTERESTED_IN** | User → Topic | User has discussed this topic | `(User)-[:INTERESTED_IN]->(Zane)` |
| **DISCUSSED** | User → MessageEmbedding | User's conversation messages | `(User)-[:DISCUSSED]->(Message)` |
| **MENTIONED_IN** | Interaction → Topic | Topic appeared in this interaction | `(Interaction)-[:MENTIONED_IN]->(Houston)` |
| **RELATES_TO** | Topic ↔ Topic | Topics co-mentioned together | `(Zane)-[:RELATES_TO]->(ham bones)` |
| **HAS_INTENT** | Interaction → Topic | Intent extracted from message | `(Interaction)-[:HAS_INTENT]->(question)` |
| **USED_TOOL** | Interaction → Tool | Tool was invoked | `(Interaction)-[:USED_TOOL]->(web_search)` |
| **SIMILAR_TO** | Topic ↔ Topic | Semantically related topics | `(Python)-[:SIMILAR_TO]->(Programming)` |

**Social Graph Relationships (New):**

| Relationship | Direction | Meaning | Example |
|--------------|-----------|---------|---------|
| **KNOWS** | User → Person | User knows this person | `(User)-[:KNOWS]->(Rachel)` |
| **OWNS** | User → Pet | User owns this pet | `(User)-[:OWNS]->(Zane)` |
| **FREQUENTS** | Person → Location | Person visits this location | `(Sarah)-[:FREQUENTS]->(Uchi)` |
| **WORKS_AT** | Person → Location | Person works at this place | `(Jake)-[:WORKS_AT]->(Acme Corp)` |
| **LIVES_IN** | Person → Location | Person lives here | `(Rachel)-[:LIVES_IN]->(Austin)` |
| **LOCATED_IN** | Location → Location | Location is within another | `(Uchi)-[:LOCATED_IN]->(Houston)` |

**Preference & Pattern Relationships (New):**

| Relationship | Direction | Meaning | Example |
|--------------|-----------|---------|---------|
| **LIKES** | Entity → Object | Positive preference | `(Sarah)-[:LIKES]->(omakase)` |
| **DISLIKES** | Entity → Object | Negative preference | `(User)-[:DISLIKES]->(cilantro)` |
| **HAS_PREFERENCE** | User → Preference | User has this preference | `(User)-[:HAS_PREFERENCE]->(sushi_preference)` |
| **HAS_PATTERN** | User → Pattern | User exhibits this behavior | `(User)-[:HAS_PATTERN]->(daily_weather_check)` |
| **HAS_EXPERTISE** | User → Expertise | User's skill level in topic | `(User)-[:HAS_EXPERTISE]->(Python: intermediate)` |

**Threading & Grouping (New):**

| Relationship | Direction | Meaning | Example |
|--------------|-----------|---------|---------|
| **PART_OF_THREAD** | Message → Thread | Message belongs to topic thread | `(Msg)-[:PART_OF_THREAD]->(kitchen_renovation)` |
| **MEMBER_OF** | User → Group | User is in this group | `(User)-[:MEMBER_OF]->(Cycling Club)` |
| **SHARES_INTEREST** | User ↔ User | Users share common interests | `(Alice)-[:SHARES_INTEREST]->(Bob)` |

#### Key Design Principles

**1. Single Node Per Topic (MERGE Strategy)**

Topics are stored using `MERGE` rather than `CREATE`, meaning the same topic mentioned across different conversations becomes a **single node** with multiple connections:

```cypher
// When user mentions "Zane" in multiple conversations, 
// it's always the same node
MERGE (t:KnowledgeNode {node_type: 'topic', label: 'Zane'})
ON CREATE SET t.id = $id, t.created_at = $now
ON MATCH SET t.updated_at = $now
```

This enables powerful queries like "Show me everything related to Zane" that span all conversations.

**2. Co-Mentioned Entities Are Related**

When multiple entities are mentioned in the same message, they're automatically linked with `RELATES_TO` relationships:

```
User says: "Zane loves eating ham bones"
                    │
                    ▼
         Extracted entities: ["Zane", "ham bones"]
                    │
                    ▼
         Creates:
         • (User)-[:INTERESTED_IN]->(Zane)
         • (User)-[:INTERESTED_IN]->(ham bones)
         • (Zane)-[:RELATES_TO]->(ham bones)  ← Auto-linked!
```

**3. User Connects to Topics**

Every topic extracted from a conversation is linked to the user with `INTERESTED_IN`, enabling "What do you know about me?" queries:

```cypher
// Find all topics a user has discussed
MATCH (u:KnowledgeNode {node_type: 'user', user_id: $user_id})
      -[:INTERESTED_IN]->(t:KnowledgeNode {node_type: 'topic'})
RETURN t.label as topic, count(*) as mentions
ORDER BY mentions DESC
```

**4. Messages Connect to Users**

`MessageEmbedding` nodes (used for semantic search) now connect to User nodes with `DISCUSSED` relationships, making the graph traversable from user to their conversation history:

```cypher
// Find user's semantically similar past discussions
MATCH (u:KnowledgeNode {user_id: $user_id})-[:DISCUSSED]->(m:MessageEmbedding)
WITH m, gds.similarity.cosine(m.embedding, $query_embedding) AS score
WHERE score > 0.7
RETURN m.content, score
ORDER BY score DESC
```

#### Knowledge Extraction Flow

```
User says: "I'm going to Under the Radar Brewery in Houston with Rachel"
                    │
                    ▼
         ┌─────────────────────────────┐
         │     Knowledge Agent         │
         │  (LLM entity extraction)    │
         └─────────────────────────────┘
                    │
                    ▼
         Extracted: ["Under the Radar Brewery", "Houston", "Rachel"]
                    │
                    ▼
         ┌─────────────────────────────┐
         │   record_interaction()      │
         │   (Neo4j MERGE operations)  │
         └─────────────────────────────┘
                    │
         Creates/Updates graph:
         
         (User)
           │
           ├──[:FOLLOWED_BY]──→ (Interaction: "Going to brewery...")
           │                          │
           │                          ├──[:MENTIONED_IN]──→ (Under the Radar Brewery)
           │                          ├──[:MENTIONED_IN]──→ (Houston)
           │                          └──[:MENTIONED_IN]──→ (Rachel)
           │
           ├──[:INTERESTED_IN]──→ (Under the Radar Brewery)
           ├──[:INTERESTED_IN]──→ (Houston)
           └──[:INTERESTED_IN]──→ (Rachel)
           
         Plus topic-to-topic relationships:
         (Under the Radar Brewery)──[:RELATES_TO]──→ (Houston)
         (Under the Radar Brewery)──[:RELATES_TO]──→ (Rachel)
         (Houston)──[:RELATES_TO]──→ (Rachel)
```

#### Example Graph Queries

**Find everything related to a topic:**
```cypher
MATCH (t:KnowledgeNode {label: 'Zane'})-[r]-(connected)
RETURN t, r, connected
```

**Find topics that often appear together:**
```cypher
MATCH (t1:KnowledgeNode {node_type: 'topic'})-[:RELATES_TO]-(t2:KnowledgeNode {node_type: 'topic'})
WHERE t1.label < t2.label  // Avoid duplicates
RETURN t1.label, t2.label, count(*) as co_occurrences
ORDER BY co_occurrences DESC
LIMIT 10
```

**Build a user's interest profile:**
```cypher
MATCH (u:KnowledgeNode {user_id: $user_id})-[:INTERESTED_IN]->(t:KnowledgeNode)
WITH t.label as topic, count(*) as mentions
ORDER BY mentions DESC
LIMIT 20
RETURN collect({topic: topic, mentions: mentions}) as interests
```

**Find conversation threads about a topic:**
```cypher
MATCH (t:KnowledgeNode {label: 'Houston'})<-[:MENTIONED_IN]-(i:KnowledgeNode {node_type: 'interaction'})
RETURN i.label as interaction, i.created_at as when
ORDER BY i.created_at DESC
```

#### Context Recall Example

When the user later asks "What should I do this weekend?", the system:

```cypher
// Query user's interests and related topics
MATCH (u:KnowledgeNode {user_id: $user_id})-[:INTERESTED_IN]->(t:KnowledgeNode)
OPTIONAL MATCH (t)-[:RELATES_TO]-(related:KnowledgeNode)
RETURN t.label as topic, collect(DISTINCT related.label) as related_topics
ORDER BY t.updated_at DESC
LIMIT 10
```

Returns:
- Under the Radar Brewery → related: [Houston, Rachel]
- Zane → related: [ham bones, dog, fetch]
- Houston → related: [Under the Radar Brewery, Montrose, restaurants]

The AI can then suggest: *"You mentioned Under the Radar Brewery with Rachel recently — maybe check if they have any events this weekend? Or take Zane to the park since he loves fetch!"*

#### Visualization

The frontend's Knowledge Graph view (accessible from the sidebar) renders this graph interactively:

- **Nodes** are colored by type (User = blue, Topic = green, Interaction = orange, Tool = purple)
- **Relationships** are shown as labeled edges
- **Click** a node to see its connections
- **Filter** by node type to focus on specific aspects

The graph grows richer over time as you have more conversations, building a personal knowledge base that helps the AI remember and connect information across all your interactions.

---

### Enhanced Knowledge Graph: Social Intelligence & Reasoning

Beyond basic topic tracking, the knowledge graph now supports **rich social intelligence**, **temporal awareness**, and **advanced reasoning** capabilities.

#### Social Graph: People, Pets & Locations

The system automatically extracts and tracks people, pets, and locations mentioned in your conversations, building a comprehensive social graph.

**New Node Types:**

| Node Type | Purpose | Extracted Properties |
|-----------|---------|---------------------|
| **PersonNode** | People in your life | name, aliases, relationship_type (spouse, friend, colleague, etc.), context_notes, email, phone |
| **PetNode** | Your pets | name, species, breed, age, personality traits, food preferences, health notes |
| **LocationNode** | Places you mention | name, location_type (restaurant, gym, office, etc.), address, city, neighborhood, activities |
| **PreferenceNode** | Your preferences | category, value, sentiment (-1 to +1), confidence, mention count |

**Automatic Entity Extraction:**

When you say something like:
```
"Had dinner with my wife Sarah at Uchi last night. She loved the omakase!"
```

The system extracts:
- **Person**: Sarah (relationship: spouse, context: "loved the omakase")
- **Location**: Uchi (type: restaurant, activity: dinner)
- **Preference**: Sarah likes omakase (sentiment: positive)
- **Relationship**: `(Sarah)-[:FREQUENTS]->(Uchi)`

**Example Queries Using Social Graph:**

```
User: "What restaurants has Sarah been to?"
Agent: Uses get_person_info and graph traversal to find:
       → Sarah has been to Uchi, Roka Akor, and Underbelly

User: "What does Zane like to eat?"
Agent: Uses get_pet_info to retrieve:
       → Zane (Golden Retriever) loves ham bones, chicken treats, and carrots

User: "Where do we usually go on date nights?"
Agent: Traverses (User)-[:KNOWS]->(Sarah)-[:FREQUENTS]->(Location)
       → You and Sarah frequent Uchi, Mastro's, and The Pass
```

**New Social Graph Tools:**

| Tool | Description | Example Usage |
|------|-------------|---------------|
| `get_person_info` | Get details about someone in your social graph | "What do you know about my friend Jake?" |
| `get_pet_info` | Get information about your pets | "Tell me about my dog" |
| `get_location_info` | Get details about a saved location | "What do you know about Uchi?" |
| `list_known_people` | List all people you've mentioned | "Who have I told you about?" |
| `list_pets` | List all your pets | "What pets do I have?" |
| `list_locations` | List all tracked locations | "What places have I mentioned?" |
| `get_user_preferences` | Get your stored preferences | "What are my food preferences?" |

#### Temporal Intelligence: Time-Based Recall & Patterns

The system tracks when things happen and detects behavioral patterns over time.

**Time-Based Recall:**

```
User: "What did I talk about last week?"
Agent: Uses recall_from_period to search messages from the past 7 days
       → Returns relevant conversations grouped by topic

User: "What happened on Christmas?"
Agent: Recalls messages around December 25th
       → "You mentioned having dinner at your parents' house with Sarah"
```

**Pattern Detection:**

The `PatternDetector` service identifies recurring behaviors:

| Pattern Type | Example | How It's Detected |
|-------------|---------|-------------------|
| **RECURRING_QUERY** | "What's the weather?" asked daily | Same/similar questions asked 3+ times |
| **DAILY_HABIT** | Active at 2 PM most days | Message clustering by hour across days |
| **WEEKLY_EVENT** | "Team meeting" every Monday | Weekly recurrence detection |
| **TOPIC_CYCLE** | Monthly budget review | Longer-term cyclical patterns |

**Contradiction Detection:**

When you provide conflicting information, the system detects it:

```
Past: "My favorite color is blue"
New: "I love red, it's my favorite color"

→ Contradiction detected: favorite_color changed from "blue" to "red"
→ System can ask for clarification or update based on recency
```

**New Tool:**

| Tool | Description | Example |
|------|-------------|---------|
| `recall_from_period` | Search messages within a date range | "What did we discuss in January?" |

#### Proactive Intelligence: Suggestions & Expertise

**Contextual Suggestions:**

As you chat, the system proactively retrieves related context from your knowledge graph:

```
User: "I'm planning a birthday party"

Background graph traversal finds:
→ Sarah's birthday is in March (from past mention)
→ You've hosted parties at home before
→ Sarah likes Italian food
→ Jake and Emily are close friends

This context enriches the response with personalized suggestions.
```

**Cross-Conversation Threading:**

Track ongoing projects or topics across multiple conversations:

```cypher
// Threads connect related conversations
(Thread: "Kitchen renovation")-[:INCLUDES]->(Conv1)
(Thread: "Kitchen renovation")-[:INCLUDES]->(Conv2)
(Thread: "Kitchen renovation")-[:RELATES_TO]->(Topic: "contractors")
```

| Tool | Description | Example |
|------|-------------|---------|
| `get_thread_history` | Get conversation history for an ongoing project | "What have we discussed about my renovation?" |

**Expertise Profiling:**

The system tracks your expertise level in different topics to tailor responses:

```
User has discussed Python → assessed as "intermediate"
User has discussed cooking → assessed as "novice"
User has discussed cycling → assessed as "expert"

When explaining Python:
→ Skip basic syntax explanations
→ Use technical terms freely
→ Assume knowledge of common libraries

When explaining cooking:
→ Define culinary terms
→ Provide step-by-step instructions
→ Suggest beginner-friendly approaches
```

#### Group Intelligence: Shared Knowledge

For group chats, the knowledge graph enables social intelligence across members.

**Shared Interests:**

```
Group: Cycling Club

Alice → INTERESTED_IN → cycling, gravel bikes, Strava
Bob → INTERESTED_IN → cycling, road bikes, nutrition
Carol → INTERESTED_IN → cycling, bikepacking, camping

Overlap: All members share interest in cycling
Alice & Carol: Both interested in off-road cycling
```

**Group Consensus:**

| Tool | Description | Example |
|------|-------------|---------|
| `get_shared_interests` | Find topics all/most group members care about | "What does our group have in common?" |
| `get_group_consensus` | Analyze group sentiment on a topic | "What does the team think about remote work?" |

**Example:**

```
User in group: "@agent what should we do for the team outing?"

Agent queries:
1. Shared interests across group members
2. Past group activities mentioned
3. Location preferences of members
4. Any scheduling constraints mentioned

Response: "Based on everyone's interests, you might enjoy:
- A group bike ride (3 members are cyclists)
- Visiting Top Golf (Jake and Sarah mentioned it)
- Dinner at a steakhouse (most popular cuisine preference)"
```

#### Advanced Reasoning: Inference & Aggregation

**Multi-Hop Inference:**

The inference engine derives new facts by traversing the graph:

```
Known: Sarah → FREQUENTS → Uchi
Known: Uchi → SERVES → Japanese cuisine
Known: Sarah → IS_SPOUSE_OF → User

Inferred: User might enjoy Japanese cuisine
         (via spouse's restaurant preferences)
```

**Inference Rules:**

| Rule | Pattern | Inference |
|------|---------|-----------|
| `category_preference` | Person likes X, X is in category Y | Person may like category Y |
| `location_via_person` | Person frequents Location | User may want to visit Location |
| `activity_suggestion` | Person enjoys Activity at Location | Suggest Activity at Location |

**Preference Aggregation:**

Scattered mentions are consolidated into a coherent preference profile:

```
Mentions:
- "I love sushi" (3 times, positive)
- "Hate cilantro" (2 times, negative)  
- "That Thai place was okay" (1 time, neutral)

Aggregated Profile:
├── Food
│   ├── sushi: likes (confidence: 0.9, mentions: 3)
│   ├── cilantro: dislikes (confidence: 0.85, mentions: 2)
│   └── Thai food: neutral (confidence: 0.5, mentions: 1)
```

**Example: Preference-Based Recommendations:**

```
User: "Where should I eat tonight?"

System:
1. Aggregates food preferences (likes: sushi, Italian, steak)
2. Checks location graph (restaurants near home/work)
3. Cross-references with people (Sarah likes Uchi, you went there together)
4. Applies inference (liked omakase at Uchi → may like other high-end Japanese)

Response: "Based on your preferences, I'd suggest:
- Uchi (you and Sarah loved the omakase)
- Kata Robata (similar to Uchi, highly rated)
- Or Mastro's if you're in the mood for steak"
```

---

### Vector Embeddings: Semantic Search

Vector embeddings enable **similarity-based retrieval** of past conversations and knowledge.

#### How Embeddings Work

```
Text: "I'm learning Python for data science"
                    │
                    ▼
         ┌─────────────────────┐
         │  OpenAI Embeddings  │
         │ text-embedding-3-small │
         └─────────────────────┘
                    │
                    ▼
         Vector: [0.023, -0.156, 0.089, ..., 0.042]
                 (1536 dimensions)
                    │
                    ▼
         Stored in Neo4j with message metadata
```

#### Semantic Search Process

When processing a new message, the system finds related past discussions:

```
New message: "How do I create a pandas DataFrame?"
                    │
                    ▼
         1. Generate embedding for new message
                    │
                    ▼
         2. Vector similarity search in Neo4j
         
         MATCH (m:Message)
         WHERE m.embedding IS NOT NULL
         WITH m, gds.similarity.cosine(m.embedding, $query_embedding) AS score
         WHERE score > 0.7
         RETURN m.content, score
         ORDER BY score DESC
         LIMIT 5
                    │
                    ▼
         3. Returns semantically similar messages:
         • "I'm learning Python for data science" (score: 0.89)
         • "Working with CSV files in Python" (score: 0.82)
         • "Data analysis project setup" (score: 0.76)
```

#### Why Vector Search Matters

| Scenario | Keyword Search | Vector Search |
|----------|----------------|---------------|
| Query: "DataFrame" | Finds exact matches only | Finds related: "pandas", "data tables", "CSV" |
| Query: "my pet" | Misses "Zane", "dog" | Finds: "Zane loves fetch", "dog named Zane" |
| Query: "weekend plans" | Limited matches | Finds: activities, hobbies, preferences |

---

### Context Assembly: Putting It All Together

When generating a response, the system assembles context from all sources:

```python
async def assemble_context(user_id: str, message: str) -> AssembledContext:
    # 1. Immediate context: Recent conversation messages
    recent_messages = await get_recent_messages(conversation_id, limit=20)
    
    # 2. Learned context: Facts and preferences from Neo4j
    user_knowledge = await knowledge_graph.get_user_knowledge(user_id)
    # Returns: facts, preferences, frequently discussed topics
    
    # 3. Semantic context: Related past discussions via embeddings
    message_embedding = await embedding_adapter.embed(message)
    related_messages = await knowledge_graph.semantic_search(
        user_id=user_id,
        embedding=message_embedding,
        limit=5,
    )
    
    # 4. Active plan context (if any)
    active_plan = await get_active_plan(user_id)
    
    return AssembledContext(
        recent_messages=recent_messages,
        user_facts=user_knowledge.facts,
        user_preferences=user_knowledge.preferences,
        related_history=related_messages,
        active_plan=active_plan,
    )
```

This assembled context is then provided to the AI agents, enabling responses that:
- Reference recent conversation naturally
- Remember user-specific facts ("your dog Zane")
- Connect to related past discussions
- Continue multi-step plans seamlessly

---

### Group Chat Context

Group conversations have additional context layers:

| Layer | Source | Purpose |
|-------|--------|---------|
| **Group Messages** | PostgreSQL | Recent group chat history |
| **Member Context** | Neo4j | What the system knows about each participant |
| **Extracted Events** | PostgreSQL | Upcoming events, deadlines, meetings |
| **Social Suggestions** | LLM Analysis | AI-generated activity suggestions |

When the AI assistant is mentioned in a group (`@agent`), it:
1. Loads recent group messages for conversational context
2. Identifies which users are involved
3. Recalls relevant facts about those users
4. Generates responses that consider group dynamics

---

### Performance Considerations

| Storage | Latency | Best For |
|---------|---------|----------|
| PostgreSQL | ~1-5ms | Recent messages, structured queries |
| Neo4j (graph queries) | ~10-50ms | Relationship traversal, fact lookup |
| Neo4j (vector search) | ~50-200ms | Semantic similarity, context recall |

The system prioritizes:
1. **Immediate context** (always fast, from PostgreSQL)
2. **User facts** (cached, from Neo4j)
3. **Semantic search** (async/background when possible)

For group messages, embedding storage runs in the background (fire-and-forget) to avoid blocking the real-time WebSocket connection.

## Documentation

Two sets of docs ship with this repository:

- **This README** is the engineering account: architecture, the agent roster, the two chat engines (FSM and tool loop), memory, API reference and setup.
- **[docs/graph-explorer.md](docs/graph-explorer.md)** covers the graph explorer and its agent: architecture, tools, design decisions, evals and API.
- **[docs/prompts.md](docs/prompts.md)** covers the prompts: the patterns they follow, the list of every system prompt, how wording is versioned and tied to turns and eval runs, and what goes into a prompt each turn.
- **[docs/context.md](docs/context.md)** covers validated context: the `Passage` model, the rules applied in code before text reaches a prompt, what is covered so far, and the check of a reply's links.
- **[docs/journal.md](docs/journal.md)** covers the journal: storage, how entries reach memory, the journal agent, calendar suggestions, access control and known limits.
- **[docs/evals.md](docs/evals.md)** is the reference for the eval harness and turn tracing: architecture diagrams, design trade-offs, suites, scorers, rubrics, judges, statistics, grader checks, the Evals tab, configuration, storage and API, with worked examples.
- **[docs/improvement-loop.md](docs/improvement-loop.md)** is the working guide: read real conversations, name a failure, build its check, fix one thing and measure it.
- **`src/agent_system/docs/`** is written for people using the app, and it is also loaded into the agent itself. `search_internal_docs` serves it, and the response agents route questions like "what tools do you have" or "how do I connect my calendar" to that tool, so the agent answers from these files. Anything shipped but missing there is a feature the agent will not know it has.

---

## Quick Start

### Prerequisites

- Python 3.11+
- Node.js 18+
- [uv](https://github.com/astral-sh/uv) (Python package manager)
- Docker (optional, for Neo4j)

### Installation

```bash
# Clone and enter directory
cd pydantic_ai_state

# Setup using Makefile
make setup
```

Or manually:

```bash
# Create Python virtual environment
uv venv .venv
source .venv/bin/activate

# Install Python dependencies
uv pip install -e ".[dev]"

# Install frontend dependencies
cd frontend && npm install && cd ..

# Create environment file
cp .env.example .env
```

### Configuration

Edit `.env` with your settings:

```bash
# Required
OPENAI_API_KEY=sk-your-key-here
SECRET_KEY=your-secret-key-for-jwt

# Database (SQLite default, or PostgreSQL)
DATABASE_URL=sqlite+aiosqlite:///./agent_system.db
# DATABASE_URL=postgresql+asyncpg://user:pass@localhost/dbname

# Optional: Neo4j Knowledge Graph
NEO4J_URI=bolt://localhost:7687
NEO4J_USER=neo4j
NEO4J_PASSWORD=password

# Optional: Encryption key for user API keys
ENCRYPTION_KEY=your-fernet-key

# Optional: Evals (see docs/evals.md)
EVAL_OPENAI_API_KEY=sk-...            # defaults to OPENAI_API_KEY
EVAL_JUDGE_MODEL=openai:gpt-6-astra
JEV_BASE_URL=https://jev.example/v1   # OpenAI-compatible Jev judge; unset = disabled
JEV_MODEL=jev
MODEL_PRICING_JSON={"gpt-6-astra": {"input": 0, "output": 0}}   # USD per 1M tokens

# Optional: web page reading (web_search reads the top N results; read_webpage reads a URL)
WEB_READ_PAGES=3
WEB_JS_RENDER=true                    # headless Chromium via Playwright (installed in the Docker image)

# Optional: chat engine for 1:1 chats ("fsm" is the default; "loop" is the single tool loop)
CHAT_ENGINE=fsm
CHAT_LOOP_MAX_REQUESTS=8              # model calls per turn (loop engine)
CHAT_LOOP_TIMEOUT_S=120               # seconds per turn (loop engine)
CHAT_TURN_TIMEOUT_S=240               # whole turn, either engine, including memory work
CHAT_TURN_MAX_LLM_CALLS=30
CHAT_HISTORY_TOKENS=16000            # recent conversation sent to the model, in estimated tokens
JOURNAL_HISTORY_TOKENS=8000

# Optional: LLM request limits
LLM_REQUEST_TIMEOUT_S=120
RESEARCH_REQUEST_TIMEOUT_S=600
LLM_MAX_RETRIES=1
```

### Running the Application

**Using Makefile:**

```bash
# Start backend (terminal 1)
make backend

# Start frontend (terminal 2)
make frontend
```

**Or manually:**

```bash
# Backend
source .venv/bin/activate
uvicorn agent_system.adapters.inbound.api.main:app --reload --port 8000

# Frontend (separate terminal)
cd frontend
npm run dev
```

**Access the application:**
- Frontend: http://localhost:3000
- API Docs: http://localhost:8000/docs
- API ReDoc: http://localhost:8000/redoc

## User Setup

### First-Time Setup (Bootstrap)

When no users exist, create the admin account:

![Bootstrap Flow](docs/images/bootstrap-flow.png)

1. Open http://localhost:3000
2. Click "Create Admin Account"
3. Enter email and password
4. You're now logged in as superuser

### User Management (Admin)

Admins can manage users from the dropdown menu → "Manage Users":

- **Create users**: Add new users with email/password
- **Verify users**: Approve pending users
- **Deactivate users**: Disable user access
- **Delete users**: Remove users permanently

### Per-User API Keys

Users can set their own OpenAI API key:

1. Click your email in the header → "API Key Settings"
2. Enter your OpenAI API key (starts with `sk-`)
3. Your key is encrypted and stored securely
4. The system falls back to the global key if none set

## API Reference

### Authentication

```bash
# Login
curl -X POST http://localhost:8000/api/v1/auth/login \
  -H "Content-Type: application/json" \
  -d '{"email": "user@example.com", "password": "password"}'

# Get current user
curl http://localhost:8000/api/v1/auth/me \
  -H "Authorization: Bearer <token>"
```

### Agent Chat

```bash
# Send message
curl -X POST http://localhost:8000/api/v1/agent/chat \
  -H "Authorization: Bearer <token>" \
  -H "Content-Type: application/json" \
  -d '{"message": "What is the capital of France?"}'

# Stream response with FSM trace
curl -N http://localhost:8000/api/v1/agent/chat/stream \
  -H "Authorization: Bearer <token>" \
  -H "Content-Type: application/json" \
  -d '{"message": "Search for Python tutorials"}'
```

### Conversations

```bash
# List conversations
curl http://localhost:8000/api/v1/conversations \
  -H "Authorization: Bearer <token>"

# Create conversation
curl -X POST http://localhost:8000/api/v1/conversations \
  -H "Authorization: Bearer <token>" \
  -H "Content-Type: application/json" \
  -d '{"title": "My Chat"}'

# Get conversation with messages
curl http://localhost:8000/api/v1/conversations/<id> \
  -H "Authorization: Bearer <token>"
```

### Groups

```bash
# Create group
curl -X POST http://localhost:8000/api/v1/groups \
  -H "Authorization: Bearer <token>" \
  -H "Content-Type: application/json" \
  -d '{"name": "Team Chat", "description": "Our team discussions"}'

# Add member (owner only)
curl -X POST http://localhost:8000/api/v1/groups/<id>/members \
  -H "Authorization: Bearer <token>" \
  -H "Content-Type: application/json" \
  -d '{"user_id": "<user-id>"}'

# Get extracted events
curl http://localhost:8000/api/v1/groups/<id>/events \
  -H "Authorization: Bearer <token>"
```

### Plans

```bash
# Create plan
curl -X POST http://localhost:8000/api/v1/plans \
  -H "Authorization: Bearer <token>" \
  -H "Content-Type: application/json" \
  -d '{
    "goal_description": "Build a web scraper",
    "success_criteria": ["Scraper works", "Data is saved"],
    "steps": [
      {"description": "Design the scraper"},
      {"description": "Implement parsing"},
      {"description": "Test with sample sites"}
    ]
  }'

# Activate plan
curl -X POST http://localhost:8000/api/v1/plans/<id>/activate \
  -H "Authorization: Bearer <token>"
```

### Knowledge Graph

```bash
# Get user's knowledge graph
curl http://localhost:8000/api/v1/knowledge/graph \
  -H "Authorization: Bearer <token>"

# Ask the graph explorer agent (returns answer, highlight_node_ids, filter, steps, usage)
curl -X POST http://localhost:8000/api/v1/knowledge/graph/ask \
  -H "Authorization: Bearer <token>" -H "Content-Type: application/json" \
  -d '{"question": "Which places do the people I know go to?"}'

# Clear knowledge graph
curl -X DELETE http://localhost:8000/api/v1/knowledge/graph \
  -H "Authorization: Bearer <token>"
```

### Direct Tool Access

```bash
# List all tools
curl http://localhost:8000/api/v1/tools \
  -H "Authorization: Bearer <token>"

# Search the web
curl "http://localhost:8000/api/v1/tools/search?query=python+tutorials" \
  -H "Authorization: Bearer <token>"

# Calculate
curl "http://localhost:8000/api/v1/tools/calculate?expression=2**10" \
  -H "Authorization: Bearer <token>"

# Get current time
curl http://localhost:8000/api/v1/tools/datetime \
  -H "Authorization: Bearer <token>"

# Define a word
curl http://localhost:8000/api/v1/tools/define/serendipity \
  -H "Authorization: Bearer <token>"
```

### Evals (superuser)

```bash
# Start a suite run
curl -X POST http://localhost:8000/api/v1/evals/runs \
  -H "Authorization: Bearer <token>" -H "Content-Type: application/json" \
  -d '{"suite": "memory_retrieval", "judge": "both", "repeats": 1}'

# Judge some of your real conversations
curl -X POST http://localhost:8000/api/v1/evals/runs \
  -H "Authorization: Bearer <token>" -H "Content-Type: application/json" \
  -d '{"conversation_ids": ["<id>", "<id>"], "judge": "openai"}'

# Run summary, case results, and the full trace of one case
curl http://localhost:8000/api/v1/evals/runs/<run_id> -H "Authorization: Bearer <token>"
curl http://localhost:8000/api/v1/evals/runs/<run_id>/cases -H "Authorization: Bearer <token>"
curl http://localhost:8000/api/v1/evals/cases/<case_result_id> -H "Authorization: Bearer <token>"
```

## Neo4j Setup (Optional)

For knowledge graph features, run Neo4j:

```bash
# Using Docker
docker run -d --name neo4j \
  -p 7474:7474 -p 7687:7687 \
  -e NEO4J_AUTH=neo4j/password \
  neo4j:latest

# Or using Makefile
make neo4j
```

Then update `.env`:
```
NEO4J_URI=bolt://localhost:7687
NEO4J_USER=neo4j
NEO4J_PASSWORD=password
```

Access Neo4j Browser: http://localhost:7474

## Testing

```bash
# Run all tests
make test

# Or manually
pytest

# Run by category
pytest -m unit          # Unit tests only
pytest -m integration   # Integration tests
pytest -m e2e           # End-to-end tests

# With coverage
pytest --cov=agent_system --cov-report=term-missing
```

### Evals

Unit tests check code; evals check the agent's behaviour against real models. See [Evals & Tracing](#evals--tracing) and [docs/evals.md](docs/evals.md).

```bash
python -m agent_system.evals list                             # suites, case counts, what each one claims (free)
python -m agent_system.evals grader-check                     # checks the cases themselves (free, no model)
make eval-suite SUITE=memory_retrieval JUDGE=both            # live models, seeded users (costs money)
python -m agent_system.evals run --suite routing --fail-under 0.8   # exit 1 below 80%
pytest tests/unit/evals                                       # scorers, rubrics, judges, statistics, trace math
python -m agent_system.evals graph-qa --fail-under 0.9        # graph explorer agent on a synthetic graph (no DB or Neo4j)
pytest tests/integration/test_eval_harness.py                 # whole harness on Neo4j + TestModel (Docker)
```

## Development

### Makefile Commands

```bash
make setup      # Full setup (install + create .env)
make install    # Install all dependencies
make backend    # Run backend server
make frontend   # Run frontend dev server
make test       # Run tests
make lint       # Run linters
make clean      # Clean build artifacts
make neo4j      # Start Neo4j container
make eval-list  # List eval suites and rubrics
make eval       # Run the six suites in EVAL_SUITES (JUDGE=openai|jev|both|none, REPEATS=n)
make eval-suite SUITE=routing   # One suite, with the failure analysis printed
make eval-graph # Graph explorer agent evals (REPEATS=n)
```

### Code Style

- **Python**: Formatted with Black, linted with Ruff
- **TypeScript**: ESLint + Prettier
- **Architecture**: Hexagonal/Ports & Adapters
- **Testing**: pytest with unit/integration/e2e markers

## Frontend Features

### Individual Chat
- Conversation management
- Real-time FSM trace visualization
- Suggestion chips for quick actions
- Dark/light mode

### Group Collaboration
- Real-time messaging via WebSocket
- AI agent assistance (`@agent` mentions)
- Automatic event extraction
- Member management (owner controls)
- Online presence indicators

### Knowledge Graph
- Interactive force-directed visualization
- Filter by node type and link type, with counts; search across labels and properties
- Node panel: properties, links, 1-3 hop neighbourhood focus, path to another node
- Ask panel: questions answered from the graph, with matching nodes highlighted and the lookups shown

### Evals (superusers)
- Start suite runs and see run history, scorecards with intervals, judge scores, node latency, cost and failure analyses
- Compare a run against an earlier one: a paired verdict, regressions and fixes, and whether the cases or scoring changed
- Open any case or real conversation as a predicate tree over the FSM
- Label case results pass or fail to check the judges against your own verdicts
- Review your real conversations, name failure modes, and draft a regression case from a failed one
- Tick real conversations and judge them in one run

### Settings
- API key management (per-user)
- Password change
- User management (admin)
- Theme preferences

## Security

- **Authentication**: JWT tokens with bcrypt password hashing
- **Authorization**: Role-based (user, superuser)
- **API Keys**: Fernet encryption for stored keys
- **Privacy**: Per-member sharing controls in groups

## License

MIT
