#!/usr/bin/env python3
"""Check, or accept, changes to what the model is told about each tool.

A tool's description and argument schema are prompt text. The unit tests cannot tell whether
a rewording made the agent better or worse, only that it happened. So the digests of every
tool's wording are committed in a snapshot, and a change fails the unit tests until someone
accepts it here.

    python scripts/tool_contracts.py            list the tools whose wording differs from the snapshot
    python scripts/tool_contracts.py --update   accept the current wording as the new snapshot

Before `--update`: run the gate suites on both engines (`incidents`, `injection`), or put the
`run-evals` label on the pull request, and the suite that covers the tool you changed
(`tool_selection` for most; `retry_safety` for `add_to_calendar`). Those cost money, which is
why this check does not run them for you. See docs/ci.md.
"""

from __future__ import annotations

import argparse
import os
import sys

os.environ.setdefault("OPENAI_API_KEY", "sk-test")  # importing the agents needs a key to be set; none is used

from agent_system.adapters.outbound.llm import tool_contracts  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--update", action="store_true", help="accept the current wording as the snapshot")
    args = parser.parse_args()
    diff = tool_contracts.changed(tool_contracts.load_snapshot(), tool_contracts.contracts())
    for kind, names in diff.items():
        for name in names:
            print(f"{kind}: {name}")
    if args.update:
        tool_contracts.write_snapshot()
        print(f"Snapshot written: {len(tool_contracts.contracts())} tools.")
        return 0
    if any(diff.values()):
        print("\nTool wording differs from the snapshot. Run the eval suites that cover these tools, then "
              "`python scripts/tool_contracts.py --update` and commit the snapshot.")
        return 1
    print("Tool wording matches the snapshot.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
