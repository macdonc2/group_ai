"""What the model is told about each tool, as a short fingerprint per tool.

A tool's description and argument schema are part of the prompt. Rewording one changes what
the model does as surely as a code change, and it shows in no test that does not call a model.
This module gives every tool of both chat engines a digest of exactly what the model sees, so
that a change can be noticed, named and tied to a run:

- every saved turn records the overall digest (`trace_repository.save_turn_trace`), so a turn
  can be matched to the tool wording it ran with;
- every eval run records the per-tool digests (`evals/provenance.py`), so a comparison of two
  runs says which tools were reworded between them;
- a unit test compares the digests with a committed snapshot (`tool_contracts.snapshot.json`),
  so rewording a tool is a deliberate, reviewed step and not a side effect.

What it does not cover: the engines' system prompts, and what a tool does. Only the words and
the schema that describe it to the model.
"""

from __future__ import annotations

import hashlib
import json
from functools import lru_cache
from pathlib import Path
from typing import Any

SNAPSHOT = Path(__file__).with_name("tool_contracts.snapshot.json")


def _digest(value: Any) -> str:
    return hashlib.sha256(json.dumps(value, sort_keys=True, default=str).encode()).hexdigest()[:12]


def describe() -> dict[str, dict[str, Any]]:
    """`engine/tool` -> the description and argument schema the model is given for it."""
    from agent_system.adapters.outbound.llm import tools
    from agent_system.adapters.outbound.llm.chat_agent import chat_agent
    from agent_system.adapters.outbound.llm.schemas import IntentAnalysis

    out: dict[str, dict[str, Any]] = {}
    for name, tool in chat_agent._function_toolset.tools.items():  # noqa: SLF001 - no public listing
        definition = tool.tool_def
        out[f"loop/{name}"] = {"description": definition.description, "parameters": definition.parameters_json_schema}
    for name, info in tools.AVAILABLE_TOOLS.items():
        out[f"fsm/{name}"] = {"description": info.get("description"), "parameters": info.get("parameters")}
    # The state machine picks a tool through two fields of the intent schema, whose descriptions
    # list every tool and how to fill its input. They are tool wording too.
    for field in ("suggested_tool", "tool_input"):
        out[f"fsm/intent.{field}"] = {"description": IntentAnalysis.model_fields[field].description, "parameters": None}
    return out


@lru_cache(maxsize=1)
def contracts() -> dict[str, str]:
    """`engine/tool` -> digest. Fixed for the life of the process: tools are defined at import."""
    return {name: _digest(body) for name, body in sorted(describe().items())}


def digest() -> str:
    """One digest over every tool, for stamping a turn."""
    return _digest(contracts())


def load_snapshot() -> dict[str, str]:
    return json.loads(SNAPSHOT.read_text()) if SNAPSHOT.exists() else {}


def write_snapshot() -> dict[str, str]:
    current = contracts()
    SNAPSHOT.write_text(json.dumps(current, indent=2, sort_keys=True) + "\n")
    return current


def changed(before: dict[str, str] | None, after: dict[str, str] | None) -> dict[str, list[str]]:
    """Tools reworded, added and removed between two sets of digests."""
    before, after = before or {}, after or {}
    return {
        "reworded": sorted(n for n in set(before) & set(after) if before[n] != after[n]),
        "added": sorted(set(after) - set(before)),
        "removed": sorted(set(before) - set(after)),
    }
