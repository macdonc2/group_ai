"""Lookups on the things a scam call gave away: numbers, websites, companies.

Every function returns a `Finding`: a status, short plain lines that can go into a report,
the trimmed data behind them, and links you can open yourself. None of them raises for an
outside service failing; a failure is a finding with `status="error"` and the reason.

Sources, and what each can and cannot tell you:

* **Twilio Lookup** (paid, about 1¢; needs `TWILIO_ACCOUNT_SID`/`TWILIO_AUTH_TOKEN`): the
  carrier and line type of a number *as it is now*, including whether it is VoIP. It says
  nothing about who placed a spoofed call.
* **FCC complaint data** (free, opendata.fcc.gov): how many consumers reported the number in
  unwanted-call complaints, and when. The data set lags by weeks and covers US numbers only.
* **Web mentions** (free, a search engine): links where the number or name is discussed,
  typically complaint boards. Only results that show the exact number (or name) are kept, and
  people-search sites are always dropped. Shown as links; no page is fetched or read by a model.
* **RDAP** (free): when a domain was registered, by which registrar, and the registrar's abuse
  address. The host's network and abuse address come from RDAP on the site's IP address.
* **OpenCorporates** (needs `OPENCORPORATES_API_TOKEN`): registered companies with the name
  and their listed officers. Without a token, search links only.
"""

from __future__ import annotations

import asyncio
import logging
import re
import socket
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any, Literal
from urllib.parse import quote, quote_plus, urlsplit

import httpx

from agent_system.adapters.outbound.web.reader import USER_AGENT
from agent_system.adapters.outbound.web.url_guard import guarded_client, is_public_address
from agent_system.domain.scamcalls import phones

logger = logging.getLogger(__name__)

TIMEOUT = httpx.Timeout(15.0, connect=6.0)
Status = Literal["ok", "nothing", "error", "not_configured"]

TWILIO_URL = "https://lookups.twilio.com/v2/PhoneNumbers/{number}"
FCC_URL = "https://opendata.fcc.gov/resource/vakf-fz8e.json"
RDAP_DOMAIN = "https://rdap.org/domain/{domain}"
RDAP_IP = "https://rdap.org/ip/{ip}"
OPENCORPORATES = "https://api.opencorporates.com/v0.4"

TWILIO_LINE_TYPE_USD = 0.008

_LINE_TYPES = {
    "mobile": "mobile",
    "landline": "landline",
    "fixedVoip": "VoIP tied to an address (fixed VoIP)",
    "nonFixedVoip": "VoIP not tied to any address (non-fixed VoIP, common in scams)",
    "personal": "personal number", "tollFree": "toll-free", "premium": "premium-rate",
    "sharedCost": "shared-cost", "uan": "universal access number", "voicemail": "voicemail only",
    "pager": "pager", "unknown": "unknown",
}

# Second-level labels under which registries sell names ("example.co.uk"). Enough for RDAP to
# find the registered name of the sites scammers use; not a full public-suffix list.
_SECOND_LEVEL = {"co", "com", "net", "org", "gov", "edu", "ac"}


@dataclass
class Finding:
    provider: str
    status: Status
    lines: list[str] = field(default_factory=list)
    data: dict[str, Any] = field(default_factory=dict)
    links: list[dict[str, str]] = field(default_factory=list)
    cost_usd: float = 0.0


def _client(**kwargs: Any) -> httpx.AsyncClient:
    return guarded_client(timeout=TIMEOUT, headers={"User-Agent": USER_AGENT}, follow_redirects=True, **kwargs)


def _error(provider: str, exc: Exception) -> Finding:
    logger.warning("scam lookup %s failed: %s: %s", provider, type(exc).__name__, exc)
    if isinstance(exc, httpx.HTTPStatusError):
        reason = f"the service answered {exc.response.status_code}"
    elif isinstance(exc, httpx.TimeoutException):
        reason = "the service did not answer in time"
    else:
        reason = type(exc).__name__
    return Finding(provider=provider, status="error", lines=[f"Lookup failed: {reason}."])


# ---- phone numbers ------------------------------------------------------------------------


