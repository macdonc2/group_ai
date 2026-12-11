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

What is covered: every constant in the `adapters/outbound/prompts` package, which is where all
prompt text lives, and each persona's rules and voice bank. There is no list to keep: adding
a constant there adds a fingerprint. What is not covered: text assembled per turn (the date,
stored notes, history, tool results, the random hand a persona draws), the eval judge's
prompt (rulebook, not app; see `evals/provenance.py`), and what the model does with any of it.
"""

from __future__ import annotations

import hashlib
import json
from functools import lru_cache
from pathlib import Path
from typing import Any

SNAPSHOT = Path(__file__).with_name("prompt_contracts.snapshot.json")


def _digest(value: Any) -> str:
    return hashlib.sha256(json.dumps(value, sort_keys=True, default=str).encode()).hexdigest()[:12]


def describe() -> dict[str, Any]:
    """name -> the fixed wording the model is given under that name."""
    from agent_system.adapters.outbound import prompts
    from agent_system.adapters.outbound.prompts import persona, persona_voice

    out: dict[str, Any] = dict(prompts.prompt_texts())
    # A persona is prompt text too: its rules are appended to the reply prompt, and its voice
    # bank is what the per-turn hand is drawn from.
    for key, rules in persona.PERSONAS.items():
        out[f"persona/{key}"] = {
            "rules": rules.get("rules"), "off_the_rails": persona_voice.OFF_THE_RAILS.get(key),
            "common": persona.COMMON, "bank": persona_voice.BANK.get(key),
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
