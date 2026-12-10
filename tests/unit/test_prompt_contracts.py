"""System prompts are fingerprinted so a rewording is a deliberate, reviewed step."""

import importlib
import pkgutil
import re

import pytest

from agent_system.adapters.outbound.llm import prompt_contracts

pytestmark = pytest.mark.unit

_PROMPT_NAME = re.compile(r"^[A-Z][A-Z_]*(PROMPT|INSTRUCTIONS)[A-Z_]*$")


def test_every_prompt_and_persona_has_a_digest():
    current = prompt_contracts.contracts()
    assert set(prompt_contracts.PROMPTS) <= set(current)
    assert any(name.startswith("persona/") for name in current)
    assert all(len(d) == 12 for d in current.values())
    assert len(prompt_contracts.digest()) == 12


def test_a_reworded_prompt_gets_a_different_digest(monkeypatch):
    from agent_system.adapters.outbound.llm import title_generator

    before = prompt_contracts.contracts()["chat/title"]
    monkeypatch.setattr(title_generator, "TITLE_SYSTEM_PROMPT", title_generator.TITLE_SYSTEM_PROMPT + " Be brief.")
    prompt_contracts.contracts.cache_clear()
    try:
        after = prompt_contracts.contracts()
        assert after["chat/title"] != before
        assert prompt_contracts.changed({"chat/title": before}, {"chat/title": after["chat/title"]})["reworded"] == ["chat/title"]
    finally:
        prompt_contracts.contracts.cache_clear()


def _prompt_constants() -> set[tuple[str, str]]:
    """(module, name) of every module-level prompt constant, where it is defined."""
    listed_text = {v for m, a in prompt_contracts.PROMPTS.values()
                   if isinstance(v := getattr(importlib.import_module(m), a), str)}
    found = set()
    for package in ("agent_system.adapters.outbound.llm", "agent_system.adapters.outbound.research",
                    "agent_system.adapters.outbound.fsm"):
        for info in pkgutil.iter_modules(importlib.import_module(package).__path__):
            module = importlib.import_module(f"{package}.{info.name}")
            for attr, value in vars(module).items():
                if not (_PROMPT_NAME.match(attr) and isinstance(value, str)):
                    continue
                # a listed prompt imported into another module is the same prompt, not a new one
                if (module.__name__, attr) in prompt_contracts.PROMPTS.values() or value not in listed_text:
                    found.add((module.__name__, attr))
    return found


def test_no_prompt_constant_is_left_out_of_the_list(monkeypatch):
    """A module that defines `SOMETHING_PROMPT` or `INSTRUCTIONS` must list it in PROMPTS."""
    listed = set(prompt_contracts.PROMPTS.values())
    missing = _prompt_constants() - listed
    assert not missing, f"Prompt constants not in prompt_contracts.PROMPTS: {sorted(missing)}"

    from agent_system.adapters.outbound.llm import title_generator

    monkeypatch.setattr(title_generator, "NEW_AGENT_PROMPT", "You are new.", raising=False)
    assert (title_generator.__name__, "NEW_AGENT_PROMPT") in _prompt_constants() - listed   # the check does catch one


def test_prompt_wording_matches_the_committed_snapshot():
    """Fails when a system prompt or a persona changed.

    No test here can say whether the agent got better or worse. Run the eval suites that cover
    the feature (docs/ci.md, "Prompt wording"), then accept the change with
    `python scripts/prompt_contracts.py --update` and commit the snapshot with it.
    """
    diff = prompt_contracts.changed(prompt_contracts.load_snapshot(), prompt_contracts.contracts())
    assert not any(diff.values()), (
        f"Prompt wording differs from the snapshot: {diff}. Run the eval suites that cover these prompts, "
        "then `python scripts/prompt_contracts.py --update`."
    )
