"""Scam Calls API: log a scam call, find what the caller gave away, look it up, write the reports.

Access control: every route takes the signed-in user from the token and every query filters by
that user id inside the repository. Another account's call, item or lookup is a 404, the same
as one that does not exist.

Where things come from:

* Items (numbers, companies, names, sites, emails, payment methods) are typed into the form,
  found in the text by patterns, or extracted by the model and kept only when their quote
  checks out (`llm/scam_agent.py`). Each keeps its origin.
* Lookups run when you click, per item. The people-search (reverse-phone) is a separate route
  with its own rules: never the caller ID, the spoofing warning must be acknowledged in the
  request, a daily cap, and a log entry for every run. Its results start unticked for reports.
* Reports are built by code from the call (`domain/scamcalls/reports.py`); nothing is sent.

Nothing here makes the browser load an address on another site: lookup links are plain links
you choose to open.
"""

from __future__ import annotations

import logging
from datetime import datetime, timedelta
from typing import Annotated, Any, Literal

from fastapi import APIRouter, File, Form, HTTPException, UploadFile, status
from pydantic import BaseModel, Field, StringConstraints

from agent_system.adapters.inbound.api.auth import RequireSuperuser
from agent_system.adapters.inbound.api.dependencies import (
    CurrentUserId,
    SessionDep,
    SettingsDep,
    user_api_key,
)
from agent_system.adapters.outbound.persistence import SQLAlchemyUserRepository
from agent_system.adapters.outbound.persistence.scam_models import (
    ScamCallModel,
    ScamItemModel,
    ScamLookupModel,
)
from agent_system.adapters.outbound.persistence.scam_repository import SQLAlchemyScamRepository
from agent_system.adapters.outbound.scamcalls import lookups as look
from agent_system.adapters.outbound.scamcalls import people
from agent_system.adapters.outbound.scamcalls.transcribe import TranscriptionError
from agent_system.domain.scamcalls import entities as ent
from agent_system.domain.scamcalls.entities import Kind, Origin, Role
from agent_system.domain.scamcalls.reports import CallFacts, ItemFacts, build_reports
from agent_system.domain.value_objects import UserId

router = APIRouter(prefix="/scamcalls", tags=["scamcalls"])
public_router = APIRouter(prefix="/public", tags=["public"])     # no sign-in: the approved scam list only
logger = logging.getLogger(__name__)

Value = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=300)]
OptText = Annotated[str | None, StringConstraints(strip_whitespace=True, max_length=300)]
CallType = Literal["live", "recorded", "unknown"]


# ---------------------------------------------------------------------------
# Schemas
# ---------------------------------------------------------------------------


class ItemIn(BaseModel):
    kind: Kind
    value: Value
    role: Role = Role.MENTIONED


class CallIn(BaseModel):
    entered_by: Literal["form", "paste"] = "form"
    called_at: datetime | None = None
    caller_id: OptText = None
    callback_numbers: Annotated[list[Value], Field(max_length=5)] = []
    claimed_to_be: OptText = None
    asked_for: OptText = None
    call_type: CallType = "unknown"
    money_lost: Annotated[str | None, StringConstraints(strip_whitespace=True, max_length=100)] = None
    text: Annotated[str, StringConstraints(strip_whitespace=True, max_length=20000)] = ""
    items: Annotated[list[ItemIn], Field(max_length=20)] = []
    extract: bool = True                  # read the text with the model


class CallPatch(BaseModel):
    called_at: datetime | None = None
    claimed_to_be: OptText = None
    asked_for: OptText = None
    call_type: CallType | None = None
    money_lost: Annotated[str | None, StringConstraints(strip_whitespace=True, max_length=100)] = None


class PeopleSearchIn(BaseModel):
    acknowledge_spoofing: bool = False


class InReportIn(BaseModel):
    in_report: bool


class LookupRead(BaseModel):
    id: str
    provider: str
    people: bool
    status: str
    lines: list[str]
    links: list[dict[str, str]]
    cost_usd: float
    in_report: bool
    created_at: datetime