async def twilio_line_type(number: str, *, sid: str | None, token: str | None) -> Finding:
    provider = "twilio_line_type"
    if not (sid and token):
        return Finding(provider, "not_configured", ["Carrier lookup is off: no Twilio account is set up."])
    try:
        async with _client(auth=(sid, token)) as client:
            response = await client.get(TWILIO_URL.format(number=quote(number)),
                                        params={"Fields": "line_type_intelligence"})
            response.raise_for_status()
            body = response.json()
    except Exception as exc:  # noqa: BLE001
        return _error(provider, exc)
    info = body.get("line_type_intelligence") or {}
    data = {"valid": body.get("valid"), "country": body.get("country_code"),
            "line_type": info.get("type"), "carrier": info.get("carrier_name")}
    lines = []
    if body.get("valid") is False:
        lines.append("Twilio says this is not a valid, assigned number.")
    if info.get("type"):
        lines.append(f"Line type: {_LINE_TYPES.get(info['type'], info['type'])}.")
    if info.get("carrier_name"):
        lines.append(f"Carrier now: {info['carrier_name']}.")
    return Finding(provider, "ok" if lines else "nothing", lines or ["Twilio returned no carrier details."],
                   data, cost_usd=TWILIO_LINE_TYPE_USD)


async def fcc_complaints(number: str) -> Finding:
    """Consumer complaints to the FCC that name this number as caller ID or callback number."""
    provider = "fcc_complaints"
    if not phones.is_nanp(number):
        return Finding(provider, "nothing", ["FCC complaint data covers US numbers only."])
    dashed = phones.dashed(number)
    today = datetime.now(UTC).strftime("%Y-%m-%dT00:00:00")
    # A few rows carry a placeholder date in year 9999; they are counted but not used as dates.
    where = f"(caller_id_number='{dashed}' OR advertiser_business_phone_number='{dashed}')"
    try:
        async with _client() as client:
            summary = await client.get(FCC_URL, params={
                "$select": "count(*) as n", "$where": where})
            summary.raise_for_status()
            dates = await client.get(FCC_URL, params={
                "$select": "min(issue_date) as first, max(issue_date) as last",
                "$where": f"{where} AND issue_date < '{today}'"})
            dates.raise_for_status()
            kinds = await client.get(FCC_URL, params={
                "$select": "type_of_call_or_messge as kind, count(*) as n", "$where": where,
                "$group": "type_of_call_or_messge", "$order": "n DESC", "$limit": "5"})
            kinds.raise_for_status()
    except Exception as exc:  # noqa: BLE001
        return _error(provider, exc)
    count = int((summary.json() or [{}])[0].get("n", 0))
    link = {"title": "FCC consumer complaint data set", "url": "https://opendata.fcc.gov/d/vakf-fz8e"}
    if count == 0:
        return Finding(provider, "nothing", ["No FCC unwanted-call complaints name this number (the data lags "
                                             "by several weeks)."], {"complaints": 0}, [link])
    span = (dates.json() or [{}])[0]
    first, last = (span.get("first") or "")[:10], (span.get("last") or "")[:10]
    by_kind = {row.get("kind") or "not stated": int(row.get("n", 0)) for row in kinds.json() or []}
    lines = [f"{count} FCC unwanted-call complaint{'s' if count != 1 else ''} name this number"
             + (f", from {first} to {last}." if first and last else ".")]
    if by_kind:
        lines.append("Reported as: " + ", ".join(f"{k} ({n})" for k, n in by_kind.items()) + ".")
    return Finding(provider, "ok", lines, {"complaints": count, "first": first, "last": last, "by_kind": by_kind},
                   [link])


def _search(query: str, limit: int) -> list[dict[str, str]]:
    from ddgs import DDGS

    with DDGS() as ddgs:
        return list(ddgs.text(query, max_results=limit))


# People-search and data-broker sites. Their pages put a name (and often an address) on a phone
# number, which is exactly the reverse-phone lookup this mode only allows under its own rules, so
# web mentions never list them, for any number.
PEOPLE_SEARCH_SITES = (
    "whitepages.com", "spokeo.com", "beenverified.com", "truepeoplesearch.com", "fastpeoplesearch.com",
    "peoplefinders.com", "intelius.com", "instantcheckmate.com", "truthfinder.com", "radaris.com", "mylife.com",
    "spytox.com", "thatsthem.com", "numlookup.com", "searchpeoplefree.com", "usphonebook.com", "zabasearch.com",
    "peoplelooker.com", "peoplesearchnow.com", "clustrmaps.com", "411.com", "addresses.com", "anywho.com",
    "cyberbackgroundchecks.com", "fastbackgroundcheck.com", "nuwber.com", "publicrecordsnow.com", "smartbackgroundchecks.com",
    "familytreenow.com", "advancedbackgroundchecks.com", "peekyou.com", "pipl.com", "sync.me", "callerid.com",
    "reversephonelookup.com", "ussearch.com", "checkpeople.com", "neighbor.report", "officialusa.com",
)


def _people_site(url: str) -> bool:
    host = (urlsplit(url).hostname or "").lower()
    return any(host == site or host.endswith("." + site) for site in PEOPLE_SEARCH_SITES)


