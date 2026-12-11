"""Where the person lives, as memory has it, for the small always-on context of a chat turn.

The memory extractor stores "lives in" as a link from the person to a place. A fact needed
by any "near me" question belongs in the turn's context: left behind a tool, the model has to
think to look, and a search of past messages for "home location" does not find it.
"""

import asyncio
import logging
from datetime import datetime, timedelta
from typing import Any

logger = logging.getLogger(__name__)

# One statement ("I live in Fernwood, Springfield") is stored as several links moments apart.
_SAME_STATEMENT = timedelta(minutes=10)
_MAX_PLACES = 3
_PLACE_CHARS = 60
LOAD_TIMEOUT_S = 1.5


def _when(value: Any) -> datetime | None:
    try:
        return datetime.fromisoformat(str(value))
    except ValueError:
        return None


def select_home_area(links: list[dict[str, Any]]) -> str:
    """The home area to show, most specific place first, or "" if none is stored.

    `links` are the person's "lives in" links: `{name, city, neighborhood, created_at}`.

    - Only the latest statement counts. Links stored more than a few minutes before the newest
      one are from an earlier statement: broader ("United States") or a previous home.
    - A neighbourhood comes before its city, and a place stored with a city is followed by
      it: "Fernwood, Springfield".
    """
    dated = [(when, link) for link in links
             if (when := _when(link.get("created_at"))) and str(link.get("name") or "").strip()]
    if not dated:
        return ""
    newest = max(when for when, _ in dated)
    latest = [(when, link) for when, link in dated if newest - when <= _SAME_STATEMENT]

    def breadth(item: tuple[datetime, dict[str, Any]]) -> tuple[int, datetime]:
        _, link = item
        name, city = str(link["name"]).strip().lower(), str(link.get("city") or "").strip().lower()
        if link.get("neighborhood") or (city and city != name):
            return 0, item[0]  # a part of a city
        return (1 if city else 2), item[0]  # the city itself, then anything broader

    names: list[str] = []
    for _, link in sorted(latest, key=breadth):
        for part in (link["name"], link.get("city")):  # the city a place is stored under follows it
            name = " ".join(str(part or "").split())[:_PLACE_CHARS]
            if name and name.lower() not in [n.lower() for n in names]:
                names.append(name)
    return ", ".join(names[:_MAX_PLACES])


async def load_home_area(knowledge_graph_port: Any, user_id: str) -> str:
    """The stored home area, or "" when there is none, memory is off, slow or failing. A turn
    must never wait long for this or fail because of it."""
    read = getattr(knowledge_graph_port, "home_links", None)
    if read is None:
        return ""
    try:
        return select_home_area(await asyncio.wait_for(read(user_id), timeout=LOAD_TIMEOUT_S))
    except Exception as e:  # noqa: BLE001 - context that is nice to have must not break the turn
        logger.warning("home area not loaded: %s", type(e).__name__)
        return ""
