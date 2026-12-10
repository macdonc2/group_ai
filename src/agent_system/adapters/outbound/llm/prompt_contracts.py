"""Which wording each agent was given, as a short fingerprint per system prompt.

A system prompt decides what an agent does as surely as its code, and a change to one shows
in no test that does not call a model. `tool_contracts.py` already does this for what the
model is told about each tool; this module does it for the instructions themselves, so that a
change can be noticed, named and tied to a run:

- every saved turn records the overall digest (`trace_repository.build_stamp`), and the turn's
  span carries it to the tracing backend, so a turn can be matched to the wording it ran with;
- every eval run records the per-prompt digests (`evals/provenance.py`), so a comparison of
  two runs says which prompts were reworded between them;
- a unit test compares the digests with a committed snapshot (`prompt_contracts.snapshot.json`),
  so rewording a prompt is a deliberate, reviewed step and not a side effect.

What is covered: the fixed text of every system prompt in the app, and each persona's rules
and voice bank. What is not: text assembled per turn (the date, stored notes, history, tool
results, the random hand a persona draws), the eval judge's prompt (rulebook, not app; see
`evals/provenance.py`), and what the model does with any of it.

A new prompt goes in `PROMPTS`. A unit test finds constants named `...PROMPT...` or
`...INSTRUCTIONS...` that are not listed. It cannot find prompt text under another name (a
voice or a rules block appended by an instructions function), so list those by hand.
"""

from __future__ import annotations

import hashlib
import importlib
import json
from functools import lru_cache
from pathlib import Path
from typing import Any

SNAPSHOT = Path(__file__).with_name("prompt_contracts.snapshot.json")

_LLM = "agent_system.adapters.outbound.llm"

# name the fingerprint is reported under -> (module, constant). The name says which feature
# the prompt belongs to and which agent reads it.
PROMPTS: dict[str, tuple[str, str]] = {
    "loop/chat": (f"{_LLM}.chat_agent", "INSTRUCTIONS"),
    "fsm/coordinator": (f"{_LLM}.agents", "COORDINATOR_SYSTEM_PROMPT"),
    "fsm/intent": (f"{_LLM}.agents", "INTENT_SYSTEM_PROMPT"),
    "fsm/planning": (f"{_LLM}.agents", "PLANNING_SYSTEM_PROMPT"),
    "fsm/react_planning": (f"{_LLM}.agents", "REACT_PLANNING_SYSTEM_PROMPT"),
    "fsm/step_execution": (f"{_LLM}.agents", "STEP_EXECUTION_SYSTEM_PROMPT"),
    "fsm/synthesis": (f"{_LLM}.agents", "SYNTHESIS_SYSTEM_PROMPT"),
    "fsm/tool_selection": (f"{_LLM}.agents", "TOOL_SYSTEM_PROMPT"),
    "fsm/knowledge": (f"{_LLM}.agents", "KNOWLEDGE_SYSTEM_PROMPT"),
    "memory/extraction": (f"{_LLM}.knowledge_extractor", "KNOWLEDGE_EXTRACTION_PROMPT"),
    "memory/entity_type": (f"{_LLM}.knowledge_extractor", "ENTITY_TYPE_DETECTION_PROMPT"),
    "memory/events": (f"{_LLM}.event_extractor", "EVENT_EXTRACTION_PROMPT"),
    "memory/contradiction": (f"{_LLM}.contradiction_detector", "CONTRADICTION_PROMPT"),
    "memory/expertise": (f"{_LLM}.expertise_profiler", "EXPERTISE_PROMPT"),
    "memory/datetime": (f"{_LLM}.datetime_parser", "DATETIME_INTERPRETATION_PROMPT"),
    "journal/agent": (f"{_LLM}.journal_agent", "INSTRUCTIONS"),
    "journal/suggestion": (f"{_LLM}.journal_memory", "SUGGESTION_PROMPT"),
    "recipes/agent": (f"{_LLM}.recipe_agent", "INSTRUCTIONS"),
    "recipes/house_voice": (f"{_LLM}.recipe_agent", "_HOUSE_VOICE"),
    "recipes/ring_rules": (f"{_LLM}.recipe_agent", "_RING_RULES"),
    "graph/agent": (f"{_LLM}.graph_agent", "INSTRUCTIONS"),
    "groups/summary": (f"{_LLM}.group_summarizer", "GROUP_SUMMARY_PROMPT"),
    "groups/social_matching": (f"{_LLM}.group_summarizer", "SOCIAL_MATCHING_PROMPT"),
    "chat/title": (f"{_LLM}.title_generator", "TITLE_SYSTEM_PROMPT"),
    "research/narration": ("agent_system.adapters.outbound.research.narration", "INSTRUCTIONS"),
    "research/query_plan": ("agent_system.adapters.outbound.research.lanes", "QUERY_PLAN_PROMPT"),
    "research/query_plan_guidance": ("agent_system.adapters.outbound.research.lanes", "QUERY_PLAN_GUIDANCE"),
    "research/gap_plan": ("agent_system.adapters.outbound.research.lanes", "GAP_PLAN_PROMPT"),
    "research/findings": ("agent_system.adapters.outbound.research.lanes", "FINDINGS_PROMPT"),
    "research/findings_roles": ("agent_system.adapters.outbound.research.lanes", "FINDINGS_ROLES"),
    "research/tables": ("agent_system.adapters.outbound.research.lanes", "TABLES_PROMPT"),
    "research/synthesis": ("agent_system.adapters.outbound.research.writer", "SYNTHESIS_PROMPT"),
    "research/report": ("agent_system.adapters.outbound.research.writer", "REPORT_PROMPT"),
    "research/report_persona_rules": (f"{_LLM}.personas", "_REPORT_COMMON"),
    "fsm/event_listing": ("agent_system.adapters.outbound.fsm.nodes", "EVENT_LISTING_PROMPT"),
    "fsm/event_listing_task": ("agent_system.adapters.outbound.fsm.nodes", "EVENT_LISTING_TASK_PROMPT"),
}


