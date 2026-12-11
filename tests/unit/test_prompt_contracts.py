"""System prompts live in one package and are fingerprinted, so a rewording is a deliberate, reviewed step."""

import ast
import re
from pathlib import Path

import pytest

import agent_system
from agent_system.adapters.outbound import prompts
from agent_system.adapters.outbound.llm import prompt_contracts

pytestmark = pytest.mark.unit

ROOT = Path(agent_system.__file__).parent
_PROMPT_NAME = re.compile(r"^_?[A-Z][A-Z_]*(PROMPT|INSTRUCTIONS)[A-Z_]*$")
# The eval judge's prompt is scoring, not the app; it is fingerprinted with the rulebook.
_ELSEWHERE_ON_PURPOSE = {("evals/judges.py", "JUDGE_SYSTEM_PROMPT")}


def test_every_prompt_and_persona_has_a_digest():
    current = prompt_contracts.contracts()
    assert set(prompts.prompt_texts()) <= set(current)
    assert {"loop/chat", "fsm/coordinator", "memory/extraction", "research/report"} <= set(current)
    assert any(name.startswith("persona/") for name in current)
    assert all(len(d) == 12 for d in current.values())
    assert len(prompt_contracts.digest()) == 12


def test_a_reworded_prompt_gets_a_different_digest(monkeypatch):
    from agent_system.adapters.outbound.prompts import chat

    before = prompt_contracts.contracts()["chat/title"]
    monkeypatch.setattr(chat, "TITLE", chat.TITLE + " Be brief.")
    prompt_contracts.contracts.cache_clear()
    try:
        after = prompt_contracts.contracts()
        assert after["chat/title"] != before
        assert prompt_contracts.changed({"chat/title": before}, {"chat/title": after["chat/title"]})["reworded"] == ["chat/title"]
    finally:
        prompt_contracts.contracts.cache_clear()


def test_a_prompt_added_to_the_package_is_fingerprinted_without_being_listed(monkeypatch):
    from agent_system.adapters.outbound.prompts import chat

    monkeypatch.setattr(chat, "NEW_HELPER", "You are new.", raising=False)
    monkeypatch.setattr(chat, "_private", "not a prompt", raising=False)
    monkeypatch.setattr(chat, "A_LIST", ["not", "a", "prompt"], raising=False)
    texts = prompts.prompt_texts()
    assert texts["chat/new_helper"] == "You are new."
    assert "chat/_private" not in texts
    assert "chat/a_list" not in texts


def _prompt_like_assignments(root: Path) -> set[tuple[str, str]]:
    """(file, name) of every module-level string constant with a prompt-like name outside the package."""
    found = set()
    for path in root.rglob("*.py"):
        relative = path.relative_to(root).as_posix()
        if relative.startswith("adapters/outbound/prompts/"):
            continue
        for node in ast.parse(path.read_text(encoding="utf-8")).body:
            targets = node.targets if isinstance(node, ast.Assign) else [node.target] if isinstance(node, ast.AnnAssign) else []
            for target in targets:
                if isinstance(target, ast.Name) and _PROMPT_NAME.match(target.id):
                    found.add((relative, target.id))
    return found


def test_no_prompt_text_is_defined_outside_the_prompts_package(tmp_path):
    """Agents import their text from `adapters/outbound/prompts`; they do not define it."""
    stray = _prompt_like_assignments(ROOT) - _ELSEWHERE_ON_PURPOSE
    assert not stray, f"Move these into adapters/outbound/prompts: {sorted(stray)}"

    (tmp_path / "agent.py").write_text('from x import A as INSTRUCTIONS\nNEW_AGENT_PROMPT = "You are new."\n')
    assert _prompt_like_assignments(tmp_path) == {("agent.py", "NEW_AGENT_PROMPT")}   # an import is fine; a definition is caught


def test_the_prompts_package_holds_text_only():
    """No functions, classes or imports from the rest of the app in a feature module."""
    for feature in [*prompts.feature_modules(), "persona", "persona_voice"]:
        tree = ast.parse((ROOT / "adapters/outbound/prompts" / f"{feature}.py").read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            assert not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)), (feature, node.lineno)
            if isinstance(node, ast.ImportFrom):
                assert node.module == "__future__", (feature, node.module)
            assert not isinstance(node, ast.Import), (feature, node.lineno)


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
