"""Scam Calls domain: phone numbers, items found in text, the quote check, the people-search
rule, the extraction filter, what a reverse-phone answer keeps, and the reports."""

from datetime import datetime

import pytest

from agent_system.adapters.outbound.llm.scam_agent import ExtractedItem, Extraction, keep_checked
from agent_system.adapters.outbound.scamcalls.lookups import registered_domain
from agent_system.adapters.outbound.scamcalls.people import lead_text, trim_owner
from agent_system.domain.scamcalls import phones
from agent_system.domain.scamcalls.entities import (
    ItemError,
    Kind,
    Role,
    check_quote,
    domain_of,
    find_items,
    people_search_allowed,
)
from agent_system.domain.scamcalls.reports import CallFacts, ItemFacts, build_reports

VOICEMAIL = (
    "This is Officer Daniel Ross with the Social Security Administration. Your number has been suspended. "
    "Call us back immediately at 888-555-0199 or visit ssa-verify-help.com. Payment is accepted in Target gift "
    "cards. Email cases@ssa-verify-help.com. Your case number is 4417 2290 31."
)


@pytest.mark.parametrize(("text", "expected"), [
    ("(713) 555-0142", "+17135550142"),
    ("713.555.0142", "+17135550142"),
    ("1-713-555-0142", "+17135550142"),
    ("+1 713 555 0142", "+17135550142"),
    ("+44 20 7946 0958", "+442079460958"),
])
def test_normalize_phone(text, expected):
    assert phones.normalize(text) == expected


@pytest.mark.parametrize("text", ["555-0142", "(013) 555-0142", "713-155-0142", "+1 013 555 0142", "hello"])
def test_normalize_rejects(text):
    with pytest.raises(phones.PhoneError):
        phones.normalize(text)


def test_display_and_dashed():
    assert phones.display("+17135550142") == "(713) 555-0142"
    assert phones.dashed("+17135550142") == "713-555-0142"
    assert phones.display("+442079460958") == "+442079460958"


def test_find_items_by_pattern():
    items = find_items(VOICEMAIL)
    assert (Kind.PHONE, "+18885550199") in [(k, v) for k, v, _ in items]
    assert (Kind.WEBSITE, "ssa-verify-help.com") in [(k, v) for k, v, _ in items]
    assert (Kind.EMAIL, "cases@ssa-verify-help.com") in [(k, v) for k, v, _ in items]
    # The case number is not a phone number, and the email's domain is not counted twice as a site.
    assert len([1 for k, _, _ in items if k is Kind.PHONE]) == 1
    assert len([1 for k, _, _ in items if k is Kind.WEBSITE]) == 1


def test_find_items_skips_money_and_complaint_lines():
    items = find_items("They wanted $1,299.00. I called the FTC at 1-877-382-4357. Meet at 3.50 p.m.")
    assert items == []


def test_domain_of():
    assert domain_of("https://www.Secure-Pay.example.com/login?x=1") == "secure-pay.example.com"
    with pytest.raises(ItemError):
        domain_of("voicemail.mp3")
    with pytest.raises(ItemError):
        domain_of("e.g")


def test_check_quote():
    assert check_quote(Kind.PERSON, "Officer Daniel Ross", "This is Officer Daniel Ross with", VOICEMAIL) is None
    assert check_quote(Kind.PHONE, "+18885550199", "Call us back immediately at 888-555-0199", VOICEMAIL) is None
    # Quote not in the text.
    assert check_quote(Kind.PERSON, "Agent Smith", "This is Agent Smith", VOICEMAIL) is not None
    # Real quote, but the value is not in it.
    assert check_quote(Kind.PHONE, "+18885550100", "Call us back immediately at 888-555-0199", VOICEMAIL) is not None
    assert check_quote(Kind.WEBSITE, "ssa.gov", "or visit ssa-verify-help.com", VOICEMAIL) is not None


def test_people_search_rule():
    assert people_search_allowed(Kind.PHONE, Role.CALLER_ID) is not None
    assert people_search_allowed(Kind.PHONE, Role.CALLBACK) is None
    assert people_search_allowed(Kind.PHONE, Role.MENTIONED) is None
    assert people_search_allowed(Kind.PERSON, Role.MENTIONED) is not None
    assert people_search_allowed(Kind.COMPANY, Role.MENTIONED) is not None


def test_keep_checked_drops_invented_items():
    extraction = Extraction(items=[
        ExtractedItem(kind="phone", value="888-555-0199", role="callback",
                      quote="Call us back immediately at 888-555-0199"),
        ExtractedItem(kind="company", value="Social Security Administration",
                      quote="with the Social Security Administration"),
        ExtractedItem(kind="payment", value="Target gift cards", quote="Payment is accepted in Target gift cards"),
        ExtractedItem(kind="website", value="ssa.gov", quote="visit ssa.gov"),                        # invented
        ExtractedItem(kind="phone", value="888-555-0100", quote="Call us back immediately at 888-555-0199"),  # wrong
        ExtractedItem(kind="phone", value="(888) 555-0199", quote="at 888-555-0199"),                 # repeat
    ])
    kept, dropped = keep_checked(extraction, VOICEMAIL)
    assert [(k.kind, k.value, k.role) for k in kept] == [
        (Kind.PHONE, "+18885550199", Role.CALLBACK),
        (Kind.COMPANY, "Social Security Administration", Role.MENTIONED),
        (Kind.PAYMENT, "Target gift cards", Role.MENTIONED),
    ]
    assert {d["value"] for d in dropped} == {"ssa.gov", "888-555-0100"}


