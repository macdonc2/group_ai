"""What a tool fetched, as ranked items for the turn's trace.

Every path that puts fetched text in front of the model records it the same way: one item per
thing that came back, in the order it came back, with `used_in_prompt` saying whether the model
was shown it. A reviewer can then tell "it was never fetched" from "it was fetched and ignored",
and a retrieval measure can be computed from real turns.

The trace adds each item's `rank` and keeps at most 25 items of 600 characters each, so these
functions pass content through unclipped.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from typing import Any

_PROBE = 40  # characters of an item looked for in what the model was shown


def _norm(text: Any) -> str:
    return re.sub(r"\s+", " ", str(text or "")).strip().casefold()


def shown_in(shown: Any, content: Any) -> bool:
    """Whether the start of `content` appears in the text the model was shown. Spacing and case
    are ignored. A tool prints the items it shows, so this is how a cut-off list (8 of 10
    shown, or a result clipped for length) is told apart from the full one."""
    probe = _norm(content)[:_PROBE]
    return bool(probe) and probe in _norm(shown)


def recall_hits(data: Any, shown: str | None = None) -> list[dict[str, Any]]:
    """A recall tool's data as items: stored facts first, then matching messages, then graph
    entries, which is the order the tool prints them in."""
    hits: list[dict[str, Any]] = []
    if isinstance(data, list):
        hits = [{"type": "message", "id": m.get("id"), "role": m.get("role"), "content": m.get("content"),
                 "created_at": str(m.get("created_at"))} for m in data if isinstance(m, dict)]
    elif isinstance(data, dict):
        for fact in data.get("structured_profile") or []:
            hits.append({"type": "profile", "content": fact})
        for key in ("people", "pets"):
            for fact in data.get(key) or []:
                hits.append({"type": "pet" if key == "pets" else "person",
                             "content": fact if isinstance(fact, str) else str(fact)})
        for m in data.get("semantic_matches") or []:
            hits.append({"type": "semantic", "id": m.get("id"), "score": m.get("score"), "role": m.get("role"),
                         "content": m.get("content")})
        for k in data.get("from_knowledge_graph") or []:
            hits.append({"type": f"kg:{k.get('type')}", "content": k.get("label")})
    if shown is not None:
        for hit in hits:
            hit["used_in_prompt"] = shown_in(shown, hit.get("content"))
    return hits


def web_result_hits(items: Any, passages: Iterable[Any]) -> list[dict[str, Any]]:
    """Search results in the engine's order. One reached the model only if it became a passage:
    a result with a bad address, or past the size budget, did not."""
    by_url = {str(getattr(p, "source_ref", "") or "").strip(): p for p in passages}
    hits = []
    for item in items if isinstance(items, list) else []:
        if not isinstance(item, dict):
            continue
        url = str(item.get("url") or "").strip()
        passage = by_url.get(url)
        hits.append({
            "type": "web", "id": getattr(passage, "id", None), "name": item.get("title"), "url": url,
            "content": getattr(passage, "text", None) or item.get("snippet") or "",
            "page_read": bool(item.get("page_text")), "truncated": bool(getattr(passage, "truncated", False)),
            "used_in_prompt": passage is not None,
        })
    return hits


def web_page_hits(url: Any, passage: Any) -> list[dict[str, Any]]:
    """The one page read_webpage fetched."""
    return [{"type": "web_page", "id": getattr(passage, "id", None), "url": str(url or ""),
             "content": getattr(passage, "text", "") or "", "truncated": bool(getattr(passage, "truncated", False)),
             "used_in_prompt": passage is not None}]


def doc_hits(sections: Any, shown: int | None = None) -> list[dict[str, Any]]:
    """Sections of the app's own documentation, best match first."""
    rows = [s for s in (sections if isinstance(sections, list) else []) if isinstance(s, dict)]
    return [{"type": "doc", "name": s.get("title"), "score": s.get("score"), "content": s.get("content"),
             "used_in_prompt": shown is None or i < shown} for i, s in enumerate(rows)]


def journal_hits(rows: Any, shown: str) -> list[dict[str, Any]]:
    """Journal entries, newest first. A long result is clipped, so the last entries may not
    have reached the model."""
    return [{"type": "journal", "id": r.get("id"), "name": f"{r.get('date', '')} {r.get('time', '')}".strip(),
             "content": r.get("body"), "used_in_prompt": shown_in(shown, r.get("body"))}
            for r in (rows if isinstance(rows, list) else []) if isinstance(r, dict)]


def recipe_hits(recipes: Iterable[tuple[Any, Any]], shown: int) -> list[dict[str, Any]]:
    """Cookbook recipes, best match first: `(library id, recipe)` pairs, the first `shown` of
    which were listed for the model."""
    return [{"type": "recipe", "id": str(library_id) if library_id is not None else None,
             "name": getattr(recipe, "title", ""),
             "content": ", ".join(str(getattr(i, "name", i)) for i in getattr(recipe, "ingredients", []) or []),
             "used_in_prompt": i < shown}
            for i, (library_id, recipe) in enumerate(recipes)]


_LABEL_KEYS = ("name", "title", "value", "label")
_SKIP_KEYS = frozenset({"id", "user_id", "url", "embedding", "sort_dt"})


def record_hits(rows: Any, shown: str | None = None, kind: str = "record") -> list[dict[str, Any]]:
    """Stored records a tool listed (people, pets, places, preferences, calendar and public
    events): dicts with a name or title and a few plain fields, in the order the tool returned
    them. One was shown if its name is in the text the model got, which a long list may cut."""
    hits = []
    for row in rows if isinstance(rows, list) else []:
        if not isinstance(row, dict):
            continue
        label = next((str(row[k]) for k in _LABEL_KEYS if row.get(k)), "")
        detail = " | ".join(f"{k}: {v}" for k, v in row.items()
                            if k not in _SKIP_KEYS and k not in _LABEL_KEYS and isinstance(v, (str, int, float)) and v != "")
        hit: dict[str, Any] = {"type": kind, "id": row.get("id"), "name": label, "content": detail or label}
        if row.get("url"):
            hit["url"] = str(row["url"])
        if shown is not None:
            hit["used_in_prompt"] = shown_in(shown, label)
        hits.append(hit)
    return hits


def graph_node_hits(nodes: Iterable[tuple[Any, float | None, str]], shown: int) -> list[dict[str, Any]]:
    """Graph nodes a graph tool found: `(node, score, how it was reached)`, best or nearest
    first, the first `shown` of which were listed for the model."""
    return [{"type": f"kg:{getattr(node, 'type', '')}", "id": getattr(node, "id", None),
             "name": getattr(node, "label", ""), "score": score, "content": detail or getattr(node, "label", ""),
             "used_in_prompt": i < shown}
            for i, (node, score, detail) in enumerate(nodes)]


#: Tools whose data is a list of stored records, and what to call each item.
RECORD_TOOLS = {
    "list_known_people": "person", "list_pets": "pet", "list_locations": "place", "get_user_preferences": "preference",
    "get_upcoming_events": "calendar_event", "get_houston_events": "event",
}
#: Tools whose data has the recall shape (stored facts, matching messages, graph entries).
RECALL_TOOLS = frozenset({"recall_about_topic", "recall_from_period", "recall_group_topic"})