class ItemRead(BaseModel):
    id: str
    kind: Kind
    role: Role
    value: str
    display: str
    origin: Origin
    quote: str | None
    lookups: list[LookupRead]
    can_look_up: bool
    people_search_blocked: str | None      # why a reverse-phone lookup may not run; None = it may
    share_blocked: str | None = None       # why it may not go on the shared list; None = it may
    shared_by_me: bool = False
    on_list: ListMark | None = None      # the shared list's entry for this value, if any


class ListMark(BaseModel):
    accounts: int
    status: str


ItemRead.model_rebuild()


class ReportRead(BaseModel):
    key: str
    title: str
    where: str
    how: str
    body: str


class CallSummary(BaseModel):
    id: str
    entered_by: str
    called_at: datetime | None
    caller_id: str | None
    claimed_to_be: str | None
    item_count: int
    created_at: datetime


class CallDetail(CallSummary):
    asked_for: str | None
    call_type: str
    money_lost: str | None
    text: str
    suggestions: dict[str, Any]
    items: list[ItemRead]
    reports: list[ReportRead]
    cost_usd: float


class StatusRead(BaseModel):
    carrier_lookup: bool
    company_registry: bool
    people_search: bool
    people_searches_per_day: int
    people_searches_today: int
    transcription: bool


class SharedEntry(BaseModel):
    id: str
    kind: Kind
    value: str
    display: str
    accounts: int
    first_shared: datetime | None
    last_shared: datetime | None
    status: str
    shared_by_me: bool = False


class PublicEntry(BaseModel):
    kind: Kind
    display: str
    accounts: int
    first_shared: datetime | None
    last_shared: datetime | None


class StatusIn(BaseModel):
    status: Literal["pending", "approved", "hidden"]


class LogRead(BaseModel):
    created_at: datetime
    number: str
    role: str
    provider: str
    status: str
    call_id: str


# ---------------------------------------------------------------------------
# Seams (replaced in tests: no model or network call happens there)
# ---------------------------------------------------------------------------


async def run_extraction(text: str, *, api_key: str, model_string: str) -> Any:
    from agent_system.adapters.outbound.llm.agents import _get_model
    from agent_system.adapters.outbound.llm.scam_agent import extract

    return await extract(text, model=_get_model(model_string, api_key))


async def transcribe_audio(audio: bytes, *, filename: str, content_type: str, api_key: str, model: str) -> str:
    from agent_system.adapters.outbound.scamcalls.transcribe import transcribe

    return await transcribe(audio, filename=filename, content_type=content_type, api_key=api_key, model=model)


async def basic_lookups(kind: Kind, value: str, settings: Any) -> list[look.Finding]:
    """The lookups that run on an item when you click "Look up". None of them names a private person."""
    if kind is Kind.PHONE:
        return [
            await look.twilio_line_type(value, sid=settings.twilio_account_sid, token=settings.twilio_auth_token),
            await look.fcc_complaints(value),
            await look.web_mentions(look.phone_search_text(value), must_show=look.phone_digits(value)),
        ]
    if kind is Kind.WEBSITE:
        return [await look.website(value), await look.web_mentions(f"{value} scam", must_show=value)]
    if kind is Kind.EMAIL:
        domain = value.rsplit("@", 1)[-1]
        found = [await look.web_mentions(f"{value} scam", must_show=value)]
        if domain not in ent.FREE_MAIL:
            found.insert(0, await look.website(domain))
        return found
    if kind is Kind.COMPANY:
        return [await look.companies(value, token=settings.opencorporates_api_token),
                await look.web_mentions(f"{value} scam", must_show=value)]
    return []


async def reverse_phone(number: str, settings: Any) -> look.Finding:
    return await people.reverse_phone(number, api_key=settings.trestle_api_key)


LOOKUP_KINDS = {Kind.PHONE, Kind.WEBSITE, Kind.EMAIL, Kind.COMPANY}


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


