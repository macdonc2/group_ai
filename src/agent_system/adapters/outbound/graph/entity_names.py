"""Deciding when two names are the same person or pet, before anything is written.

The graph used to match on the exact lower-case name within one type, so a pet was saved
again as a person, and again as a pet under a nickname or another spelling. These functions
are pure; the adapter and the three places that save extracted entities use them.

Known limit: a person who shares a name with one of the user's pets is not saved as a person.
"""

import re
from collections.abc import Iterable
from typing import Any

MAX_ALIAS_WORDS = 3
_POSSESSIVE = re.compile(r"['’]s\b", re.I)
_NOT_ALNUM = re.compile(r"[^a-z0-9]+")
_NOT_A_NAME = frozenset({
    "he", "him", "his", "she", "her", "hers", "it", "its", "they", "them", "their", "theirs",
    "dog", "dogs", "cat", "cats", "pet", "pets", "puppy", "kitten", "bird", "fish", "animal",
    "friend", "wife", "husband", "partner", "mom", "dad", "mother", "father", "brother", "sister",
    "son", "daughter", "boss", "coworker", "neighbor", "neighbour", "companion", "one", "the", "my",
})


def name_key(name: str | None) -> str:
    """`name` reduced to what makes it the same name: case, spaces, punctuation and a possessive removed."""
    return _NOT_ALNUM.sub("", _POSSESSIVE.sub("", str(name or "").lower()))


def clean_aliases(name: str, aliases: Iterable[str] | None) -> list[str]:
    """The aliases that are other names for `name`: capitalised, short, not a pronoun or a
    description ("her", "one of the two dogs"), and not `name` again in another spelling."""
    own = name_key(name)
    kept: list[str] = []
    seen = {own}
    for alias in aliases or []:
        text = " ".join(str(alias or "").split())
        words = text.split()
        key = name_key(text)
        if not key or key in seen or not words or len(words) > MAX_ALIAS_WORDS or not text[0].isupper():
            continue
        if any(name_key(word) in _NOT_A_NAME for word in words):
            continue
        seen.add(key)
        kept.append(text)
    return kept


def _keys(name: str, aliases: Iterable[str] | None) -> set[str]:
    return {name_key(name)} | {name_key(a) for a in clean_aliases(name, aliases)}


def match_existing(name: str, aliases: Iterable[str] | None, existing: Iterable[dict[str, Any]]) -> dict[str, Any] | None:
    """The entry in `existing` ({"name", "aliases", ...}) that `name` is another name for, or None.

    A match on the name itself wins over a match through an alias; ties go to the entry
    mentioned most.
    """
    key = name_key(name)
    if not key:
        return None
    incoming = _keys(name, aliases)
    best: tuple[int, int, dict[str, Any]] | None = None
    for entry in existing:
        entry_name = str(entry.get("name") or "")
        entry_keys = _keys(entry_name, entry.get("aliases"))
        if name_key(entry_name) == key:
            rank = 3
        elif key in entry_keys:
            rank = 2
        elif incoming & entry_keys:
            rank = 1
        else:
            continue
        score = (rank, int(entry.get("mention_count") or 0))
        if best is None or score > best[:2]:
            best = (*score, entry)
    return best[2] if best else None


def merged_aliases(kept_name: str, existing_aliases: Iterable[str] | None, name: str, aliases: Iterable[str] | None) -> list[str]:
    """Aliases for the kept entry after `name` (with its `aliases`) was recognised as the same one."""
    return clean_aliases(kept_name, [*(existing_aliases or []), name, *(aliases or [])])


def people_not_pets(persons: Iterable[Any], pets: Iterable[Any]) -> list[Any]:
    """`persons` without those the same extraction also returned as a pet (by name or alias)."""
    pet_entries = [{"name": getattr(p, "name", ""), "aliases": getattr(p, "aliases", None)} for p in pets]
    return [p for p in persons
            if match_existing(getattr(p, "name", ""), getattr(p, "aliases", None), pet_entries) is None]
