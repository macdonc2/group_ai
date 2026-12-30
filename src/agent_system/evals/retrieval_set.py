"""A retrieval test set: a made-up corpus, and questions tied to the ids of the items that answer them.

Measuring retrieval apart from the answer needs three things the chat suites do not have: enough
stored items that the right one has competition, an id on every item so a hit is a fact and not
a substring match, and questions that say which items answer them. A set lives in one YAML file
under `evals/retrieval_sets/`. This module reads it, refuses one that is malformed, reports on
its wording, and seeds it into the real index.

Three kinds of question:

- `plain`: one item answers it, asked in the person's own words.
- `hard`: one item answers it, and the set names look-alike items that share its vocabulary
  and do not answer it. These are the cases where a search that matches on topic goes wrong.
- `multi`: the answer needs every gold item, so finding one of two is half a result.

A set may hold a second user's items. They go in the same index and must never come back for
the first user's question; `crowds` on such an item names the item of the asker's it was
written to sit beside.

Nothing here calls a model. `seed_corpus` embeds the items, which is the only cost of using a
set: a few hundred short messages, well under a cent.
"""

from __future__ import annotations

import re
import uuid
from collections import Counter
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Literal

import yaml
from pydantic import BaseModel, Field, model_validator

SETS_DIR = Path(__file__).parent / "retrieval_sets"

Kind = Literal["plain", "hard", "multi"]
Status = Literal["draft", "kept", "dropped"]

MIN_QUERIES = 60        # fewer and the rates by kind are too wide to read
MIN_HARD_SHARE = 1 / 3  # hard questions are where retrieval fails; a set without them flatters
MIN_LOOKALIKES = 2
COPIED_SHARE = 0.8      # at or above this share of a question's words in its gold item, it is a copy

_STOPWORDS = frozenset({
    "a", "about", "am", "an", "and", "any", "are", "around", "as", "at", "be", "been", "by", "did", "do",
    "does", "doing", "for", "from", "get", "got", "had", "has", "have", "he", "her", "him", "his", "how",
    "i", "in", "into", "is", "it", "its", "me", "my", "now", "of", "on", "one", "or", "our", "out", "she",
    "so", "some", "than", "that", "the", "their", "them", "then", "there", "these", "they", "this", "to",
    "up", "us", "was", "we", "were", "what", "when", "where", "which", "while", "who", "whom", "why",
    "will", "with", "would", "you", "your",
})


def content_words(text: str) -> set[str]:
    """The words that carry a sentence's subject: lower case, no stopwords, a plural s dropped."""
    words = re.findall(r"[a-z0-9]+", text.lower().replace("'s", ""))
    return {w[:-1] if len(w) > 3 and w.endswith("s") and not w.endswith("ss") else w
            for w in words if w not in _STOPWORDS and len(w) > 1}


def copied_share(question: str, item: str) -> float:
    """The share of a question's content words that also appear in an item. A question that
    repeats its answer's wording tests string matching, not retrieval."""
    asked = content_words(question)
    return len(asked & content_words(item)) / len(asked) if asked else 0.0


class Item(BaseModel, extra="forbid"):
    """One stored message: the unit the memory search returns."""

    id: str
    text: str = Field(min_length=1)
    role: Literal["user", "assistant"] = "user"
    days_ago: int = Field(default=30, ge=0)
    crowds: str | None = None  # the asker's item this one was written to sit beside


class SetUser(BaseModel, extra="forbid"):
    label: str = ""
    items: list[Item]


class Query(BaseModel, extra="forbid"):
    id: str
    kind: Kind
    text: str = Field(min_length=1)
    gold: list[str] = Field(min_length=1)
    lookalikes: list[str] = Field(default_factory=list)
    status: Status = "draft"                                  # the reader's ruling
    realism: int | None = Field(default=None, ge=1, le=5)     # the reader's rating, 1 to 5
    note: str = ""