async def _user(session: Any, user_id: str) -> Any:
    user = await SQLAlchemyUserRepository(session).get(UserId.from_string(user_id))
    if user is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found")
    return user


def _not_found(what: str = "Call") -> HTTPException:
    return HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"{what} not found")


def _lookup_read(row: ScamLookupModel) -> LookupRead:
    return LookupRead(id=row.id, provider=row.provider, people=row.people, status=row.status, lines=list(row.lines),
                      links=list(row.links), cost_usd=row.cost_usd, in_report=row.in_report, created_at=row.created_at)


def _item_read(row: ScamItemModel, lookups: list[ScamLookupModel], *, shared_by_me: bool = False,
               mark: tuple[Any, int] | None = None, admin: bool = False) -> ItemRead:
    kind, role = Kind(row.kind), Role(row.role)
    on_list = None
    if mark is not None and (mark[0].status != "hidden" or admin):
        on_list = ListMark(accounts=mark[1], status=mark[0].status)
    return ItemRead(id=row.id, kind=kind, role=role, value=row.value, display=ent.display(kind, row.value),
                    origin=Origin(row.origin), quote=row.quote, lookups=[_lookup_read(x) for x in lookups],
                    can_look_up=kind in LOOKUP_KINDS, people_search_blocked=ent.people_search_allowed(kind, role),
                    share_blocked=ent.share_allowed(kind, role), shared_by_me=shared_by_me, on_list=on_list)


def _caller_id(items: list[ScamItemModel]) -> str | None:
    found = next((i for i in items if i.kind == Kind.PHONE and i.role == Role.CALLER_ID), None)
    return ent.display(Kind.PHONE, found.value) if found else None


def _facts(call: ScamCallModel, items: list[ScamItemModel], lookups: list[ScamLookupModel], timezone: str) -> CallFacts:
    by_item: dict[str, list[ScamLookupModel]] = {}
    for row in lookups:
        by_item.setdefault(row.item_id, []).append(row)
    facts_items = []
    for item in items:
        ticked = [x for x in by_item.get(item.id, []) if x.in_report and x.status == "ok"]
        findings = [line for x in ticked if not x.people for line in x.lines]
        leads = [people.lead_text(o) for x in ticked if x.people for o in x.data.get("owners", [])]
        facts_items.append(ItemFacts(kind=Kind(item.kind), role=Role(item.role), value=item.value,
                                     findings=findings, leads=leads))
    return CallFacts(called_at=call.called_at, timezone=timezone, claimed_to_be=call.claimed_to_be,
                     asked_for=call.asked_for, call_type=call.call_type, money_lost=call.money_lost,
                     description=call.text, items=facts_items)


async def _detail(session: Any, call: ScamCallModel, user_id: str) -> CallDetail:
    repo = SQLAlchemyScamRepository(session)
    user = await _user(session, user_id)
    items = await repo.items(call.id, user_id)
    lookups = await repo.lookups([i.id for i in items], user_id)
    by_item: dict[str, list[ScamLookupModel]] = {}
    for row in lookups:
        by_item.setdefault(row.item_id, []).append(row)
    reports = build_reports(_facts(call, items, lookups, user.timezone or "UTC"))
    mine = await repo.my_shared_items(user_id, [i.id for i in items])
    marks = await repo.shared_for([(i.kind, i.value) for i in items if Kind(i.kind) in ent.SHAREABLE])
    return CallDetail(
        id=call.id, entered_by=call.entered_by, called_at=call.called_at, caller_id=_caller_id(items),
        claimed_to_be=call.claimed_to_be, item_count=len(items), created_at=call.created_at,
        asked_for=call.asked_for, call_type=call.call_type, money_lost=call.money_lost, text=call.text,
        suggestions=dict(call.suggestions or {}),
        items=[_item_read(i, by_item.get(i.id, []), shared_by_me=i.id in mine, admin=user.is_superuser,
                          mark=marks.get((i.kind, i.value))) for i in items],
        reports=[ReportRead(**r.__dict__) for r in reports],
        cost_usd=round(sum(x.cost_usd for x in lookups) + float((call.suggestions or {}).get("cost_usd", 0)), 4),
    )


