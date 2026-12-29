"""Every prompt in the app, in one place.

One module per feature (`loop`, `fsm`, `memory`, `journal`, `recipes`, `news`, `graph`,
`groups`, `chat`, `research`) holds that feature's prompt text as plain constants. Agents import their
text from here; nothing in this package builds an agent, calls a model or reads a setting.
`persona.py` and `persona_voice.py` hold the personas.

The list of prompts is this package itself: `prompt_texts()` returns every upper-case string
or dict constant of every feature module, under `feature/name`. That list is what
`llm/prompt_contracts.py` fingerprints, so a prompt added here is versioned without being
registered anywhere, and a prompt cannot be left out by forgetting to list it. A unit test
fails if prompt text is defined outside this package under a prompt-like name.

Rules for this package:
- text only: constants, no functions, no imports from the rest of the app;
- a value known only when an agent is built is a named `{placeholder}` filled with `str.format`;
- text assembled per turn (dates, notes, history) is not a prompt constant and stays with the agent.
"""

from __future__ import annotations

import importlib
import pkgutil
from typing import Any

_NOT_FEATURES = ("persona", "persona_voice")   # fingerprinted per persona, see prompt_contracts


def feature_modules() -> list[str]:
    return sorted(info.name for info in pkgutil.iter_modules(__path__) if info.name not in _NOT_FEATURES)


def prompt_texts() -> dict[str, Any]:
    """`feature/name` -> the fixed text, for every prompt constant in the package."""
    out: dict[str, Any] = {}
    for feature in feature_modules():
        module = importlib.import_module(f"{__name__}.{feature}")
        for attr, value in vars(module).items():
            if attr.isupper() and not attr.startswith("_") and isinstance(value, (str, dict)):
                out[f"{feature}/{attr.lower()}"] = value
    return out
