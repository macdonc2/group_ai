#!/usr/bin/env python3
"""Check, or accept, changes to the wording of the system prompts.

A system prompt, and a persona's rules and voice bank, decide what an agent does. The unit tests cannot tell whether
a rewording made the agent better or worse, only that it happened. So the digests of every
prompt are committed in a snapshot, and a change fails the unit tests until someone
accepts it here.

    python scripts/prompt_contracts.py            list the prompts whose wording differs from the snapshot
    python scripts/prompt_contracts.py --update   accept the current wording as the new snapshot

Before `--update`: run the gate suites on both engines (`incidents`, `injection`), or put the
`run-evals` label on the pull request, and the suite that covers the feature whose prompt you
changed. Those cost money, which is why this check does not run them for you. See docs/ci.md.
"""

from __future__ import annotations

import argparse
import os
import sys

os.environ.setdefault("OPENAI_API_KEY", "sk-test")  # importing the agents needs a key to be set; none is used

from agent_system.adapters.outbound.llm import prompt_contracts  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--update", action="store_true", help="accept the current wording as the snapshot")
    args = parser.parse_args()
    diff = prompt_contracts.changed(prompt_contracts.load_snapshot(), prompt_contracts.contracts())
    for kind, names in diff.items():
        for name in names:
            print(f"{kind}: {name}")
    if args.update:
        prompt_contracts.write_snapshot()
        print(f"Snapshot written: {len(prompt_contracts.contracts())} prompts.")
        return 0
    if any(diff.values()):
        print("\nPrompt wording differs from the snapshot. Run the eval suites that cover these prompts, then "
              "`python scripts/prompt_contracts.py --update` and commit the snapshot.")
        return 1
    print("Prompt wording matches the snapshot.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