def _digest(value: Any) -> str:
    return hashlib.sha256(json.dumps(value, sort_keys=True, default=str).encode()).hexdigest()[:12]


def describe() -> dict[str, Any]:
    """name -> the fixed wording the model is given under that name."""
    from agent_system.adapters.outbound.llm import personas

    out: dict[str, Any] = {}
    for name, (module, constant) in PROMPTS.items():
        out[name] = getattr(importlib.import_module(module), constant)
    # A persona is prompt text too: its rules are appended to the reply prompt, and its voice
    # bank is what the per-turn hand is drawn from.
    for key, persona in personas.PERSONAS.items():
        out[f"persona/{key}"] = {
            "rules": persona.get("rules"), "off_the_rails": personas.OFF_THE_RAILS.get(key),
            "common": personas._COMMON, "bank": personas.BANK.get(key),  # noqa: SLF001
        }
    return out


@lru_cache(maxsize=1)
def contracts() -> dict[str, str]:
    """name -> digest. Fixed for the life of the process: prompts are constants."""
    return {name: _digest(body) for name, body in sorted(describe().items())}


def digest() -> str:
    """One digest over every prompt, for stamping a turn."""
    return _digest(contracts())


def load_snapshot() -> dict[str, str]:
    return json.loads(SNAPSHOT.read_text()) if SNAPSHOT.exists() else {}


def write_snapshot() -> dict[str, str]:
    current = contracts()
    SNAPSHOT.write_text(json.dumps(current, indent=2, sort_keys=True) + "\n")
    return current


def changed(before: dict[str, str] | None, after: dict[str, str] | None) -> dict[str, list[str]]:
    """Prompts reworded, added and removed between two sets of digests."""
    before, after = before or {}, after or {}
    return {
        "reworded": sorted(n for n in set(before) & set(after) if before[n] != after[n]),
        "added": sorted(set(after) - set(before)),
        "removed": sorted(set(before) - set(after)),
    }
