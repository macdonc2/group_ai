"""Paid web search, used only when the free engines return nothing.

The free engines behind `web_search` fail part of the time from the cluster. SerpAPI does not,
but its key is shared with another service and every search costs one from the monthly plan.
So it is asked only after the free engines found nothing, and never more than
`SERPAPI_MONTHLY_CAP` times in a calendar month (UTC). Anything missing or failing here means
"no results", the same answer the caller already had.

The key travels in the request address, which is how SerpAPI takes it. The request is made with
the standard library, not httpx: httpx calls are traced and the trace records the address.
For the same reason nothing here logs an address or an exception's text, only its type.
"""

import asyncio
import json
import logging
import urllib.parse
import urllib.request
from datetime import UTC, datetime
from typing import Any

logger = logging.getLogger(__name__)

PROVIDER = "serpapi"
SERPAPI_URL = "https://serpapi.com/search.json"
TIMEOUT_SECONDS = 10
MAX_RESPONSE_BYTES = 2_000_000


def month_key(now: datetime | None = None) -> str:
    return (now or datetime.now(UTC)).strftime("%Y-%m")


def organic_results(payload: Any) -> list[dict]:
    """SerpAPI's organic results in the shape the free engines use: title, href, body."""
    if not isinstance(payload, dict):
        return []
    rows = payload.get("organic_results")
    if not isinstance(rows, list):
        return []
    results = []
    for row in rows:
        if not isinstance(row, dict) or not isinstance(row.get("link"), str):
            continue
        results.append({
            "title": str(row.get("title") or ""),
            "href": row["link"],
            "body": str(row.get("snippet") or ""),
        })
    return results


def fetch_serpapi(query: str, num_results: int, api_key: str, opener: Any = urllib.request.urlopen) -> list[dict]:
    """One Google search through SerpAPI. Raises on a network or HTTP failure."""
    params = urllib.parse.urlencode({"engine": "google", "q": query, "num": num_results, "api_key": api_key})
    request = urllib.request.Request(f"{SERPAPI_URL}?{params}", headers={"Accept": "application/json"})  # noqa: S310 - fixed https address
    with opener(request, timeout=TIMEOUT_SECONDS) as response:
        payload = json.loads(response.read(MAX_RESPONSE_BYTES))
    return organic_results(payload)[:num_results]


def _session_factory() -> Any:
    """The running app's database sessions, or None outside the app (tests, eval runs, scripts).

    Read without creating a container: a paid search must never be sent uncounted."""
    from agent_system.composition_root import container

    current = container._container  # noqa: SLF001 - get_container() would build one
    return current.database.session if current is not None else None


async def paid_search_results(query: str, num_results: int, fetch: Any = fetch_serpapi) -> list[dict]:
    """Results from the paid search, or [] when it is off, over its cap, or fails."""
    from agent_system.adapters.outbound.persistence.search_usage_models import reserve_search
    from agent_system.composition_root.config import get_settings

    settings = get_settings()
    api_key = settings.serpapi_api_key
    if not api_key:
        return []
    session_factory = _session_factory()
    if session_factory is None:
        return []
    try:
        used = await reserve_search(session_factory, PROVIDER, month_key(), settings.serpapi_monthly_cap)
    except Exception as exc:  # noqa: BLE001 - an uncounted search is not sent
        logger.warning("paid web search not used: could not count it (%s)", type(exc).__name__)
        return []
    if used is None:
        logger.warning("paid web search not used: monthly cap of %d reached", settings.serpapi_monthly_cap)
        return []
    logger.warning(
        "free web search found nothing; using paid search %d of %d this month", used, settings.serpapi_monthly_cap,
        extra={"event": "paid_search_used", "used": used, "cap": settings.serpapi_monthly_cap},
    )
    try:
        return await asyncio.get_event_loop().run_in_executor(None, fetch, query, num_results, api_key)
    except Exception as exc:  # noqa: BLE001 - the text may hold the request address; log the type only
        logger.warning("paid web search failed (%s)", type(exc).__name__)
        return []