class RetrievalSet(BaseModel, extra="forbid"):
    name: str
    version: int = 1
    description: str = ""
    users: dict[str, SetUser]
    queries: list[Query]

    # -- lookups ----------------------------------------------------------
    @property
    def asker(self) -> str:
        """The user every question belongs to: the first one in the file."""
        return next(iter(self.users))

    def items_of(self, user: str) -> dict[str, Item]:
        return {item.id: item for item in self.users[user].items}

    @property
    def active(self) -> list[Query]:
        """The questions a run uses: everything the reader has not dropped."""
        return [q for q in self.queries if q.status != "dropped"]

    # -- structure --------------------------------------------------------
    @model_validator(mode="after")
    def _well_formed(self) -> RetrievalSet:
        if not self.users:
            raise ValueError("a set needs at least one user")
        problems: list[str] = []
        all_ids = [item.id for user in self.users.values() for item in user.items]
        problems += [f"item id {i} is used {n} times" for i, n in Counter(all_ids).items() if n > 1]
        texts = Counter(item.text.strip().lower() for user in self.users.values() for item in user.items)
        problems += [f"two items have the same text: {t[:50]!r}" for t, n in texts.items() if n > 1]
        problems += [f"question id {i} is used {n} times" for i, n in Counter(q.id for q in self.queries).items() if n > 1]

        own = self.items_of(self.asker)
        for name, user in self.users.items():
            for item in user.items:
                if item.crowds is None:
                    continue
                if name == self.asker:
                    problems.append(f"{item.id}: `crowds` is for another user's items")
                elif item.crowds not in own:
                    problems.append(f"{item.id}: crowds {item.crowds}, which is not one of {self.asker}'s items")

        for q in self.queries:
            for ref in [*q.gold, *q.lookalikes]:
                if ref not in own:
                    problems.append(f"{q.id}: {ref} is not one of {self.asker}'s items")
            if len(set(q.gold)) != len(q.gold):
                problems.append(f"{q.id}: a gold item is listed twice")
            if set(q.gold) & set(q.lookalikes):
                problems.append(f"{q.id}: an item is both gold and a look-alike")
            if q.kind == "multi" and len(q.gold) < 2:
                problems.append(f"{q.id}: a several-item question needs at least two gold items")
            if q.kind != "multi" and len(q.gold) != 1:
                problems.append(f"{q.id}: a {q.kind} question has exactly one gold item")
            if q.kind == "hard" and len(q.lookalikes) < MIN_LOOKALIKES:
                problems.append(f"{q.id}: a hard question names at least {MIN_LOOKALIKES} look-alikes")
            if q.kind != "hard" and q.lookalikes:
                problems.append(f"{q.id}: only a hard question names look-alikes")
        if problems:
            raise ValueError("; ".join(problems[:20]))
        return self

    # -- the report -------------------------------------------------------
    def report(self) -> dict[str, Any]:
        """Counts, whether the set is big enough to use, and the wording problems a reader
        should look at. `ready` is about size and shape only; reading the questions is a
        person's job and shows up as `unread`."""
        own = self.items_of(self.asker)
        active = self.active
        kinds = Counter(q.kind for q in active)
        copies = [{"query": q.id, "item": gold, "share": round(copied_share(q.text, own[gold].text), 2)}
                  for q in active for gold in q.gold if copied_share(q.text, own[gold].text) >= COPIED_SHARE]
        unlike = [{"query": q.id, "lookalike": ref}
                  for q in active if q.kind == "hard" for ref in q.lookalikes
                  if not content_words(own[ref].text) & content_words(" ".join(own[g].text for g in q.gold))]
        gold_use = Counter(g for q in active for g in q.gold)
        shortfalls = []
        if len(active) < MIN_QUERIES:
            shortfalls.append(f"{len(active)} questions; {MIN_QUERIES} needed")
        if active and kinds["hard"] / len(active) < MIN_HARD_SHARE:
            shortfalls.append(f"{kinds['hard']} of {len(active)} questions are hard; a third needed")
        return {
            "name": self.name, "version": self.version,
            "items": {name: len(user.items) for name, user in self.users.items()},
            "crowding_items": sum(1 for name, user in self.users.items() if name != self.asker
                                  for item in user.items if item.crowds),
            "queries": len(active), "by_kind": {k: kinds.get(k, 0) for k in ("plain", "hard", "multi")},
            "dropped": len(self.queries) - len(active),
            "unread": sum(1 for q in active if q.status == "draft"),
            "rated": sum(1 for q in self.queries if q.realism is not None),
            "gold_items": len(gold_use),
            "gold_items_reused": sorted(g for g, n in gold_use.items() if n > 1),
            "copied_wording": copies,
            "lookalikes_sharing_no_words": unlike,
            "shortfalls": shortfalls,
            "ready": not shortfalls,
        }

    def reading_sheet(self) -> str:
        """Every question with the text of its gold items and look-alikes, for the reader who
        rules on each one."""
        own = self.items_of(self.asker)
        lines: list[str] = []
        for q in self.queries:
            rating = f" realism {q.realism}" if q.realism is not None else ""
            lines.append(f"{q.id} [{q.kind}] ({q.status}{rating}) {q.text}")
            lines += [f"    answer    {g}: {own[g].text}" for g in q.gold]
            lines += [f"    look-alike {ref}: {own[ref].text}" for ref in q.lookalikes]
            lines.append("")
        return "\n".join(lines)


def available_sets() -> list[str]:
    return sorted(p.stem for p in SETS_DIR.glob("*.yaml"))


def load_retrieval_set(name: str = "memory") -> RetrievalSet:
    path = SETS_DIR / f"{name}.yaml"
    if not path.exists():
        raise FileNotFoundError(f"no retrieval set named {name!r}; there is: {', '.join(available_sets()) or 'none'}")
    return RetrievalSet.model_validate(yaml.safe_load(path.read_text()))


async def seed_corpus(rset: RetrievalSet, kg: Any, embedder: Any, user_ids: dict[str, Any],
                      *, now: datetime | None = None, batch: int = 100) -> dict[str, str]:
    """Store every item in the real index, each user's under the id given for them, and return
    `set item id -> stored node id`. A run scores by that map, so a hit is the right node and
    not a string that happens to match.

    `user_ids` must name every user in the set. Removing the items afterwards is the caller's
    job, the same way the chat suites tear their users down.
    """
    missing = set(rset.users) - set(user_ids)
    if missing:
        raise ValueError(f"no user id given for: {', '.join(sorted(missing))}")
    now = now or datetime.utcnow()
    stored: dict[str, str] = {}
    for name, user in rset.users.items():
        conversation_id = str(uuid.uuid4())
        for start in range(0, len(user.items), batch):
            chunk = user.items[start:start + batch]
            vectors = await embedder.embed_batch([item.text for item in chunk])
            for item, vec in zip(chunk, vectors, strict=True):
                node_id = await kg.store_message_embedding(
                    user_id=user_ids[name], conversation_id=conversation_id, message_id=str(uuid.uuid4()),
                    content=item.text, role=item.role, embedding=vec.embedding,
                    metadata={"seeded": True, "retrieval_set": rset.name, "item": item.id},
                )
                stored[item.id] = node_id
                await _set_created_at(kg, node_id, now - timedelta(days=item.days_ago))
    return stored


async def _set_created_at(kg: Any, node_id: str, when: datetime) -> None:
    async with kg.driver.session(database=kg._database) as session:
        await session.run("MATCH (m:MessageEmbedding {id: $id}) SET m.created_at = $ts", id=node_id, ts=when.isoformat())
