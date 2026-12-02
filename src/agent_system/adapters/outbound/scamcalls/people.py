"""Reverse-phone lookup (Trestle): who a number is registered to. The people-search.

This is the one lookup that can name a private individual, so it is narrow on purpose:

* It runs only when you click it, on a number `entities.people_search_allowed` accepts (never
  the caller ID), with the spoofing warning acknowledged; the route enforces both.
* Only a little of the answer is kept: each owner's name, whether it is a person or a business,
  the city and state of the first current address, the business's industry, and since when
  the number has been linked to them. Street address, postal code, coordinates, age range,
  gender and alternate names are dropped here, before anything is stored or shown. A report
  does not need them, and a home address is the part that could do harm if the lead is wrong.
* Results are stored as unverified leads, are not ticked for reports by default, and every
  run is written to a log the app does not delete.

API: GET https://api.trestleiq.com/3.2/phone?phone=… with header `x-api-key`.
"""

from __future__ import annotations

from typing import Any

from agent_system.adapters.outbound.scamcalls.lookups import Finding, _client, _error

TRESTLE_URL = "https://api.trestleiq.com/3.2/phone"
TRESTLE_USD = 0.07
PROVIDER = "reverse_phone"


def trim_owner(owner: dict[str, Any]) -> dict[str, Any]:
    """The parts of one owner that are kept. Everything else in the answer is discarded."""
    address = next(iter(owner.get("current_addresses") or []), {}) or {}
    return {
        "name": (owner.get("name") or "").strip()[:200] or None,
        "type": owner.get("type") if owner.get("type") in ("Person", "Business") else None,
        "city": address.get("city"),
        "state": address.get("state_code"),
        "industry": [str(i)[:80] for i in (owner.get("industry") or [])][:3],
        "linked_since": owner.get("link_to_phone_start_date"),
    }


def lead_text(owner: dict[str, Any]) -> str:
    place = ", ".join(x for x in (owner.get("city"), owner.get("state")) if x)
    parts = [owner.get("name") or "(no name)"]
    if owner.get("type"):
        parts.append(f"({owner['type'].lower()})")
    if place:
        parts.append(f"in {place}")
    if owner.get("industry"):
        parts.append("industry: " + ", ".join(owner["industry"]))
    if owner.get("linked_since"):
        parts.append(f"linked to the number since {owner['linked_since']}")
    return " ".join(parts)


async def reverse_phone(number: str, *, api_key: str | None) -> Finding:
    if not api_key:
        return Finding(PROVIDER, "not_configured", ["Reverse-phone lookup is off: no Trestle API key is set up."])
    try:
        async with _client(headers={"x-api-key": api_key}) as client:
            response = await client.get(TRESTLE_URL, params={"phone": number})
            response.raise_for_status()
            body = response.json()
    except Exception as exc:  # noqa: BLE001
        return _error(PROVIDER, exc)
    owners = [trim_owner(o) for o in (body.get("owners") or [])[:3]]
    owners = [o for o in owners if o["name"]]
    data = {
        "line_type": body.get("line_type"), "carrier": body.get("carrier"),
        "is_prepaid": body.get("is_prepaid"), "is_commercial": body.get("is_commercial"),
        "owners": owners, "warnings": [str(w)[:120] for w in body.get("warnings") or []][:3],
    }
    lines = []
    if body.get("line_type"):
        lines.append(f"Line type: {body['line_type']}" + (f", carrier {body['carrier']}" if body.get("carrier") else "")
                     + (", prepaid" if body.get("is_prepaid") else "") + ".")
    lines.extend(lead_text(o) for o in owners)
    if not owners:
        lines.append("No registered owner found (common for VoIP and prepaid numbers).")
    return Finding(PROVIDER, "ok" if owners else "nothing", lines, data, cost_usd=TRESTLE_USD)
