"""Phone numbers: read them out of text and write them one way (E.164).

North American numbers only are understood in detail (NANP: +1, a 3-digit area code and a
7-digit number, neither part starting with 0 or 1). Anything else that starts with "+" and
has 8 to 15 digits is kept as an international number, without further checks. Lookups
that only work for US numbers (FCC complaints, reverse-phone) check `is_nanp`.
"""

from __future__ import annotations

import re

# Digits with the usual separators: "(713) 555-0142", "713.555.0142", "+1 713 555 0142", "17135550142".
_CANDIDATE = re.compile(r"(?<![\w+])(\+?\d[\d\s().\-]{6,20}\d)(?!\w)")
_NANP = re.compile(r"^\+1([2-9]\d{2})([2-9]\d{2})(\d{4})$")

# Numbers that are never a scammer's: the FTC and FCC complaint lines, 911-style service codes
# are too short to match anyway.
# How a North American number is grouped when written without "+": 7135550142, 17135550142,
# 713 555 0142, 1 713 555 0142, 713 5550142. Other groupings of ten digits are something else.
_PHONE_SHAPES = {(10,), (11,), (3, 3, 4), (1, 3, 3, 4), (3, 7), (1, 10)}

_SERVICE = {"+18773824357", "+18882255322"}


class PhoneError(ValueError):
    """Text that is not a phone number this app can use."""


def normalize(text: str) -> str:
    """The number in E.164 form ("+17135550142"). Raises `PhoneError` when it is not one."""
    raw = text.strip()
    digits = re.sub(r"\D", "", raw)
    if raw.startswith("+"):
        if digits.startswith("1"):
            candidate = "+" + digits
            if _NANP.match(candidate):
                return candidate
            raise PhoneError(f"{text!r} is not a valid North American number.")
        if 8 <= len(digits) <= 15:
            return "+" + digits
        raise PhoneError(f"{text!r} is not a phone number.")
    if len(digits) == 11 and digits.startswith("1"):
        digits = digits[1:]
    if len(digits) == 10:
        candidate = "+1" + digits
        if _NANP.match(candidate):
            return candidate
    raise PhoneError(f"{text!r} is not a valid US or Canadian phone number.")


def is_nanp(e164: str) -> bool:
    return bool(_NANP.match(e164))


def display(e164: str) -> str:
    """How a number is shown: "(713) 555-0142" for North American numbers, E.164 otherwise."""
    match = _NANP.match(e164)
    if not match:
        return e164
    area, exchange, line = match.groups()
    return f"({area}) {exchange}-{line}"


def dashed(e164: str) -> str:
    """The "713-555-0142" form the FCC complaint data uses."""
    match = _NANP.match(e164)
    if not match:
        raise PhoneError(f"{e164!r} is not a North American number.")
    return "-".join(match.groups())


def find_numbers(text: str) -> list[tuple[str, str]]:
    """Every phone number written in the text, as (E.164, the text as written), first seen first.

    A run of digits that does not make a valid number (a dollar amount, a date, a case
    number) is skipped, so this under-reports rather than invents.
    """
    found: dict[str, str] = {}
    for match in _CANDIDATE.finditer(text):
        written = match.group(1).strip()
        if re.search(r"\d[.,]\d{2}$", written) and "$" in text[max(0, match.start() - 2):match.start()]:
            continue  # "$1,299.00"
        groups = tuple(len(g) for g in re.findall(r"\d+", written))
        if not written.startswith("+") and groups not in _PHONE_SHAPES:
            continue  # "4417 2290 31" is a case number, not (441) 722-9031
        try:
            number = normalize(written)
        except PhoneError:
            continue
        if number not in _SERVICE:
            found.setdefault(number, written)
    return list(found.items())
