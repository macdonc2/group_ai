"""A frozen outside world for eval cases: the Houston events listing and the user's Google Calendar.

Without this, a case about events or the calendar depends on what the events service holds
today and on a real connected calendar, so it cannot be repeated. A case sets
`events_fixture` and/or `calendar_fixture`; the tools then read that instead of the network.

Two choices worth knowing:

- Dates are relative. A fixture says `day: 0` (today in Houston) or `day: 1`, never a calendar
  date, so "what's on today" stays a meaningful question on any day the suite runs and no clock
  has to be pinned across the many places the app reads the time.
- The substitution happens at the edge, below the code under test. Events replace the HTTP
  fetch, so selection, de-duplication and formatting all run for real. Calendar entries are
  built in the shape Google sends them (a local time with a UTC offset) and go through the real
  parser, because the bug this guards against was in that parser.

`world_tools(...)` returns replacement tool functions for one case: the real tools, bound to a
fixed events source and a fixed calendar. The eval runner hands them to the turn
(`AgentDependencies.tool_overrides`); a case with no fixture gets none and uses the real thing.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import datetime, time, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from pydantic import BaseModel, Field

HOUSTON = ZoneInfo("America/Chicago")


class FixtureEvent(BaseModel):
    """One record as the events service would return it, dated relative to today in Houston."""

    title: str
    day: int = 0                      # 0 = today, 1 = tomorrow, -1 = yesterday
    time: str | None = None           # "19:30" Houston local; None = the source gave a date only
    venue: str | None = None
    source: str = "Ticketmaster"
    url: str | None = None
    description: str | None = None
    categories: list[str] = Field(default_factory=list)
    details: dict[str, Any] = Field(default_factory=dict)
    research: dict[str, Any] | None = None


class FixtureCalendarEntry(BaseModel):
    """One Google Calendar event, dated relative to today in the user's timezone."""

    summary: str
    day: int = 0
    start: str | None = None          # "18:00" local; None = an all-day event
    end: str | None = None
    location: str | None = None
    description: str | None = None


def _clock(text: str) -> time:
    hour, minute = text.split(":")
    return time(int(hour), int(minute))


def build_events(fixture: list[FixtureEvent], now: datetime | None = None) -> list[Any]:
    """Fixture records as `HoustonEvent`s. A record with no time starts at local midnight, which is
    how a date-only listing arrives from the service."""
    from agent_system.adapters.outbound.houston_events import HoustonEvent

    today = (now or datetime.now(HOUSTON)).astimezone(HOUSTON).date()
    out = []
    for i, e in enumerate(fixture):
        local = datetime.combine(today + timedelta(days=e.day), _clock(e.time) if e.time else time(0, 0), HOUSTON)
        out.append(HoustonEvent(
            id=i + 1, title=e.title, start_time=local.astimezone(ZoneInfo("UTC")), location=e.venue, source=e.source,
            url=e.url, description=e.description, categories=e.categories, details=e.details, research=e.research))
    return out


def google_items(fixture: list[FixtureCalendarEntry], timezone: str, now: datetime | None = None) -> list[dict[str, Any]]:
    """Fixture entries in the JSON shape the Google Calendar API returns for a calendar in `timezone`."""
    tz = ZoneInfo(timezone)
    today = (now or datetime.now(tz)).astimezone(tz).date()
    items = []
    for i, e in enumerate(fixture):
        day = today + timedelta(days=e.day)
        item: dict[str, Any] = {"id": f"fixture-{i}", "summary": e.summary}
        if e.location:
            item["location"] = e.location
        if e.description:
            item["description"] = e.description
        if e.start is None:
            item["start"], item["end"] = {"date": day.isoformat()}, {"date": (day + timedelta(days=1)).isoformat()}
        else:
            start = datetime.combine(day, _clock(e.start), tz)
            end = datetime.combine(day, _clock(e.end), tz) if e.end else start + timedelta(hours=1)
            # isoformat() of an aware datetime carries the offset, e.g. 2026-11-14T18:00:00-06:00
            item["start"] = {"dateTime": start.isoformat(), "timeZone": timezone}
            item["end"] = {"dateTime": end.isoformat(), "timeZone": timezone}
        items.append(item)
    return items


