"""The things a scam call gave away, where each came from, and what may be looked up.

An *item* is one phone number, company, person's name, website, email address or payment
method connected to a call. Each records:

* `role`: for phone numbers, whether it is the **caller ID** shown on your phone, a
  **callback** number the caller asked you to call, or one merely **mentioned**. The
  difference matters: caller ID is trivially spoofed, so it often belongs to someone who had
  nothing to do with the call. A callback number is one the scammer has to answer.
* `origin`: typed into the form by you, found in the text by a pattern (`find_items`), or
  pulled out by the model. A model item is kept only if its `quote` is found word for word in
  the call's text and the value is found inside that quote (`check_quote`), so the model
  cannot add a number, name or site that is not in what you wrote or what was said.

`people_search_allowed` is the one rule for reverse-phone lookups on private individuals.
"""

from __future__ import annotations

import re
from enum import StrEnum
from urllib.parse import urlsplit

from agent_system.domain.scamcalls import phones


class Kind(StrEnum):
    PHONE = "phone"
    COMPANY = "company"
    PERSON = "person"
    WEBSITE = "website"
    EMAIL = "email"
    PAYMENT = "payment"


class Role(StrEnum):
    CALLER_ID = "caller_id"     # the number shown on the phone: often spoofed
    CALLBACK = "callback"       # a number the caller asked you to call back
    MENTIONED = "mentioned"     # anything else


class Origin(StrEnum):
    FORM = "form"
    PATTERN = "pattern"
    MODEL = "model"


_URL = re.compile(r"\b((?:https?://)?(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,24}(?:/[^\s<>\"')]*)?)",
                  re.IGNORECASE)
_EMAIL = re.compile(r"\b[a-z0-9._%+-]+@((?:[a-z0-9-]+\.)+[a-z]{2,24})\b", re.IGNORECASE)
# Common words with a dot that are not sites ("e.g", "a.m"), and file names.
_NOT_SITES = {"e.g", "i.e", "a.m", "p.m", "u.s", "etc"}
_FILE_ENDINGS = (".mp3", ".wav", ".m4a", ".pdf", ".jpg", ".png", ".txt", ".doc", ".docx")

FREE_MAIL = {"gmail.com", "yahoo.com", "outlook.com", "hotmail.com", "aol.com", "icloud.com", "proton.me",
             "protonmail.com", "live.com", "msn.com", "gmx.com", "mail.com", "yandex.com", "zoho.com"}


class ItemError(ValueError):
    """A value that is not a usable item of its kind."""


def domain_of(text: str) -> str:
    """The host name of a website written with or without a scheme, lowercased, without "www."."""
    raw = text.strip().rstrip(".,;:!?")
    if "://" not in raw:
        raw = "http://" + raw
    host = (urlsplit(raw).hostname or "").lower().rstrip(".")
    if host.startswith("www."):
        host = host[4:]
    if "." not in host or not re.fullmatch(r"[a-z0-9.-]+", host) or host in _NOT_SITES:
        raise ItemError(f"{text!r} is not a website.")
    if host.endswith(_FILE_ENDINGS):
        raise ItemError(f"{text!r} is a file name, not a website.")
    return host


def normalize(kind: Kind, value: str) -> str:
    """The stored form of a value: E.164 for phones, the host for websites, lowercase email,
    collapsed spaces for names. Raises `ItemError` when it is not one."""
    text = " ".join(value.split())
    if not text:
        raise ItemError("Empty value.")
    if kind is Kind.PHONE:
        try:
            return phones.normalize(text)
        except phones.PhoneError as exc:
            raise ItemError(str(exc)) from exc
    if kind is Kind.WEBSITE:
        return domain_of(text)
    if kind is Kind.EMAIL:
        if not _EMAIL.fullmatch(text):
            raise ItemError(f"{value!r} is not an email address.")
        return text.lower()
    if len(text) > 200:
        raise ItemError("Too long.")
    return text


def display(kind: Kind, value: str) -> str:
    return phones.display(value) if kind is Kind.PHONE else value