def test_trim_owner_drops_everything_sensitive():
    owner = {
        "id": "Person.1", "name": "Pat Example", "firstname": "Pat", "lastname": "Example",
        "alternate_names": ["P. Example"], "age_range": "45-49", "gender": "F", "type": "Person",
        "link_to_phone_start_date": "2024-03-01", "industry": None,
        "current_addresses": [{"street_line_1": "12 Elm St", "city": "Austin", "postal_code": "78701",
                               "state_code": "TX", "lat_long": {"latitude": 30.2, "longitude": -97.7}}],
    }
    kept = trim_owner(owner)
    assert kept == {"name": "Pat Example", "type": "Person", "city": "Austin", "state": "TX", "industry": [],
                    "linked_since": "2024-03-01"}
    text = lead_text(kept)
    assert "Elm" not in text
    assert "78701" not in text
    assert "45" not in text
    assert text == "Pat Example (person) in Austin, TX linked to the number since 2024-03-01"


def test_registered_domain():
    assert registered_domain("secure.ssa-verify-help.com") == "ssa-verify-help.com"
    assert registered_domain("pay.example.co.uk") == "example.co.uk"


def _facts(**overrides) -> CallFacts:
    base = {
        "called_at": datetime(2026, 12, 1, 14, 5), "timezone": "America/Chicago", "claimed_to_be": "Social Security",
        "asked_for": "gift cards", "call_type": "live", "money_lost": None,
        "description": "They said my SSN was suspended.",
        "items": [
            ItemFacts(Kind.PHONE, Role.CALLER_ID, "+17135550142", findings=["Line type: VoIP."]),
            ItemFacts(Kind.PHONE, Role.CALLBACK, "+18885550199", leads=["Pat Example (person) in Austin, TX"]),
            ItemFacts(Kind.WEBSITE, Role.MENTIONED, "ssa-verify-help.com", findings=["Registered 2026-11-20."]),
        ],
    }
    base.update(overrides)
    return CallFacts(**base)


def test_reports_cover_the_agencies_and_keep_leads_out_of_the_fcc_and_carrier():
    reports = {r.key: r for r in build_reports(_facts())}
    assert {"ftc", "fcc", "carrier", "state_ag", "abuse:ssa-verify-help.com"} <= set(reports)
    assert "ic3" not in reports                                   # no money, no payment item
    assert "Caller ID shown: (713) 555-0142" in reports["ftc"].body
    assert "Callback number they gave: (888) 555-0199" in reports["ftc"].body
    assert "Unverified reverse-phone lookup: Pat Example" in reports["ftc"].body
    assert "Unverified reverse-phone lookup: Pat Example" in reports["state_ag"].body
    for key in ("fcc", "carrier", "abuse:ssa-verify-help.com"):
        assert "Pat Example" not in reports[key].body
    assert reports["carrier"].body == "call\n(713) 555-0142\n"
    assert "Monday December 1, 2026 at 2:05 PM (America/Chicago)" not in reports["ftc"].body  # Dec 1 2026 is a Tuesday
    assert "Tuesday December 1, 2026 at 2:05 PM (America/Chicago)" in reports["ftc"].body


def test_ic3_when_payment_asked():
    facts = _facts(items=[ItemFacts(Kind.PAYMENT, Role.MENTIONED, "Target gift cards")])
    assert "ic3" in {r.key for r in build_reports(facts)}
    assert "ic3" in {r.key for r in build_reports(_facts(items=[], money_lost="$500"))}


async def test_web_mentions_keeps_exact_matches_and_drops_people_search_sites(monkeypatch):
    from agent_system.adapters.outbound.scamcalls import lookups

    rows = [
        {"title": "888-555-0199 reported as SSA scam", "href": "https://complaints.example/888", "body": ""},
        {"title": "800-555-0199 robocaller", "href": "https://complaints.example/800", "body": "toll free"},
        {"title": "(888) 555-0199 Phone Number | Pat Example", "href": "https://www.whitepages.com/phone/1",
         "body": "Owner: Pat Example, Austin"},
        {"title": "Who called me?", "href": "https://forum.example/t/1", "body": "they called from (888) 555-0199"},
    ]
    monkeypatch.setattr(lookups, "_search", lambda query, limit: rows)
    found = await lookups.web_mentions("888-555-0199 scam", must_show=lookups.phone_digits("+18885550199"))
    assert [link["url"] for link in found.links] == ["https://complaints.example/888", "https://forum.example/t/1"]
    assert found.data["people_search_sites_skipped"] == 1
    assert lookups.phone_search_text("+18885550199") == "888-555-0199 scam"


def test_share_rule():
    from agent_system.domain.scamcalls.entities import share_allowed

    assert share_allowed(Kind.PHONE, Role.CALLBACK) is None
    assert share_allowed(Kind.PHONE, Role.MENTIONED) is None
    assert share_allowed(Kind.WEBSITE, Role.MENTIONED) is None
    assert share_allowed(Kind.EMAIL, Role.MENTIONED) is None
    for kind in (Kind.PERSON, Kind.COMPANY, Kind.PAYMENT):
        assert share_allowed(kind, Role.MENTIONED) is not None
    assert share_allowed(Kind.PHONE, Role.CALLER_ID) is not None
