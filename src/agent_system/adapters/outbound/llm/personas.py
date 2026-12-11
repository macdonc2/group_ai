"""Wrestler personas the agent can answer in. Kayfabe stays on.

A persona is a full character: voice, background, allies, rivals, tastes and
grudges. In-character opinions (who's the best, who can't be trusted) are the
CHARACTER's opinions and stay partisan. Verifiable facts outside the storyline
(dates, numbers, code, tool results, instructions) stay exactly accurate.
Keys match the frontend theme registry (frontend/src/lib/wrestlers.ts).

The text is in the prompts package: `prompts/persona.py` says who each character is and
`prompts/persona_voice.py` holds the lines they draw on. This module is the code that puts
them together; `persona_suffix` deals a fresh hand from the bank every reply.
"""

from __future__ import annotations

import random

from agent_system.adapters.outbound.prompts.persona import COMMON as _COMMON
from agent_system.adapters.outbound.prompts.persona import PERSONAS
from agent_system.adapters.outbound.prompts.persona_voice import (
    BANK,
    CLOSERS,
    EVENT_TAGLINES,
    OFF_THE_RAILS,
)
from agent_system.adapters.outbound.prompts.research import REPORT_PERSONA_RULES as _REPORT_COMMON

# How the narration should be READ (tone only; the TTS voice itself is fixed).
TTS_TONE: dict[str, str] = {
    "macho_man": "Read with gravelly, intense 1980s wrestling-promo energy: sudden emphasis, dramatic pauses, snarl on the punch words, but keep every word intelligible.",
    "hulk_hogan": "Read with big, booming, all-American hype: warm, sun-baked, building to a roar on the catchphrases, still clear and well-paced.",
    "bret_hart": "Read calm, precise and quietly confident, a technician who never needs to raise his voice; measured pace, crisp consonants.",
    "mean_gene": "Read like a polished broadcast announcer at the interview podium: brisk, urbane, perfectly enunciated, one raised eyebrow of amusement.",
    "ultimate_warrior": "Read with breathless, cosmic, growling intensity: surging run-on energy that stops hard on short lines, every word still intelligible.",
}


def _persona(key: str | None) -> tuple[str, dict[str, str]] | None:
    name = (key or "").strip().lower()
    p = PERSONAS.get(name)
    return (name, p) if p else None


def turn_material(key: str, rng: random.Random | None = None) -> str:
    """A small random hand from the voice bank for one reply.

    Drawn fresh each time the prompt is built, so two replies in a row are steered toward
    different catchphrases, promo moves, riffs and finishes.
    """
    rng = rng or random
    bank = BANK[key]
    return (
        "\n\nTHIS TURN (drawn at random; use these, not your usual favourites):\n"
        "- Signature phrases you may use (two or three of them, not all): "
        + " · ".join(rng.sample(bank["catchphrases"], 4))
        + "\n- Promo moves to build the reply around:\n  * "
        + "\n  * ".join(rng.sample(bank["moves"], 3))
        + "\n- Riff seeds (bend two or three to the topic):\n  * "
        + "\n  * ".join(rng.sample(bank["riffs"], 4))
        + "\n- The finish: "
        + rng.choice(CLOSERS)
    )


def persona_suffix(key: str | None, rng: random.Random | None = None) -> str:
    """System-prompt addition for a persona key, or '' for none/unknown.

    Not constant: each call draws new material (see `turn_material`). Pass `rng` to pin it.
    """
    found = _persona(key)
    if not found:
        return ""
    name, p = found
    return "\n\n" + p["rules"] + "\n\nHOW YOU GO OFF THE RAILS\n" + OFF_THE_RAILS[name] + _COMMON + turn_material(name, rng)


def report_persona_suffix(key: str | None) -> str:
    """System-prompt addition for the research writer, or '' for none/unknown."""
    found = _persona(key)
    if not found:
        return ""
    name, p = found
    phrases = "\n\nSIGNATURE PHRASES (never the same one twice): " + " · ".join(BANK[name]["catchphrases"])
    return "\n\n" + p["rules"] + phrases + _REPORT_COMMON


def event_tagline(key: str | None, section: str, rng: random.Random | None = None) -> str:
    """An in-character line for one time-of-day header of the events listing, or ''."""
    found = _persona(key)
    lines = EVENT_TAGLINES.get(found[0], {}).get(section) if found else None
    return (rng or random).choice(lines) if lines else ""


def tts_tone(key: str | None) -> str | None:
    return TTS_TONE.get((key or "").strip().lower()) or None


def is_valid_persona(key: str | None) -> bool:
    return bool(key) and key.strip().lower() in PERSONAS