def find_items(text: str) -> list[tuple[Kind, str, str]]:
    """Phone numbers, websites and email addresses written in the text, as (kind, value, as written).

    Found by patterns, not a model, so these are exactly what is in the text. Names,
    companies and payment methods need reading and are left to the model.
    """
    items: list[tuple[Kind, str, str]] = []
    for number, written in phones.find_numbers(text):
        items.append((Kind.PHONE, number, written))
    emails: set[str] = set()
    for match in _EMAIL.finditer(text):
        address = match.group(0).lower()
        if address not in emails:
            emails.add(address)
            items.append((Kind.EMAIL, address, match.group(0)))
    without_emails = _EMAIL.sub(" ", text)
    sites: set[str] = set()
    for match in _URL.finditer(without_emails):
        written = match.group(1)
        try:
            host = domain_of(written)
        except ItemError:
            continue
        # A bare "word.word" is only a site if its last part is a real-looking top-level domain
        # and it is not a number like "3.50".
        if "://" not in written and not written.lower().startswith("www.") and not re.search(
                r"\.(com|net|org|info|biz|co|us|io|online|site|xyz|top|shop|support|help|pro|app|live|"
                r"store|services|center|gov|edu|me|cc|ca|uk|in)$", host):
            continue
        if host not in sites:
            sites.add(host)
            items.append((Kind.WEBSITE, host, written.rstrip(".,;:!?")))
    return items


def _squash(text: str) -> str:
    return " ".join(text.lower().split())


def check_quote(kind: Kind, value: str, quote: str, source: str) -> str | None:
    """Why a model-extracted item cannot be kept, or None when it can.

    The quote must appear in the source word for word (case and spacing aside), and the value
    must be in the quote: for a phone number its digits, for a website its host, for anything
    else the words themselves.
    """
    if not quote.strip():
        return "no quote given"
    if _squash(quote) not in _squash(source):
        return "the quote is not in the call's text"
    squashed = _squash(quote)
    if kind is Kind.PHONE:
        found = [n for n, _ in phones.find_numbers(quote)]
        return None if value in found else "that number is not in the quote"
    if kind is Kind.WEBSITE:
        hosts = {h for _, h, _ in (i for i in find_items(quote) if i[0] is Kind.WEBSITE)}
        return None if value in hosts or value in squashed else "that site is not in the quote"
    if kind is Kind.EMAIL:
        return None if value in squashed else "that address is not in the quote"
    if kind is Kind.PAYMENT:
        return None  # "gift cards", "Bitcoin": the quote is the evidence; the value is a label
    return None if _squash(value) in squashed else "that name is not in the quote"


def people_search_allowed(kind: Kind, role: Role) -> str | None:
    """Why a reverse-phone (people) lookup may not run on this item, or None when it may.

    Only phone numbers the caller gave you on purpose qualify: a callback number, or one they
    mentioned. The caller ID is refused because it is usually spoofed, and a lookup on it names
    whoever really owns that number, who is most likely another victim.
    """
    if kind is not Kind.PHONE:
        return "Reverse-phone lookups only work on phone numbers."
    if role is Role.CALLER_ID:
        return ("Not on the caller ID: scam calls usually fake it, so the owner it names is most likely "
                "someone else. Use a callback number the caller gave you instead.")
    return None


SHAREABLE = {Kind.PHONE, Kind.WEBSITE, Kind.EMAIL}


def share_allowed(kind: Kind, role: Role) -> str | None:
    """Why an item may not go on the shared scam list, or None when it may.

    Only things the scammer controls and gave out on purpose: a callback or mentioned number, a
    website, an email address. Never the caller ID (usually someone else's number), and never
    names, companies (usually the real company being impersonated) or payment text (free text
    that can hold a real person's name). Reverse-phone results are never shared: they are
    lookups, not items.
    """
    if kind not in SHAREABLE:
        return {
            Kind.PERSON: "Names are not shared: the name a scammer gives is fake or belongs to someone else.",
            Kind.COMPANY: "Company names are not shared: scammers borrow real companies' names.",
            Kind.PAYMENT: "Payment methods are not shared: the text can contain a real person's name. "
                          "Report them to the payment company and IC3.",
        }[kind]
    if kind is Kind.PHONE and role is Role.CALLER_ID:
        return "Caller IDs are not shared: they are usually faked and belong to someone else."
    return None