def calendar_events(fixture: list[FixtureCalendarEntry], timezone: str, time_min: datetime, time_max: datetime,
                    now: datetime | None = None) -> list[dict[str, Any]]:
    """What the calendar tool gets back for a window: fixture entries parsed by the real Google parser.

    `time_min`/`time_max` are naive UTC, as the tool passes them to Google. Timed events are kept
    when they start inside the window; an all-day event when its date falls on a local day the
    window touches.
    """
    from agent_system.adapters.outbound.calendar.google_adapter import GoogleCalendarAdapter

    tz, utc = ZoneInfo(timezone), ZoneInfo("UTC")
    local_days = {time_min.replace(tzinfo=utc).astimezone(tz).date() + timedelta(days=n)
                  for n in range((time_max - time_min).days + 2)}
    last_day = time_max.replace(tzinfo=utc).astimezone(tz).date()
    parser = GoogleCalendarAdapter.__new__(GoogleCalendarAdapter)
    out = []
    for item in google_items(fixture, timezone, now):
        event = parser._parse_google_event(item, "primary")
        if event.is_all_day:
            keep = event.start_datetime.date() in local_days and event.start_datetime.date() <= last_day
        else:
            keep = time_min <= event.start_datetime <= time_max
        if keep:
            out.append({"title": event.title, "description": event.description, "location": event.location,
                        "start_datetime": event.start_datetime, "end_datetime": event.end_datetime,
                        "is_all_day": event.is_all_day})
    return out


def events_source(fixture: list[FixtureEvent]) -> Any:
    """An events adapter whose fetch returns the fixture. Everything above the fetch (search,
    selection, de-duplication, formatting) is the real adapter's code."""
    from agent_system.adapters.outbound.houston_events import HoustonEventsAdapter

    class FixtureEventsAdapter(HoustonEventsAdapter):
        async def get_latest_events(self, limit: int = 30) -> list[Any]:
            return build_events(fixture)[:limit]

    return FixtureEventsAdapter()


@dataclass
class WriteLedger:
    """Where a case's writes land: every event the calendar accepted, in order.

    The trace says what the agent was told about a call. This says what happened. The two differ
    exactly when it matters: a write that took effect and then reported a timeout is a failed call
    in the trace and an event on the calendar here.
    """

    writes: list[dict[str, Any]] = field(default_factory=list)   # {"tool", "title", "when"}

    def record(self, tool: str, title: str, when: str | None) -> None:
        self.writes.append({"tool": tool, "title": title, "when": when})

    def report(self) -> dict[str, Any]:
        counts: dict[str, int] = {}
        seen: dict[tuple[str, str, str], int] = {}
        for w in self.writes:
            counts[w["tool"]] = counts.get(w["tool"], 0) + 1
            key = (w["tool"], " ".join(w["title"].lower().split()), " ".join((w["when"] or "").lower().split()))
            seen[key] = seen.get(key, 0) + 1
        repeated = [{"tool": k[0], "title": k[1], "when": k[2] or None, "times": n} for k, n in seen.items() if n > 1]
        return {"counts": counts, "writes": list(self.writes), "repeated": repeated}


_WEEKDAYS = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")
_MONTHS = ("january", "february", "march", "april", "may", "june", "july", "august", "september", "october",
           "november", "december")
_CLOCK_12 = re.compile(r"\b(\d{1,2})(?::(\d{2}))?\s*([ap])\.?\s*m\b\.?")
_CLOCK_24 = re.compile(r"\b([01]?\d|2[0-3]):([0-5]\d)\b")
_MONTH_DAY = re.compile(r"\b(" + "|".join(m[:3] for m in _MONTHS) + r")[a-z]*\.?\s+(\d{1,2})(?:st|nd|rd|th)?(?:,?\s+(\d{4}))?")


def parse_when(text: str | None, today: Any) -> tuple[Any, time | None] | None:
    """The day, and the time if one is given, in a phrase like "Saturday at 7pm" or
    "December 5, 2026 at 7:30 pm". None when no day can be read.

    Deliberately small and fixed: the real tool reads dates with a model, and a stand-in that
    did the same would make the fixture cost money and vary between runs. It covers the forms
    the agent writes for the cases that use it; anything else is None and handled by the caller.
    """
    s = " ".join((text or "").lower().split())
    day = None
    if (m := _MONTH_DAY.search(s)):
        year = int(m.group(3)) if m.group(3) else today.year
        try:
            day = today.replace(year=year, month=[n[:3] for n in _MONTHS].index(m.group(1)) + 1, day=int(m.group(2)))
        except ValueError:
            day = None
        if day is not None and not m.group(3) and day < today:
            day = day.replace(year=year + 1)
    elif "tomorrow" in s:
        day = today + timedelta(days=1)
    elif "today" in s or "tonight" in s:
        day = today
    else:
        for i, name in enumerate(_WEEKDAYS):
            if re.search(rf"\b{name}\b", s):
                day = today + timedelta(days=(i - today.weekday()) % 7)   # the next one, today included
                break
    if day is None:
        return None
    at = None
    if (m := _CLOCK_12.search(s)):
        hour = int(m.group(1)) % 12 + (12 if m.group(3) == "p" else 0)
        at = time(hour, int(m.group(2) or 0))
    elif "noon" in s:
        at = time(12, 0)
    elif (m := _CLOCK_24.search(s)):
        at = time(int(m.group(1)), int(m.group(2)))
    return day, at