def _bad(message: str) -> HTTPException:
    return HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=message)


async def _record_call(session: Any, user_id: str, settings: Any, *, entered_by: str, payload: CallIn) -> ScamCallModel:
    """Store a call with its typed-in items, the items patterns find in its text, and (if asked)
    the model's checked items and suggestions."""
    repo = SQLAlchemyScamRepository(session)
    # Validate everything typed in before writing anything.
    typed: list[tuple[Kind, Role, str]] = []
    try:
        if payload.caller_id:
            typed.append((Kind.PHONE, Role.CALLER_ID, ent.normalize(Kind.PHONE, payload.caller_id)))
        typed.extend((Kind.PHONE, Role.CALLBACK, ent.normalize(Kind.PHONE, n)) for n in payload.callback_numbers)
        for item in payload.items:
            role = item.role if item.kind is Kind.PHONE else Role.MENTIONED
            typed.append((item.kind, role, ent.normalize(item.kind, item.value)))
    except ent.ItemError as exc:
        raise _bad(str(exc)) from exc

    suggestions: dict[str, Any] = {}
    extracted = []
    if payload.extract and payload.text:
        user = await _user(session, user_id)
        api_key = user_api_key(user, settings)
        if not api_key:
            suggestions["note"] = "The text was not read by a model: no OpenAI API key is set up."
        else:
            model_string = settings.scam_extract_model or settings.default_model
            outcome = await run_extraction(payload.text, api_key=api_key, model_string=model_string)
            if outcome.ok:
                extracted = outcome.items
                suggestions.update({
                    "claimed_to_be": outcome.claimed_to_be, "asked_for": outcome.asked_for,
                    "call_type": outcome.call_type, "dropped": outcome.dropped,
                    "model": model_string.split(":", 1)[-1]})
            else:
                suggestions["note"] = outcome.message

    call = await repo.add_call(
        user_id, entered_by=entered_by, called_at=payload.called_at,
        claimed_to_be=payload.claimed_to_be or suggestions.get("claimed_to_be"),
        asked_for=payload.asked_for or suggestions.get("asked_for"),
        call_type=payload.call_type if payload.call_type != "unknown" else suggestions.get("call_type") or "unknown",
        money_lost=payload.money_lost or None, text=payload.text, suggestions=suggestions)

    for kind, role, value in typed:
        await repo.add_item(call.id, user_id, kind=kind.value, role=role.value, value=value, origin=Origin.FORM.value)
    callbacks = {k.value for k in extracted if k.kind is Kind.PHONE and k.role is Role.CALLBACK}
    for kind, value, written in ent.find_items(payload.text):
        role = Role.CALLBACK if kind is Kind.PHONE and value in callbacks else Role.MENTIONED
        await repo.add_item(call.id, user_id, kind=kind.value, role=role.value, value=value,
                            origin=Origin.PATTERN.value, quote=written)
    for item in extracted:
        await repo.add_item(call.id, user_id, kind=item.kind.value, role=item.role.value, value=item.value,
                            origin=Origin.MODEL.value, quote=item.quote)
    return call


# ---------------------------------------------------------------------------
# Routes
# ---------------------------------------------------------------------------


@router.get("/status")
async def scam_status(current_user_id: CurrentUserId, session: SessionDep, settings: SettingsDep) -> StatusRead:
    user = await _user(session, current_user_id)
    today = await SQLAlchemyScamRepository(session).people_searches_since(
        current_user_id, datetime.utcnow() - timedelta(days=1))
    return StatusRead(
        carrier_lookup=bool(settings.twilio_account_sid and settings.twilio_auth_token),
        company_registry=bool(settings.opencorporates_api_token),
        people_search=bool(settings.trestle_api_key) and settings.scam_people_searches_per_day > 0,
        people_searches_per_day=settings.scam_people_searches_per_day, people_searches_today=today,
        transcription=bool(user_api_key(user, settings)))


