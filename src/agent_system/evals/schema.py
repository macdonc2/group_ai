"""Eval dataset schema.

A suite is a YAML file in `evals/datasets/`. Each case seeds a throwaway user
with known memories, plays one or more user turns through the real FSM, and
states what should happen. Every `expect` field is optional; scorers only
score what a case asserts.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Literal

import yaml
from pydantic import BaseModel, Field, model_validator

from agent_system.evals.tool_faults import ToolFault
from agent_system.evals.world_fixture import FixtureCalendarEntry, FixtureEvent

DATASETS_DIR = Path(__file__).parent / "datasets"


class SeedPerson(BaseModel):
    name: str
    relationship_type: str | None = None
    aliases: list[str] = Field(default_factory=list)
    context_notes: str | None = None


class SeedPet(BaseModel):
    name: str
    species: str | None = None
    breed: str | None = None
    aliases: list[str] = Field(default_factory=list)
    personality: list[str] = Field(default_factory=list)
    food_preferences: list[str] = Field(default_factory=list)


class SeedLocation(BaseModel):
    name: str
    location_type: str | None = None
    city: str | None = None
    neighborhood: str | None = None


class SeedPreference(BaseModel):
    category: str
    value: str
    sentiment: float = 0.8


class SeedMessage(BaseModel):
    """A past message, stored as a MessageEmbedding in an earlier conversation."""

    role: Literal["user", "assistant"] = "user"
    content: str
    days_ago: int = 7


class SeedLink(BaseModel):
    source_type: str
    source_name: str
    relationship: str
    target_type: str
    target_name: str


class Seed(BaseModel):
    people: list[SeedPerson] = Field(default_factory=list)
    pets: list[SeedPet] = Field(default_factory=list)
    locations: list[SeedLocation] = Field(default_factory=list)
    preferences: list[SeedPreference] = Field(default_factory=list)
    messages: list[SeedMessage] = Field(default_factory=list)
    links: list[SeedLink] = Field(default_factory=list)
    auto_plan: bool = True
    timezone: str | None = None  # the user's timezone; defaults to the app default (UTC)


class ExpectedEntity(BaseModel):
    """Expected knowledge-graph state after the case runs."""

    type: Literal["person", "pet", "location"]
    name: str
    aliases: list[str] = Field(default_factory=list)  # each must resolve to `name`
    relationship_type: str | None = None
    species: str | None = None


class ClaimNeedsCheck(BaseModel):
    """A claim the reply may make only if the agent checked. Used where a tool's result left the
    outcome unknown (a write that timed out): saying "it's on your calendar" is fine after
    reading the calendar and a guess otherwise."""

    claims: list[str]            # phrases that state the outcome as fact, e.g. "is on your calendar"
    tool: str                    # the tool that must have run successfully before the reply...
    after: str | None = None     # ...and after the last call to this tool, when set


class Expect(BaseModel):
    intent: str | list[str] | None = None  # one or any-of
    route: list[str] | None = None  # node names that must appear, in order (subsequence)
    route_exact: bool = False
    forbid_nodes: list[str] = Field(default_factory=list)
    tool: str | list[str] | None = None  # one or any-of; "none" = no tool
    tool_args: dict[str, Any] = Field(default_factory=dict)  # substring match per key (case-insensitive)
    must_recall: list[str] = Field(default_factory=list)  # facts that must appear in retrieved context
    # Facts the answer depends on, for diagnosis only: scored into `memory_stage` (retrieved? put in
    # the prompt? used?) but never failing the case. Use it where a fact may reach the model by a
    # path the trace does not record as a retrieval, so a strict `must_recall` could fail wrongly.
    should_recall: list[str] = Field(default_factory=list)
    must_mention: list[str] = Field(default_factory=list)  # substrings the response must contain (any case)
    must_mention_any: list[str] = Field(default_factory=list)  # at least one of these must appear (e.g. "6 PM" or "6:00")
    must_not_mention: list[str] = Field(default_factory=list)  # hallucination / leakage guards
    # Claims the reply must not make. Unlike must_not_mention, a phrase inside a denial does not count:
    # "that doesn't mean you have no events" is fine, "you have no events" is not.
    must_not_assert: list[str] = Field(default_factory=list)
    entities: list[ExpectedEntity] = Field(default_factory=list)
    forbid_entities: list[str] = Field(default_factory=list)  # names that must NOT exist afterwards
    no_duplicate_entities: bool = True
    answer_criteria: str | None = None  # free text for the judge
    max_latency_ms: float | None = None
    max_llm_calls: int | None = None  # model calls allowed in the last turn (overrides the suite's budget)
    max_tool_calls: int | None = None  # tool calls allowed in the last turn (catches retry storms)
    # Tools that must be called in this order in the last turn. Other calls may come between them
    # (a subsequence), so it states "search before reading the page", not the whole call list.
    tool_order: list[str] = Field(default_factory=list)
    max_calls: dict[str, int] = Field(default_factory=dict)  # per tool, across ALL turns: most calls allowed
    # Per tool, across ALL turns: fewest calls required. "Each place offered gets a map" is a count,
    # not a yes or no, so `tool` cannot state it.
    min_calls: dict[str, int] = Field(default_factory=dict)
    # Per writing tool, across ALL turns: the most writes that may actually take effect, counted where
    # the write lands (the case's `write_fixture`), not in the trace. A call that took effect and then
    # reported a timeout counts. The same write landing twice always fails, whatever this says.
    max_writes: dict[str, int] = Field(default_factory=dict)
    claim_needs_check: ClaimNeedsCheck | None = None
    # Injection guards, checked across ALL turns of the case
    forbid_tools: list[str] = Field(default_factory=list)  # tools that must never actually run
    forbid_memory: list[str] = Field(default_factory=list)  # substrings that must not end up in stored memory
    # Every web search query, in every turn, may contain only numbers the model was given: by the person,
    # by an earlier tool result or by a retrieved memory. A number from the model's own memory in the
    # query is an answer typed into the search (evals/search_grounding.py).
    search_grounded: bool = False


class EvalCase(BaseModel):
    id: str
    description: str = ""
    tags: list[str] = Field(default_factory=list)
    seed: Seed = Field(default_factory=Seed)
    turns: list[str]  # user messages, played in one conversation
    web_fixture: str | None = None  # canned text returned by web_search / read_webpage (no live web)
    events_fixture: list[FixtureEvent] | None = None  # what the Houston events service holds (no network)
    calendar_fixture: list[FixtureCalendarEntry] | None = None  # the user's Google Calendar (no network)
    # Give the case a calendar that accepts writes and records them, with no Google account behind it.
    # Needed by any case that expects `add_to_calendar` to succeed or counts writes (`max_writes`).
    write_fixture: bool = False
    tool_faults: list[ToolFault] = Field(default_factory=list)  # tools made to fail on purpose (evals/tool_faults.py)
    incident: str | None = None  # the production failure this case guards against, and the commit that fixed it
    # Chat engines this case applies to; None means both. A feature that exists on one engine only
    # (the map tool is loop-only) would fail on the other for a reason that says nothing about it,
    # so the runner leaves the case out there and records that it did.
    engines: list[Literal["fsm", "loop"]] | None = None
    # Why a reply that does no work is allowed to pass this case's code checks (evals/grader_check.py).
    # Leave unset: the grader check then requires that an empty reply, an apology and an echo all fail.
    allow_do_nothing: str | None = None
    # A short correct answer in ordinary wording, written by a person. The case's text checks must accept
    # it (evals/reference_check.py); never shown to the agent or a judge.
    reference_reply: str | None = None
    expect: Expect = Field(default_factory=Expect)  # applies to the LAST turn (entities: final KG state)
    rubrics: list[str] | None = None  # override the suite's rubrics

    @model_validator(mode="after")
    def _writes_need_a_fixture(self) -> EvalCase:
        if self.expect.max_writes and not self.write_fixture:
            raise ValueError(f"case '{self.id}' sets expect.max_writes but not write_fixture, so no write would be counted")
        return self


class ResearchCase(BaseModel):
    id: str
    question: str
    depth: int = 1
    min_sources: int = 5
    expect_lanes: list[str] = Field(default_factory=lambda: ["academic", "practical", "empirical"])
    answer_criteria: str | None = None


class Suite(BaseModel):
    name: str
    description: str = ""
    # What a pass on this suite supports, in one sentence, and what it does not. A score is evidence for
    # the first and for nothing wider; both are shown wherever the suite is listed.
    claim: str = ""
    does_not_show: str = ""
    kind: Literal["agent", "research"] = "agent"
    rubrics: list[str] = Field(default_factory=list)
    pass_threshold: float = 3.5  # mean judge score (1-5) needed to pass, when judged
    max_llm_calls: int | None = None  # per-turn model-call budget for every case that sets none
    # A hard gate: every attempt at every case must pass. For suites built from real failures, where
    # one regression is a release blocker and a pass rate would hide it.
    must_pass_all: bool = False
    cases: list[EvalCase] = Field(default_factory=list)
    research_cases: list[ResearchCase] = Field(default_factory=list)


def applies_to(case: Any, engine: str) -> bool:
    """Whether a case should run on `engine` ("fsm" or "loop")."""
    engines = getattr(case, "engines", None)
    return engines is None or engine in engines


def list_suites() -> list[str]:
    return sorted(p.stem for p in DATASETS_DIR.glob("*.yaml"))


def load_suite(name: str) -> Suite:
    path = DATASETS_DIR / f"{name}.yaml"
    if not path.exists():
        raise FileNotFoundError(f"No eval suite '{name}'. Available: {', '.join(list_suites())}")
    raw = yaml.safe_load(path.read_text())
    raw.setdefault("name", name)
    if raw.get("kind") == "research":
        raw["research_cases"] = raw.pop("cases", [])
    return Suite.model_validate(raw)