async def web_mentions(query: str, *, must_show: str | None = None, limit: int = 6) -> Finding:
    """Links where the number, site or name is discussed. Titles are search-engine text, shown as is.

    `must_show` keeps only results whose title or snippet contains it (for a phone number, its ten
    digits, however they are punctuated), so pages about a similar number are dropped. People-search
    sites are always dropped (`PEOPLE_SEARCH_SITES`).
    """
    provider = "web_mentions"
    try:
        rows = await asyncio.wait_for(asyncio.to_thread(_search, query, limit * 3), timeout=20)
    except Exception as exc:  # noqa: BLE001
        if "no results" in str(exc).lower():      # ddgs raises for an empty result
            return Finding(provider, "nothing", ["No web pages found."], {"query": query})
        return _error(provider, exc)
    links, skipped = [], 0
    for row in rows:
        url = str(row.get("href", ""))
        if not url.startswith(("http://", "https://")):
            continue
        if _people_site(url):
            skipped += 1
            continue
        if must_show is not None:
            text = f"{row.get('title', '')} {row.get('body', '')}"
            haystack = re.sub(r"\D", "", text) if must_show.isdigit() else text.lower()
            if must_show.lower() not in haystack:
                continue
        links.append({"title": (row.get("title") or url)[:200], "url": url})
        if len(links) >= limit:
            break
    data = {"query": query, "people_search_sites_skipped": skipped}
    if not links:
        return Finding(provider, "nothing", ["No web pages found that show it."], data)
    shows = "1 web page shows" if len(links) == 1 else f"{len(links)} web pages show"
    return Finding(provider, "ok", [f"{shows} it (links below; not read or checked)."], data, links)


def phone_digits(number: str) -> str:
    """What a page must show for a number: the ten digits of a North American number, else all digits."""
    return number[2:] if phones.is_nanp(number) else number.lstrip("+")


def phone_search_text(number: str) -> str:
    # Plain words: the search library returns nothing for quoted phrases or OR.
    return f"{phones.dashed(number) if phones.is_nanp(number) else number} scam"


# ---- websites -----------------------------------------------------------------------------


def registered_domain(host: str) -> str:
    labels = host.split(".")
    if len(labels) >= 3 and labels[-2] in _SECOND_LEVEL and len(labels[-1]) == 2:
        return ".".join(labels[-3:])
    return ".".join(labels[-2:])


def _vcard(entity: dict[str, Any], field_name: str) -> str | None:
    card = entity.get("vcardArray")
    if not (isinstance(card, list) and len(card) == 2):
        return None
    for prop in card[1]:
        if isinstance(prop, list) and len(prop) >= 4 and prop[0] == field_name:
            value = prop[3]
            return str(value[0] if isinstance(value, list) else value).removeprefix("mailto:") or None
    return None


def _entities(body: dict[str, Any], role: str) -> list[dict[str, Any]]:
    found = []
    for entity in body.get("entities") or []:
        if role in (entity.get("roles") or []):
            found.append(entity)
        found.extend(_entities(entity, role))
    return found


def _abuse_email(body: dict[str, Any]) -> str | None:
    for entity in _entities(body, "abuse"):
        if email := _vcard(entity, "email"):
            return email
    return None


async def _resolve(host: str) -> list[str]:
    try:
        infos = await asyncio.get_running_loop().getaddrinfo(host, 443, type=socket.SOCK_STREAM)
    except OSError:
        return []
    return list(dict.fromkeys(str(info[4][0]) for info in infos))