@router.get("/calls")
async def list_calls(current_user_id: CurrentUserId, session: SessionDep) -> list[CallSummary]:
    repo = SQLAlchemyScamRepository(session)
    out = []
    for call in await repo.calls(current_user_id):
        items = await repo.items(call.id, current_user_id)
        out.append(CallSummary(id=call.id, entered_by=call.entered_by, called_at=call.called_at,
                               caller_id=_caller_id(items), claimed_to_be=call.claimed_to_be,
                               item_count=len(items), created_at=call.created_at))
    return out


@router.post("/calls", status_code=status.HTTP_201_CREATED)
async def create_call(payload: CallIn, current_user_id: CurrentUserId, session: SessionDep,
                      settings: SettingsDep) -> CallDetail:
    if not (payload.text or payload.caller_id or payload.callback_numbers or payload.items):
        raise _bad("Enter at least a number, an item or some notes.")
    call = await _record_call(session, current_user_id, settings, entered_by=payload.entered_by, payload=payload)
    await session.commit()
    return await _detail(session, call, current_user_id)


@router.post("/calls/voicemail", status_code=status.HTTP_201_CREATED)
async def create_from_voicemail(
    current_user_id: CurrentUserId, session: SessionDep, settings: SettingsDep,
    audio: Annotated[UploadFile, File()],
    caller_id: Annotated[str | None, Form(max_length=40)] = None,
    called_at: Annotated[datetime | None, Form()] = None,
) -> CallDetail:
    user = await _user(session, current_user_id)
    api_key = user_api_key(user, settings)
    if not api_key:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST,
                            detail="No OpenAI API key available. Add one under Settings → API key.")
    from agent_system.adapters.outbound.scamcalls.transcribe import MAX_AUDIO_BYTES

    data = await audio.read(MAX_AUDIO_BYTES + 1)
    try:
        text = await transcribe_audio(data, filename=audio.filename or "voicemail", api_key=api_key,
                                      content_type=audio.content_type or "", model=settings.scam_transcribe_model)
    except TranscriptionError as exc:
        raise _bad(str(exc)) from exc
    payload = CallIn(entered_by="paste", caller_id=caller_id or None, called_at=called_at, text=text, extract=True)
    call = await _record_call(session, current_user_id, settings, entered_by="voicemail", payload=payload)
    await session.commit()
    return await _detail(session, call, current_user_id)


@router.get("/calls/{call_id}")
async def get_call(call_id: str, current_user_id: CurrentUserId, session: SessionDep) -> CallDetail:
    call = await SQLAlchemyScamRepository(session).call(call_id, current_user_id)
    if call is None:
        raise _not_found()
    return await _detail(session, call, current_user_id)


@router.patch("/calls/{call_id}")
async def update_call(call_id: str, payload: CallPatch, current_user_id: CurrentUserId,
                      session: SessionDep) -> CallDetail:
    call = await SQLAlchemyScamRepository(session).call(call_id, current_user_id)
    if call is None:
        raise _not_found()
    for name, value in payload.model_dump(exclude_unset=True).items():
        if name == "call_type" and value is None:
            continue
        setattr(call, name, value if name == "called_at" else (value or None))
    call.updated_at = datetime.utcnow()
    await session.commit()
    return await _detail(session, call, current_user_id)


