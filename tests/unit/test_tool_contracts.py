"""What the model is told about each tool is fingerprinted, and a change has to be accepted on purpose."""

import pytest

from agent_system.adapters.outbound.llm import tool_contracts

pytestmark = pytest.mark.unit


def test_every_tool_of_both_engines_has_a_digest():
    current = tool_contracts.contracts()
    assert "loop/add_to_calendar" in current
    assert "fsm/add_to_calendar" in current
    assert "fsm/intent.suggested_tool" in current      # the state machine's tool list lives in this field
    assert all(len(d) == 12 for d in current.values())
    assert len(tool_contracts.digest()) == 12


def test_changed_names_reworded_added_and_removed_tools():
    before = {"loop/a": "1", "loop/b": "2", "loop/gone": "3"}
    after = {"loop/a": "1", "loop/b": "changed", "loop/new": "4"}
    assert tool_contracts.changed(before, after) == {"reworded": ["loop/b"], "added": ["loop/new"], "removed": ["loop/gone"]}
    assert tool_contracts.changed(None, None) == {"reworded": [], "added": [], "removed": []}


def test_tool_wording_matches_the_committed_snapshot():
    """Fails when a tool's description or argument schema changed.

    That is prompt text: no test here can say whether the agent got better or worse. Run the
    eval suites that cover the tool (docs/ci.md, "Tool wording"), then accept the change with
    `python scripts/tool_contracts.py --update` and commit the snapshot with it.
    """
    diff = tool_contracts.changed(tool_contracts.load_snapshot(), tool_contracts.contracts())
    assert not any(diff.values()), (
        f"Tool wording differs from the snapshot: {diff}. Run the eval suites that cover these tools, "
        "then `python scripts/tool_contracts.py --update`."
    )