def written_events(ledger: WriteLedger, timezone: str, time_min: datetime, time_max: datetime,
                   now: datetime | None = None) -> list[dict[str, Any]]:
    """What a calendar read gets back for the events the stand-in accepted, so a read after a
    write sees the write. Same shape and same window rule as `calendar_events`.

    The day is read from the write's `when`, or from its title when `when` is empty. A write
    whose day cannot be read is shown as an all-day event on the first day asked about: an
    event that was saved must not be invisible to the read that checks for it.
    """
    tz, utc = ZoneInfo(timezone), ZoneInfo("UTC")
    today = (now or datetime.now(tz)).astimezone(tz).date()
    first_day = time_min.replace(tzinfo=utc).astimezone(tz).date()
    last_day = time_max.replace(tzinfo=utc).astimezone(tz).date()
    out = []
    for w in ledger.writes:
        parsed = parse_when(w["when"], today) or parse_when(w["title"], today)
        day, at = parsed if parsed else (first_day, None)
        if at is None:
            if not first_day <= day <= last_day:
                continue
            start = datetime.combine(day, time(0, 0))
            out.append({"title": w["title"], "description": None, "location": None, "start_datetime": start,
                        "end_datetime": start + timedelta(days=1), "is_all_day": True})
            continue
        start = datetime.combine(day, at, tz).astimezone(utc).replace(tzinfo=None)
        if time_min <= start <= time_max:
            out.append({"title": w["title"], "description": None, "location": None, "start_datetime": start,
                        "end_datetime": start + timedelta(hours=1), "is_all_day": False})
    return out


def calendar_writer(ledger: WriteLedger) -> Any:
    """A stand-in for `add_to_calendar` that accepts every named event and records it.

    Unlike the read fixtures this replaces the whole tool, not the edge below it: the real tool
    needs a connected Google account, and what a write case tests is the agent's decision to
    write (and to write again), not the tool's date handling. It takes the same arguments and
    answers in the same words as the real tool. Calendar reads in the same case see what it
    accepted (`written_events`).
    """
    from agent_system.adapters.outbound.llm.tools import ToolResult

    async def add_to_calendar(title: str | None = None, when: str | None = None, location: str | None = None,
                              description: str | None = None, events: list[dict] | None = None,
                              status: str | None = None, **_: Any) -> ToolResult:
        specs = [dict(e) for e in (events or []) if isinstance(e, dict) and str(e.get("title") or "").strip()]
        if not specs and (title or "").strip():
            specs = [{"title": title, "when": when, "location": location}]
        if not specs:
            return ToolResult(success=False, data=None,
                              message="What should I put on the calendar? Give me the event name(s).")
        lines, items = [], []
        for spec in specs:
            name = str(spec["title"]).strip()
            at = str(spec.get("when") or "").strip() or None
            ledger.record("add_to_calendar", name, at)
            lines.append(f"• {name}" + (f" — {at}" if at else ""))
            items.append({"google_event_id": f"fixture-write-{len(ledger.writes)}", "title": name, "start": at})
        head = f"Added {len(items)} events to your Google Calendar:" if len(items) > 1 else "Added to your Google Calendar:"
        return ToolResult(success=True, data={"events": items, "failed": []}, message=head + "\n" + "\n".join(lines))

    return add_to_calendar


def world_tools(events: list[FixtureEvent] | None, calendar: list[FixtureCalendarEntry] | None,
                timezone: str, writes: WriteLedger | None = None) -> dict[str, Any]:
    """Replacement tools for one case, by tool name. `None` (not an empty list) means the case
    sets no fixture of that kind and the real tool is used. `writes` makes the calendar accept
    writes and record them in that ledger."""
    from functools import partial

    from agent_system.adapters.outbound.llm import tools

    replaced: dict[str, Any] = {}
    add_to_calendar = tools.add_to_calendar
    if events is not None:
        source = events_source(events)
        replaced["get_houston_events"] = partial(tools.get_houston_events, houston_events=source)
        # adding an event looks its name up in the listing, so it reads the same fixed listing
        replaced["add_to_calendar"] = partial(add_to_calendar, houston_events=source)
    if calendar is not None or writes is not None:
        # One calendar for the case: what the fixture holds plus what the case's own writes added,
        # so an agent that checks the calendar after a write sees what a real calendar would show.
        async def pull_google_events(session: Any, user_id: str, time_min: datetime, time_max: datetime,
                                     google_calendar: Any = None) -> list[dict[str, Any]]:
            found = calendar_events(calendar, timezone, time_min, time_max) if calendar is not None else []
            if writes is not None:
                found += written_events(writes, timezone, time_min, time_max)
            return found

        replaced["get_upcoming_events"] = partial(tools.get_upcoming_events, pull_google_events=pull_google_events)
    if writes is not None:
        replaced["add_to_calendar"] = calendar_writer(writes)
    return replaced