@router.delete("/calls/{call_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_call(call_id: str, current_user_id: CurrentUserId, session: SessionDep) -> None:
    if not await SQLAlchemyScamRepository(session).delete_call(call_id, current_user_id):
        raise _not_found()
    await session.commit()


@router.post("/calls/{call_id}/items", status_code=status.HTTP_201_CREATED)
async def add_item(call_id: str, payload: ItemIn, current_user_id: CurrentUserId, session: SessionDep) -> CallDetail:
    repo = SQLAlchemyScamRepository(session)
    call = await repo.call(call_id, current_user_id)
    if call is None:
        raise _not_found()
    try:
        value = ent.normalize(payload.kind, payload.value)
    except ent.ItemError as exc:
        raise _bad(str(exc)) from exc
    role = payload.role if payload.kind is Kind.PHONE else Role.MENTIONED
    if role is Role.CALLER_ID and any(i.kind == Kind.PHONE and i.role == Role.CALLER_ID
                                      for i in await repo.items(call_id, current_user_id)):
        raise _bad("This call already has a caller ID.")
    if await repo.add_item(call_id, current_user_id, kind=payload.kind.value, role=role.value, value=value,
                           origin=Origin.FORM.value) is None:
        raise _bad("That is already on this call.")
    await session.commit()
    return await _detail(session, call, current_user_id)


@router.delete("/items/{item_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_item(item_id: str, current_user_id: CurrentUserId, session: SessionDep) -> None:
    if not await SQLAlchemyScamRepository(session).delete_item(item_id, current_user_id):
        raise _not_found("Item")
    await session.commit()


@router.post("/items/{item_id}/lookup")
async def look_up_item(item_id: str, current_user_id: CurrentUserId, session: SessionDep,
                       settings: SettingsDep) -> CallDetail:
    """Run the basic lookups for one item (none of which names a private person)."""
    repo = SQLAlchemyScamRepository(session)
    item = await repo.item(item_id, current_user_id)
    if item is None:
        raise _not_found("Item")
    kind = Kind(item.kind)
    if kind not in LOOKUP_KINDS:
        raise _bad("There is nothing to look up for this kind of item; it goes into the reports as it is.")
    for finding in await basic_lookups(kind, item.value, settings):
        await repo.replace_lookup(item.id, current_user_id, provider=finding.provider, people=False,
                                  status=finding.status, lines=finding.lines, data=finding.data, links=finding.links,
                                  cost_usd=finding.cost_usd, in_report=finding.status == "ok")
    await session.commit()
    call = await repo.call(item.call_id, current_user_id)
    return await _detail(session, call, current_user_id)


@router.post("/items/{item_id}/people-search")
async def people_search(item_id: str, payload: PeopleSearchIn, current_user_id: CurrentUserId, session: SessionDep,
                        settings: SettingsDep) -> CallDetail:
    """Reverse-phone lookup on a number the caller gave you. Every rule is checked here, not in the browser."""
    repo = SQLAlchemyScamRepository(session)
    item = await repo.item(item_id, current_user_id)
    if item is None:
        raise _not_found("Item")
    if (why := ent.people_search_allowed(Kind(item.kind), Role(item.role))) is not None:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=why)
    if not payload.acknowledge_spoofing:
        raise _bad("Confirm that you understand the result may name someone unconnected to the scam.")
    if not settings.trestle_api_key or settings.scam_people_searches_per_day <= 0:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST,
                            detail="Reverse-phone lookup is not set up on this server.")
    used = await repo.people_searches_since(current_user_id, datetime.utcnow() - timedelta(days=1))
    if used >= settings.scam_people_searches_per_day:
        raise HTTPException(status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                            detail=f"The limit of {settings.scam_people_searches_per_day} reverse-phone lookups "
                                   "per 24 hours is used up.")
    finding = await reverse_phone(item.value, settings)
    await repo.log_people_search(current_user_id, call_id=item.call_id, number=item.value, role=item.role,
                                 provider=finding.provider, status=finding.status)
    await repo.replace_lookup(item.id, current_user_id, provider=finding.provider, people=True, status=finding.status,
                              lines=finding.lines, data=finding.data, links=finding.links,
                              cost_usd=finding.cost_usd, in_report=False)
    await session.commit()
    call = await repo.call(item.call_id, current_user_id)
    return await _detail(session, call, current_user_id)


@router.put("/lookups/{lookup_id}/in-report")
async def set_in_report(lookup_id: str, payload: InReportIn, current_user_id: CurrentUserId,
                        session: SessionDep) -> CallDetail:
    repo = SQLAlchemyScamRepository(session)
    row = await repo.lookup(lookup_id, current_user_id)
    if row is None:
        raise _not_found("Lookup")
    row.in_report = payload.in_report
    await session.commit()
    item = await repo.item(row.item_id, current_user_id)
    call = await repo.call(item.call_id, current_user_id)
    return await _detail(session, call, current_user_id)


