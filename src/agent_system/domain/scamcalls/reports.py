"""The complaints to file about a scam call, written from the call's data by code.

No model writes a report. Every sentence is a template filled from what you entered, what a
pattern or a checked model extraction found in the call's text, and the lookup findings you
left ticked. Nothing is sent anywhere: each report is text to paste into the official form,
with the form's address.

Reverse-phone (people-search) results are leads, not facts. They appear only in reports that
go to an agency (FTC, state attorney general, IC3), only when you ticked them, and always
labelled as an unverified lookup result.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime

from agent_system.domain.scamcalls.entities import Kind, Role
from agent_system.domain.scamcalls.phones import display


@dataclass(frozen=True)
class ItemFacts:
    kind: Kind
    role: Role
    value: str
    findings: list[str] = field(default_factory=list)   # ticked basic lookup lines
    leads: list[str] = field(default_factory=list)      # ticked people-search lines


@dataclass(frozen=True)
class CallFacts:
    called_at: datetime | None
    timezone: str
    claimed_to_be: str | None
    asked_for: str | None
    call_type: str            # live | recorded | unknown
    money_lost: str | None
    description: str          # the person's own notes or the transcript
    items: list[ItemFacts]


@dataclass(frozen=True)
class Report:
    key: str
    title: str
    where: str        # the official form or address
    how: str          # one or two lines on how to file it
    body: str


def _when(facts: CallFacts) -> str:
    if facts.called_at is None:
        return "Date and time: not recorded"
    return f"Date and time: {facts.called_at:%A %B %-d, %Y at %-I:%M %p} ({facts.timezone})"


def _of(facts: CallFacts, kind: Kind, role: Role | None = None) -> list[ItemFacts]:
    return [i for i in facts.items if i.kind is kind and (role is None or i.role is role)]


def _shown(item: ItemFacts) -> str:
    return display(item.value) if item.kind is Kind.PHONE else item.value


def _caller_id(facts: CallFacts) -> str:
    found = _of(facts, Kind.PHONE, Role.CALLER_ID)
    return _shown(found[0]) if found else "not shown / unknown"


def _call_type(facts: CallFacts) -> str:
    return {"live": "a live person", "recorded": "a prerecorded message (robocall)"}.get(
        facts.call_type, "unknown (live or recorded not noted)")


def _item_lines(facts: CallFacts, *, leads: bool) -> list[str]:
    labels = {
        (Kind.PHONE, Role.CALLER_ID): "Caller ID shown",
        (Kind.PHONE, Role.CALLBACK): "Callback number they gave",
        (Kind.PHONE, Role.MENTIONED): "Other number mentioned",
    }
    names = {Kind.COMPANY: "Company or agency they named", Kind.PERSON: "Name they gave",
             Kind.WEBSITE: "Website they gave", Kind.EMAIL: "Email address they gave",
             Kind.PAYMENT: "Payment method they asked for"}
    lines: list[str] = []
    for item in facts.items:
        label = labels.get((item.kind, item.role)) or names[item.kind]
        lines.append(f"- {label}: {_shown(item)}")
        lines.extend(f"    · {finding}" for finding in item.findings)
        if leads:
            lines.extend(f"    · Unverified reverse-phone lookup: {lead}" for lead in item.leads)
    return lines


def _narrative(facts: CallFacts) -> list[str]:
    lines = [_when(facts), f"Caller ID shown: {_caller_id(facts)}", f"The call was {_call_type(facts)}."]
    if facts.claimed_to_be:
        lines.append(f"The caller claimed to be: {facts.claimed_to_be}")
    if facts.asked_for:
        lines.append(f"They asked for: {facts.asked_for}")
    lines.append(f"Money lost: {facts.money_lost}" if facts.money_lost else "Money lost: none")
    return lines


def _description(facts: CallFacts, limit: int = 3000) -> list[str]:
    text = facts.description.strip()
    if not text:
        return []
    if len(text) > limit:
        text = text[:limit].rstrip() + " […]"
    return ["", "What happened, in my words / the voicemail transcript:", text]


def _join(*parts: list[str]) -> str:
    return "\n".join(line for part in parts for line in part).strip() + "\n"


def build_reports(facts: CallFacts) -> list[Report]:
    """The reports that fit this call, most important first."""
    reports: list[Report] = []
    details = ["", "Details:", *_item_lines(facts, leads=True)] if facts.items else []
    plain_details = ["", "Details:", *_item_lines(facts, leads=False)] if facts.items else []

    reports.append(Report(
        key="ftc", title="FTC: ReportFraud", where="https://reportfraud.ftc.gov/",
        how="Choose the closest category (impersonator, prize, tech support…), then paste this into the "
            "description box. The FTC shares reports with law enforcement.",
        body=_join(["I received a scam phone call.", ""], _narrative(facts), details, _description(facts)),
    ))
    reports.append(Report(
        key="fcc", title="FCC: unwanted calls complaint", where="https://consumercomplaints.fcc.gov/hc/en-us",
        how="Choose Phone → Unwanted Calls. The form asks for the caller ID number and any callback "
            "number separately; both are listed below.",
        body=_join(["Unwanted scam call.", ""], _narrative(facts), plain_details, _description(facts, 1500)),
    ))
    reports.append(Report(
        key="carrier", title="Your phone carrier (7726)", where="sms:7726",
        how="Text the word \"call\" to 7726 (SPAM); when asked, reply with the caller ID number. Works on "
            "AT&T, T-Mobile and Verizon. Also block the number in your phone app.",
        body=f"call\n{_caller_id(facts)}\n",
    ))
    reports.append(Report(
        key="state_ag", title="Your state attorney general", where="https://www.naag.org/find-my-ag/",
        how="Find your state's consumer-protection complaint form from this list and paste this into it.",
        body=_join(["Scam phone call report.", ""], _narrative(facts), details, _description(facts)),
    ))
    if facts.money_lost or _of(facts, Kind.PAYMENT):
        reports.append(Report(
            key="ic3", title="FBI: IC3", where="https://www.ic3.gov/",
            how="File here if you paid or were asked to pay, especially by gift card, wire, crypto or a payment "
                "app. Also call your bank or card issuer right away if money left your account.",
            body=_join(["Phone scam, payment requested.", ""], _narrative(facts), details, _description(facts)),
        ))
    for site in _of(facts, Kind.WEBSITE):
        reports.append(Report(
            key=f"abuse:{site.value}", title=f"Abuse report: {site.value}",
            where="the registrar's and host's abuse addresses in this site's lookup",
            how="Email this to the abuse addresses found by the website lookup. Registrars and hosts can take "
                "a scam site down.",
            body=_join(
                [f"Subject: Phone scam using {site.value}", "",
                 f"The domain {site.value} was given to me during a scam phone call as part of the fraud.", ""],
                _narrative(facts), _description(facts, 1500)),
        ))
    return reports
