"""Scam Calls API: log a call three ways, look items up, the people-search rules, reports, and
that one user's calls are invisible to another.

The extraction model, transcription, every lookup service and the reverse-phone API are
replaced with recorders; the routes, the repository and the database are real.
"""

from types import SimpleNamespace

import pytest
from starlette.testclient import TestClient

from agent_system.adapters.inbound.api import create_app
from agent_system.adapters.inbound.api.routes import scamcalls as scam_routes
from agent_system.adapters.outbound.llm.scam_agent import (
    ExtractedItem,
    Extraction,
    ExtractionOutcome,
    keep_checked,
)
from agent_system.adapters.outbound.scamcalls.lookups import Finding
from agent_system.adapters.outbound.scamcalls.people import trim_owner
from agent_system.composition_root.config import Settings
from tests.unit.scamcalls.test_items_and_reports import VOICEMAIL

pytestmark = pytest.mark.e2e

API = "/api/v1"
PASSWORD = "correct-horse-battery"


def _bearer(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture
def world(tmp_path, monkeypatch):
    from agent_system.composition_root.config import get_settings

    monkeypatch.setenv("OPENAI_API_KEY", "sk-test")
    get_settings.cache_clear()
    settings = Settings(openai_api_key="sk-test", database_url=f"sqlite+aiosqlite:///{tmp_path / 'scam.db'}",
                        debug=False, trestle_api_key="trestle-test", scam_people_searches_per_day=2)
    calls = SimpleNamespace(extract=[], transcribe=[], lookups=[], people=[])

    async def fake_extract(text, *, api_key, model_string):
        calls.extract.append(text)
        extraction = Extraction(
            items=[
                ExtractedItem(kind="phone", value="888-555-0199", role="callback",
                              quote="Call us back immediately at 888-555-0199"),
                ExtractedItem(kind="company", value="Social Security Administration",
                              quote="with the Social Security Administration"),
                ExtractedItem(kind="person", value="Agent Smith", quote="This is Agent Smith"),   # not in the text
            ],
            claimed_to_be="Social Security Administration", asked_for="gift cards", call_type="recorded")
        kept, dropped = keep_checked(extraction, text)
        return ExtractionOutcome(ok=True, items=kept, dropped=dropped, claimed_to_be=extraction.claimed_to_be,
                                 asked_for=extraction.asked_for, call_type=extraction.call_type)

    async def fake_transcribe(audio, *, filename, content_type, api_key, model):
        calls.transcribe.append((len(audio), content_type, model))
        return VOICEMAIL

    async def fake_lookups(kind, value, settings):
        calls.lookups.append((kind.value, value))
        return [Finding("fcc_complaints", "ok", [f"12 FCC complaints name {value}."]),
                Finding("web_mentions", "nothing", ["No web pages found."])]

    async def fake_reverse(number, settings):
        calls.people.append(number)
        owner = trim_owner({"name": "Pat Example", "type": "Person",
                            "current_addresses": [{"street_line_1": "12 Elm St", "city": "Austin", "state_code": "TX"}]})
        return Finding("reverse_phone", "ok", ["Pat Example (person) in Austin, TX"], {"owners": [owner]}, cost_usd=0.07)

    monkeypatch.setattr(scam_routes, "run_extraction", fake_extract)
    monkeypatch.setattr(scam_routes, "transcribe_audio", fake_transcribe)
    monkeypatch.setattr(scam_routes, "basic_lookups", fake_lookups)
    monkeypatch.setattr(scam_routes, "reverse_phone", fake_reverse)

    with TestClient(create_app(settings)) as client:
        boot = client.post(f"{API}/auth/bootstrap", json={"email": "alice@example.com", "password": PASSWORD})
        assert boot.status_code == 200, boot.text
        alice = boot.json()["access_token"]
        made = client.post(f"{API}/auth/register", json={"email": "mallory@example.com", "password": PASSWORD},
                           headers=_bearer(alice))
        assert made.status_code == 201, made.text
        mallory = client.post(f"{API}/auth/login",
                              json={"email": "mallory@example.com", "password": PASSWORD}).json()["access_token"]
        yield SimpleNamespace(client=client, alice=_bearer(alice), mallory=_bearer(mallory), calls=calls)
    get_settings.cache_clear()


def _paste(world) -> dict:
    r = world.client.post(f"{API}/scamcalls/calls", headers=world.alice, json={
        "entered_by": "paste", "caller_id": "(713) 555-0142", "called_at": "2026-12-01T14:05:00", "text": VOICEMAIL})
    assert r.status_code == 201, r.text
    return r.json()


def _item(call: dict, kind: str, role: str | None = None) -> dict:
    return next(i for i in call["items"] if i["kind"] == kind and (role is None or i["role"] == role))


def test_paste_finds_items_with_their_origin(world):
    call = _paste(world)
    assert world.calls.extract == [VOICEMAIL]
    found = {(i["kind"], i["value"], i["role"], i["origin"]) for i in call["items"]}
    assert ("phone", "+17135550142", "caller_id", "form") in found
    assert ("phone", "+18885550199", "callback", "pattern") in found          # pattern found it, model said callback
    assert ("website", "ssa-verify-help.com", "mentioned", "pattern") in found
    assert ("email", "cases@ssa-verify-help.com", "mentioned", "pattern") in found
    assert ("company", "Social Security Administration", "mentioned", "model") in found
    assert not any(i["value"] == "Agent Smith" for i in call["items"])
    assert call["suggestions"]["dropped"][0]["value"] == "Agent Smith"
    assert call["claimed_to_be"] == "Social Security Administration"             # empty field filled by the suggestion
    assert call["call_type"] == "recorded"
    assert call["caller_id"] == "(713) 555-0142"
    assert {"ftc", "fcc", "carrier", "state_ag"} <= {r["key"] for r in call["reports"]}


def test_form_validates_numbers(world):
    r = world.client.post(f"{API}/scamcalls/calls", headers=world.alice,
                          json={"caller_id": "555-0142", "text": ""})
    assert r.status_code == 422
    assert "not a valid" in r.json()["detail"]
    r = world.client.post(f"{API}/scamcalls/calls", headers=world.alice, json={"text": ""})
    assert r.status_code == 422


def test_voicemail_upload(world):
    r = world.client.post(f"{API}/scamcalls/calls/voicemail", headers=world.alice,
                          files={"audio": ("vm.mp3", b"ID3fake-audio", "audio/mpeg")},
                          data={"caller_id": "713-555-0142"})
    assert r.status_code == 201, r.text
    call = r.json()
    assert call["entered_by"] == "voicemail"
    assert call["text"] == VOICEMAIL
    assert world.calls.transcribe == [(13, "audio/mpeg", "gpt-4o-transcribe")]
    assert _item(call, "phone", "callback")["value"] == "+18885550199"


def test_lookup_and_report_ticks(world):
    call = _paste(world)
    site = _item(call, "website")
    r = world.client.post(f"{API}/scamcalls/items/{site['id']}/lookup", headers=world.alice)
    assert r.status_code == 200, r.text
    looked = _item(r.json(), "website")
    assert [x["provider"] for x in looked["lookups"]] == ["fcc_complaints", "web_mentions"]
    ok = looked["lookups"][0]
    assert ok["in_report"] is True
    assert looked["lookups"][1]["in_report"] is False   # only findings start ticked
    ftc = next(x for x in r.json()["reports"] if x["key"] == "ftc")
    assert "12 FCC complaints name ssa-verify-help.com." in ftc["body"]
    r = world.client.put(f"{API}/scamcalls/lookups/{ok['id']}/in-report", headers=world.alice, json={"in_report": False})
    ftc = next(x for x in r.json()["reports"] if x["key"] == "ftc")
    assert "12 FCC complaints" not in ftc["body"]
    # Payment methods and names have nothing to look up.
    company_like = world.client.post(f"{API}/scamcalls/calls/{call['id']}/items", headers=world.alice,
                                     json={"kind": "payment", "value": "Bitcoin"}).json()
    payment = _item(company_like, "payment")
    assert payment["can_look_up"] is False
    assert world.client.post(f"{API}/scamcalls/items/{payment['id']}/lookup", headers=world.alice).status_code == 422


def test_people_search_refuses_the_caller_id(world):
    call = _paste(world)
    caller = _item(call, "phone", "caller_id")
    assert caller["people_search_blocked"]
    r = world.client.post(f"{API}/scamcalls/items/{caller['id']}/people-search", headers=world.alice,
                          json={"acknowledge_spoofing": True})
    assert r.status_code == 403
    assert world.calls.people == []
    company = _item(call, "company")
    r = world.client.post(f"{API}/scamcalls/items/{company['id']}/people-search", headers=world.alice,
                          json={"acknowledge_spoofing": True})
    assert r.status_code == 403


def test_people_search_needs_the_acknowledgement_and_is_capped_and_logged(world):
    call = _paste(world)
    callback = _item(call, "phone", "callback")
    url = f"{API}/scamcalls/items/{callback['id']}/people-search"
    assert world.client.post(url, headers=world.alice, json={}).status_code == 422
    assert world.calls.people == []

    r = world.client.post(url, headers=world.alice, json={"acknowledge_spoofing": True})
    assert r.status_code == 200, r.text
    lead = next(x for x in _item(r.json(), "phone", "callback")["lookups"] if x["people"])
    assert lead["in_report"] is False                                    # leads start unticked
    assert lead["lines"] == ["Pat Example (person) in Austin, TX"]
    reports = {x["key"]: x["body"] for x in r.json()["reports"]}
    assert not any("Pat Example" in body for body in reports.values())

    r = world.client.put(f"{API}/scamcalls/lookups/{lead['id']}/in-report", headers=world.alice, json={"in_report": True})
    reports = {x["key"]: x["body"] for x in r.json()["reports"]}
    assert "Unverified reverse-phone lookup: Pat Example (person) in Austin, TX" in reports["ftc"]
    assert "Pat Example" in reports["state_ag"]
    assert "Pat Example" not in reports["fcc"]
    assert "Pat Example" not in reports["carrier"]
    assert not any("Elm" in body for body in reports.values())

    assert world.client.post(url, headers=world.alice, json={"acknowledge_spoofing": True}).status_code == 200
    capped = world.client.post(url, headers=world.alice, json={"acknowledge_spoofing": True})
    assert capped.status_code == 429
    assert world.calls.people == ["+18885550199", "+18885550199"]

    # The log outlives the call.
    assert world.client.delete(f"{API}/scamcalls/calls/{call['id']}", headers=world.alice).status_code == 204
    log = world.client.get(f"{API}/scamcalls/people-search-log", headers=world.alice).json()
    assert [(x["number"], x["role"]) for x in log] == [("+18885550199", "callback")] * 2
    status = world.client.get(f"{API}/scamcalls/status", headers=world.alice).json()
    assert status["people_searches_today"] == 2
    assert status["people_search"] is True


def test_another_user_sees_nothing(world):
    call = _paste(world)
    item = _item(call, "phone", "callback")
    m = world.mallory
    assert world.client.get(f"{API}/scamcalls/calls", headers=m).json() == []
    assert world.client.get(f"{API}/scamcalls/calls/{call['id']}", headers=m).status_code == 404
    assert world.client.patch(f"{API}/scamcalls/calls/{call['id']}", headers=m, json={"money_lost": "x"}).status_code == 404
    assert world.client.post(f"{API}/scamcalls/calls/{call['id']}/items", headers=m,
                             json={"kind": "person", "value": "x"}).status_code == 404
    assert world.client.post(f"{API}/scamcalls/items/{item['id']}/lookup", headers=m).status_code == 404
    assert world.client.post(f"{API}/scamcalls/items/{item['id']}/people-search", headers=m,
                             json={"acknowledge_spoofing": True}).status_code == 404
    assert world.client.delete(f"{API}/scamcalls/items/{item['id']}", headers=m).status_code == 404
    assert world.client.delete(f"{API}/scamcalls/calls/{call['id']}", headers=m).status_code == 404
    assert world.client.get(f"{API}/scamcalls/people-search-log", headers=m).json() == []
    assert world.calls.people == []
    assert world.calls.lookups == []
    assert world.client.get(f"{API}/scamcalls/calls/{call['id']}", headers=world.alice).status_code == 200


def test_edit_and_delete(world):
    call = _paste(world)
    r = world.client.patch(f"{API}/scamcalls/calls/{call['id']}", headers=world.alice,
                           json={"money_lost": "$200 in gift cards", "claimed_to_be": ""})
    assert r.status_code == 200
    assert r.json()["money_lost"] == "$200 in gift cards"
    assert r.json()["claimed_to_be"] is None
    assert "ic3" in {x["key"] for x in r.json()["reports"]}
    item = _item(call, "website")
    assert world.client.delete(f"{API}/scamcalls/items/{item['id']}", headers=world.alice).status_code == 204
    after = world.client.get(f"{API}/scamcalls/calls/{call['id']}", headers=world.alice).json()
    assert not any(i["kind"] == "website" for i in after["items"])
    dup = world.client.post(f"{API}/scamcalls/calls/{call['id']}/items", headers=world.alice,
                            json={"kind": "phone", "value": "888 555 0199", "role": "callback"})
    assert dup.status_code == 422
    second_caller = world.client.post(f"{API}/scamcalls/calls/{call['id']}/items", headers=world.alice,
                                      json={"kind": "phone", "value": "281 555 0100", "role": "caller_id"})
    assert second_caller.status_code == 422


def _mallory_call(world) -> dict:
    r = world.client.post(f"{API}/scamcalls/calls", headers=world.mallory, json={
        "entered_by": "form", "caller_id": "(281) 555-0100", "callback_numbers": ["888-555-0199"], "extract": False})
    assert r.status_code == 201, r.text
    return r.json()


def test_share_rules(world):
    call = _paste(world)
    for kind, role in (("phone", "caller_id"), ("company", None), ("payment", None)):
        item = _item(call, kind, role) if kind != "payment" else None
        if item is None:
            continue
        assert item["share_blocked"]
        r = world.client.put(f"{API}/scamcalls/items/{item['id']}/share", headers=world.alice)
        assert r.status_code == 403
    assert world.client.get(f"{API}/scamcalls/shared", headers=world.alice).json() == []
    # Someone else's item cannot be shared or withdrawn.
    callback = _item(call, "phone", "callback")
    assert world.client.put(f"{API}/scamcalls/items/{callback['id']}/share", headers=world.mallory).status_code == 404


def test_shared_list_counts_accounts_and_flags_repeat_reports(world):
    call = _paste(world)
    callback = _item(call, "phone", "callback")
    r = world.client.put(f"{API}/scamcalls/items/{callback['id']}/share", headers=world.alice)
    assert r.status_code == 200, r.text
    mine = _item(r.json(), "phone", "callback")
    assert mine["shared_by_me"] is True
    assert mine["on_list"] == {"accounts": 1, "status": "pending"}
    # Sharing twice does not count twice.
    world.client.put(f"{API}/scamcalls/items/{callback['id']}/share", headers=world.alice)

    # Mallory logs the same callback number: her call shows it is already on the list.
    theirs = _mallory_call(world)
    seen = _item(theirs, "phone", "callback")
    assert seen["on_list"] == {"accounts": 1, "status": "pending"}
    assert seen["shared_by_me"] is False
    world.client.put(f"{API}/scamcalls/items/{seen['id']}/share", headers=world.mallory)

    listed = world.client.get(f"{API}/scamcalls/shared", headers=world.mallory).json()
    assert [(e["value"], e["accounts"], e["status"], e["shared_by_me"]) for e in listed] == [
        ("+18885550199", 2, "pending", True)]
    # Pending entries are not public.
    assert world.client.get(f"{API}/public/scam-list").json() == []

    # Withdrawing lowers the count; the last withdrawal removes the entry.
    world.client.delete(f"{API}/scamcalls/items/{seen['id']}/share", headers=world.mallory)
    assert world.client.get(f"{API}/scamcalls/shared", headers=world.alice).json()[0]["accounts"] == 1
    world.client.delete(f"{API}/scamcalls/calls/{call['id']}", headers=world.alice)     # deleting the call withdraws
    assert world.client.get(f"{API}/scamcalls/shared", headers=world.alice).json() == []


def test_review_and_public_page(world):
    call = _paste(world)
    site = _item(call, "website")
    world.client.put(f"{API}/scamcalls/items/{site['id']}/share", headers=world.alice)
    entry = world.client.get(f"{API}/scamcalls/shared", headers=world.alice).json()[0]

    # Only an admin reviews. Alice bootstrapped the app, so she is the admin; Mallory is not.
    assert world.client.put(f"{API}/scamcalls/shared/{entry['id']}/status", headers=world.mallory,
                            json={"status": "approved"}).status_code == 403
    r = world.client.put(f"{API}/scamcalls/shared/{entry['id']}/status", headers=world.alice, json={"status": "approved"})
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "approved"

    public = world.client.get(f"{API}/public/scam-list")             # no sign-in
    assert public.status_code == 200
    assert public.json()[0]["display"] == "ssa-verify-help.com"
    assert public.json()[0]["accounts"] == 1
    assert set(public.json()[0]) == {"kind", "display", "accounts", "first_shared", "last_shared"}

    # Hidden: gone from the public page and from non-admins, and sharing it again does not bring it back.
    world.client.put(f"{API}/scamcalls/shared/{entry['id']}/status", headers=world.alice, json={"status": "hidden"})
    assert world.client.get(f"{API}/public/scam-list").json() == []
    assert world.client.get(f"{API}/scamcalls/shared", headers=world.mallory).json() == []
    world.client.delete(f"{API}/scamcalls/items/{site['id']}/share", headers=world.alice)
    world.client.put(f"{API}/scamcalls/items/{site['id']}/share", headers=world.alice)
    admin_view = world.client.get(f"{API}/scamcalls/shared", headers=world.alice).json()
    assert [(e["value"], e["status"]) for e in admin_view] == [("ssa-verify-help.com", "hidden")]