@router.get("/people-search-log")
async def people_search_log(current_user_id: CurrentUserId, session: SessionDep) -> list[LogRead]:
    rows = await SQLAlchemyScamRepository(session).people_search_log(current_user_id)
    return [LogRead(created_at=r.created_at, number=r.number, role=r.role, provider=r.provider, status=r.status,
                    call_id=r.call_id) for r in rows]


# ---------------------------------------------------------------------------
# The shared scam list
# ---------------------------------------------------------------------------


def _entry(row: Any, accounts: int, first: datetime | None, last: datetime | None, mine: set[str]) -> SharedEntry:
    kind = Kind(row.kind)
    return SharedEntry(id=row.id, kind=kind, value=row.value, display=ent.display(kind, row.value),
                       accounts=accounts, first_shared=first, last_shared=last, status=row.status,
                       shared_by_me=row.id in mine)


@router.put("/items/{item_id}/share")
async def share_item(item_id: str, current_user_id: CurrentUserId, session: SessionDep) -> CallDetail:
    """Put a number, site or email the scammer gave out on the list every account can see."""
    repo = SQLAlchemyScamRepository(session)
    item = await repo.item(item_id, current_user_id)
    if item is None:
        raise _not_found("Item")
    if (why := ent.share_allowed(Kind(item.kind), Role(item.role))) is not None:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=why)
    await repo.share(current_user_id, item)
    await session.commit()
    return await _detail(session, await repo.call(item.call_id, current_user_id), current_user_id)


@router.delete("/items/{item_id}/share")
async def unshare_item(item_id: str, current_user_id: CurrentUserId, session: SessionDep) -> CallDetail:
    repo = SQLAlchemyScamRepository(session)
    item = await repo.item(item_id, current_user_id)
    if item is None:
        raise _not_found("Item")
    await repo.unshare(current_user_id, item.id)
    await session.commit()
    return await _detail(session, await repo.call(item.call_id, current_user_id), current_user_id)


@router.get("/shared")
async def shared_list(current_user_id: CurrentUserId, session: SessionDep) -> list[SharedEntry]:
    """The shared list as signed-in accounts see it: pending and approved entries; admins also see hidden ones."""
    repo = SQLAlchemyScamRepository(session)
    user = await _user(session, current_user_id)
    statuses = ("pending", "approved", "hidden") if user.is_superuser else ("pending", "approved")
    mine = await repo.my_shared_ids(current_user_id)
    return [_entry(row, n, first, last, mine) for row, n, first, last in await repo.shared_list(statuses=statuses)
            if n > 0 or user.is_superuser]


@router.put("/shared/{shared_id}/status")
async def review_shared(shared_id: str, payload: StatusIn, admin: RequireSuperuser, session: SessionDep) -> SharedEntry:
    """Admins approve an entry for the public page, hide it, or send it back to pending."""
    repo = SQLAlchemyScamRepository(session)
    row = await repo.shared_entry(shared_id)
    if row is None:
        raise _not_found("Entry")
    row.status = payload.status
    row.reviewed_by = str(admin.user_id)
    row.reviewed_at = datetime.utcnow()
    await session.commit()
    match = next(((r, n, f, last) for r, n, f, last in await repo.shared_list(statuses=(row.status,))
                  if r.id == row.id), (row, 0, None, None))
    return _entry(*match, await repo.my_shared_ids(str(admin.user_id)))


@public_router.get("/scam-list")
async def public_scam_list(session: SessionDep) -> list[PublicEntry]:
    """The public page: approved entries only, with no account information. No sign-in needed."""
    rows = await SQLAlchemyScamRepository(session).shared_list(statuses=("approved",))
    return [PublicEntry(kind=Kind(r.kind), display=ent.display(Kind(r.kind), r.value), accounts=n,
                        first_shared=first, last_shared=last) for r, n, first, last in rows if n > 0]