async def website(host: str) -> Finding:
    """Domain registration (age, registrar, abuse contact) and the hosting network."""
    provider = "website"
    domain = registered_domain(host)
    data: dict[str, Any] = {"domain": domain}
    lines: list[str] = []
    links = [{"title": "Registration record (RDAP)", "url": RDAP_DOMAIN.format(domain=domain)}]
    try:
        async with _client() as client:
            response = await client.get(RDAP_DOMAIN.format(domain=quote(domain)))
            if response.status_code == 404:
                lines.append(f"{domain} is not registered (no registration record). The name may be made up "
                             "or already taken down.")
                body: dict[str, Any] = {}
            else:
                response.raise_for_status()
                body = response.json()
            addresses = [a for a in await _resolve(host) if is_public_address(a)]
            network: dict[str, Any] = {}
            if addresses:
                ip_response = await client.get(RDAP_IP.format(ip=addresses[0]))
                if ip_response.status_code == 200:
                    network = ip_response.json()
    except Exception as exc:  # noqa: BLE001
        return _error(provider, exc)

    events = {e.get("eventAction"): e.get("eventDate") for e in body.get("events") or []}
    if registered := events.get("registration"):
        try:
            when = datetime.fromisoformat(registered.replace("Z", "+00:00"))
            age = (datetime.now(UTC) - when).days
            data["registered"] = when.date().isoformat()
            data["age_days"] = age
            lines.append(f"Registered {when.date().isoformat()} ({age} days ago)."
                         + (" A very new domain is a strong scam signal." if age < 180 else ""))
        except ValueError:
            pass
    registrar = next((_vcard(e, "fn") for e in _entities(body, "registrar")), None)
    if registrar:
        data["registrar"] = registrar
        lines.append(f"Registrar: {registrar}.")
    if abuse := _abuse_email(body):
        data["registrar_abuse"] = abuse
        lines.append(f"Registrar abuse address: {abuse}.")
    if body:
        registrant = next((_vcard(e, "fn") or _vcard(e, "org") for e in _entities(body, "registrant")), None)
        if registrant and "redact" not in registrant.lower():
            data["registrant"] = registrant
            lines.append(f"Registrant listed: {registrant}.")
        else:
            lines.append("Registrant: hidden (privacy service or redacted).")
    if addresses:
        data["ip"] = addresses[0]
        name = network.get("name")
        owner = next((_vcard(e, "fn") for e in _entities(network, "registrant")), None)
        host_text = ", ".join(x for x in (owner, name) if x)
        if host_text:
            data["host"] = host_text
            lines.append(f"Hosted on {addresses[0]} ({host_text}).")
        if host_abuse := _abuse_email(network):
            data["host_abuse"] = host_abuse
            lines.append(f"Host abuse address: {host_abuse}.")
    elif body:
        lines.append("The site does not resolve to an address now.")
    return Finding(provider, "ok" if lines else "nothing", lines or ["No registration details found."], data, links)


# ---- companies ----------------------------------------------------------------------------


def company_links(name: str) -> list[dict[str, str]]:
    q = quote_plus(name)
    return [
        {"title": "OpenCorporates search", "url": f"https://opencorporates.com/companies?q={q}"},
        {"title": "BBB search", "url": f"https://www.bbb.org/search?find_text={q}"},
        {"title": "SEC EDGAR company search", "url": f"https://www.sec.gov/cgi-bin/browse-edgar?company={q}"},
    ]


async def companies(name: str, *, token: str | None, limit: int = 5) -> Finding:
    """Registered companies with this name and the officers listed for the best two."""
    provider = "companies"
    links = company_links(name)
    if not token:
        return Finding(provider, "not_configured",
                       ["Registry lookup is off (no OpenCorporates token). Search links below."], {}, links)
    try:
        async with _client() as client:
            response = await client.get(f"{OPENCORPORATES}/companies/search",
                                        params={"q": name, "per_page": str(limit), "api_token": token})
            response.raise_for_status()
            rows = [c.get("company", {}) for c in response.json().get("results", {}).get("companies", [])]
            details = []
            for company in rows[:2]:
                path = f"{company.get('jurisdiction_code')}/{company.get('company_number')}"
                one = await client.get(f"{OPENCORPORATES}/companies/{path}", params={"api_token": token})
                details.append(one.json().get("results", {}).get("company", {}) if one.status_code == 200 else {})
    except Exception as exc:  # noqa: BLE001
        return _error(provider, exc)
    if not rows:
        return Finding(provider, "nothing", [f"No registered company matches {name!r}."], {}, links)
    found = []
    lines = []
    for index, company in enumerate(rows):
        officers = []
        if index < len(details):
            for o in (details[index].get("officers") or [])[:8]:
                officer = o.get("officer", {})
                if officer.get("name") and not officer.get("inactive"):
                    officers.append({"name": officer["name"], "position": officer.get("position") or ""})
        entry = {"name": company.get("name"), "jurisdiction": company.get("jurisdiction_code"),
                 "number": company.get("company_number"), "status": company.get("current_status"),
                 "incorporated": company.get("incorporation_date"), "officers": officers}
        found.append(entry)
        status_text = f", {entry['status']}" if entry["status"] else ""
        when = f", incorporated {entry['incorporated']}" if entry["incorporated"] else ""
        lines.append(f"{entry['name']} ({(entry['jurisdiction'] or '').upper()} #{entry['number']}{status_text}{when})"
                     + (". Officers: " + "; ".join(f"{o['name']} ({o['position']})" if o["position"] else o["name"]
                                                    for o in officers) if officers else "."))
        if company.get("opencorporates_url"):
            links.insert(index, {"title": f"{entry['name']} on OpenCorporates", "url": company["opencorporates_url"]})
    lines.insert(0, "Registered companies with a similar name (a scammer may be borrowing a real company's name):")
    return Finding(provider, "ok", lines, {"companies": found}, links)
