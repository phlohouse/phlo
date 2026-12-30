"""Tells which columns look like they hold personal data, from their names and values.

A name such as ``email`` or ``date_of_birth`` says something by itself. Values say
more: an address looks like an address, and a card number has a check digit. Where
the two disagree, the values count, so ``email`` with nothing but hashes in it is
left alone. What comes out names the kind and how many values fit, and never a value.

Nothing here reads a table or knows an engine: see :mod:`phlo.application.personal_data`.
"""

from __future__ import annotations

import datetime
import ipaddress
import re
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Literal

Confidence = Literal["likely", "maybe"]

# A share of a column's values that is enough to say what the column holds.
_MOST = 0.8
# Below this the name of the column was misleading, once there are enough values.
_FEW = 0.1
_ENOUGH = 10
# Fewer different values than this can look like something by chance.
_DIFFERENT = 3

_WORDS = re.compile(r"[A-Z]+(?![a-z])|[A-Z]?[a-z]+|\d+")
# Names written without anything between the words.
_JOINED = {
    written.replace(" ", ""): written
    for written in (
        "account number",
        "birth date",
        "card number",
        "credit card",
        "date of birth",
        "email address",
        "family name",
        "first name",
        "full name",
        "given name",
        "home address",
        "ip address",
        "last name",
        "maiden name",
        "middle name",
        "mobile number",
        "passport number",
        "phone number",
        "postal address",
        "postal code",
        "sort code",
        "street address",
        "telephone number",
        "user name",
        "zip code",
    )
} | {"birthday": "birth date", "ipaddr": "ip address", "surname": "last name"}


def _set_of(words: str) -> frozenset[str]:
    return frozenset(words.split())


# Words for people, so that ``name`` in ``customers`` is a person's.
_PEOPLE = _set_of(
    """
    applicant attendee author beneficiary borrower buyer candidate cardholder child citizen
    client colleague consumer contact customer donor driver emergency employee guest holder
    individual lead manager member owner participant passenger patient payee payer people
    person profile recipient resident respondent sender signatory staff student subscriber
    teacher tenant user visitor volunteer worker
    """
)
# What such a column says about the thing before it, instead of holding it.
_ABOUT = _set_of(
    """
    allowed at bounced brand bucket campaign category changed clicked click consent count
    created date day digest domain enabled exists flag format hash hashed id index
    key kind last length masked method model opened open opt provider quality ratio sent sha
    source state status subject template token total type updated valid validated
    verified version
    """
)
_ASKS = frozenset({"is", "has", "had", "num", "count", "total", "can", "allow", "accepts", "wants"})

_TEXT = re.compile(
    r"(?:nullable\(|lowcardinality\()*(?:n?varchar|string|text|bpchar)(?:\(\d+\))?\)*",
    re.IGNORECASE,
)
# Types that hold nothing to look at.
_NEVER = re.compile(
    r"(?:nullable\()?(?:bool|time\b|interval|blob|varbinary|binary|bytea)", re.IGNORECASE
)


@dataclass(frozen=True, slots=True)
class Kind:
    """One kind of personal data and how to tell it."""

    key: str
    # What the values are, as in "9 of 10 values look like ...".
    called: str
    # Each way a name says it: words that follow each other.
    names: tuple[tuple[str, ...], ...]
    # Whether one value can be of this kind, when the name of the column says so.
    fits: Callable[[str], object] | None = None
    # Whether one value looks like this kind whatever the column is called.
    alone: Callable[[str], object] | None = None
    # Whether such a name nearly always means it.
    plain: bool = True


@dataclass(frozen=True, slots=True)
class Finding:
    """What a column looks like it holds. ``why`` names no value of it."""

    kind: str
    called: str
    confidence: Confidence
    why: str


def _named(*phrases: str) -> tuple[tuple[str, ...], ...]:
    return tuple(tuple(phrase.split()) for phrase in phrases)


# -- what single values look like --------------------------------------------------------------

_EMAIL_TEXT = r"[A-Za-z0-9._%+'-]{1,64}@(?:[A-Za-z0-9-]{1,63}\.)+[A-Za-z]{2,24}"
_EMAIL = re.compile(_EMAIL_TEXT)
_EMAIL_INSIDE = re.compile(rf"(?<![A-Za-z0-9._%+@-]){_EMAIL_TEXT}(?![A-Za-z0-9@-])")
_PHONE = re.compile(
    r"(?:\+|00)?\(?\d[\d\s().\-/]{5,20}\d(?:\s*(?:x|ext\.?)\s*\d{1,6})?", re.IGNORECASE
)
_ISO_DATE = re.compile(r"\d{4}-\d{2}(?:-\d{2})?(?:[T ].*)?|\d{1,2}[./]\d{1,2}[./]\d{2,4}")
_SSN = re.compile(r"(?!000|666|9)\d{3}-(?!00)\d{2}-(?!0000)\d{4}")
_NINO = re.compile(
    r"(?!BG|GB|KN|NK|NT|TN|ZZ)[A-CEGHJ-PR-TW-Z][A-CEGHJ-NPR-TW-Z]\s?(?:\d{2}\s?){3}[A-D]",
    re.IGNORECASE,
)
_UK_POSTCODE = re.compile(r"[A-Z]{1,2}\d[A-Z\d]?\s*\d[ABD-HJLNP-UW-Z]{2}", re.IGNORECASE)
_ZIP = re.compile(r"(?=.*\d)[A-Z\d][A-Z\d\s-]{1,9}", re.IGNORECASE)
_IBAN = re.compile(r"[A-Z]{2}\d{2}[A-Z0-9]{11,30}")
_CARD = re.compile(r"(?:3[47]|3[068]|4|5[1-5]|2[2-7]|6)\d{11,17}")
_A_NAME = re.compile(r"[^\W\d_][^\W\d_.'’-]*(?:[ ,.'’-]+[^\W\d_.'’-]*){0,6}")
_HASH = re.compile(r"[0-9a-f]{32,128}", re.IGNORECASE)
_HIDDEN = re.compile(r"[*x•#-]{3,}|\[?redacted]?|\[?hidden]?|\[?removed]?", re.IGNORECASE)


def _is_phone(value: str) -> bool:
    if not _PHONE.fullmatch(value) or _ISO_DATE.fullmatch(value):
        return False
    return 7 <= sum(letter.isdigit() for letter in value.lower().partition("x")[0]) <= 15


def _is_surely_phone(value: str) -> bool:
    """A number that is written the way only phone numbers are."""
    return _is_phone(value) and (
        value.startswith(("+", "(")) or bool(re.fullmatch(r"0[1-9][\d ]{8,11}", value))
    )


def _is_ip(value: str) -> bool:
    try:
        ipaddress.ip_address(value)
    except ValueError:
        return False
    return "." in value or value.count(":") > 1


def _is_iban(value: str) -> bool:
    text = re.sub(r"\s", "", value).upper()
    if not _IBAN.fullmatch(text):
        return False
    digits = "".join(str(int(letter, 36)) for letter in text[4:] + text[:4])
    return int(digits) % 97 == 1


def _is_card(value: str) -> bool:
    digits = re.sub(r"[ -]", "", value)
    if not _CARD.fullmatch(digits):
        return False
    total = 0
    for at, letter in enumerate(reversed(digits)):
        number = int(letter) * (2 if at % 2 else 1)
        total += number - 9 if number > 9 else number
    return total % 10 == 0


def _is_national_id(value: str) -> bool:
    return bool(_SSN.fullmatch(value) or _NINO.fullmatch(value))


def _is_birth_date(value: str) -> bool:
    """A day on which someone alive today can have been born."""
    year = re.match(r"(\d{4})-\d{2}-\d{2}", value)
    return year is not None and 1900 <= int(year[1]) <= datetime.datetime.now(datetime.UTC).year


def _is_name(value: str) -> bool:
    return len(value) <= 80 and _A_NAME.fullmatch(value) is not None


# In the order in which they are tried, so what a name says most exactly comes first.
KINDS: tuple[Kind, ...] = (
    Kind(
        "email",
        "email addresses",
        _named("email", "e mail", "mail address"),
        _EMAIL.fullmatch,
        _EMAIL.fullmatch,
    ),
    Kind(
        "ip_address",
        "IP addresses",
        _named("ip", "ip address", "ipv", "remote addr", "remote address"),
        _is_ip,
        _is_ip,
    ),
    Kind(
        "phone",
        "phone numbers",
        _named("phone", "telephone", "tel", "mobile", "cellphone", "fax", "contact number"),
        _is_phone,
        _is_surely_phone,
    ),
    Kind(
        "card_number",
        "card numbers",
        _named("card number", "card no", "card num", "credit card", "debit card", "cc number"),
        _is_card,
        _is_card,
    ),
    Kind("iban", "bank account numbers", _named("iban"), _is_iban, _is_iban),
    Kind(
        "bank_account",
        "bank account details",
        _named("bank account", "account number", "account no", "sort code", "routing number"),
        plain=False,
    ),
    Kind(
        "national_id",
        "numbers that a state gave someone",
        _named(
            "ssn",
            "social security",
            "national insurance",
            "nino",
            "national id",
            "nhs number",
            "nhs no",
            "medical record number",
            "mrn",
            "passport",
            "driving licence",
            "driver license",
            "drivers license",
            "tax id",
            "taxpayer id",
        ),
        alone=_is_national_id,
    ),
    Kind(
        "date_of_birth",
        "dates of birth",
        _named("date of birth", "birth date", "birth day", "dob", "born on", "born"),
        _is_birth_date,
    ),
    Kind(
        "username",
        "user names",
        _named("user name", "login name", "screen name", "login"),
        plain=False,
    ),
    Kind(
        "name",
        "names of people",
        _named(
            "first name",
            "last name",
            "middle name",
            "full name",
            "given name",
            "family name",
            "maiden name",
            "forename",
            "surname",
        ),
        _is_name,
    ),
    Kind(
        "postcode",
        "postcodes",
        _named("postcode", "post code", "postal code", "zip", "zip code"),
        _ZIP.fullmatch,
        _UK_POSTCODE.fullmatch,
    ),
    Kind(
        "address",
        "addresses",
        _named("address", "street", "house number"),
    ),
    Kind(
        "about_a_person",
        "details that people may want to keep private",
        _named(
            "gender",
            "sex",
            "ethnicity",
            "ethnic group",
            "race",
            "religion",
            "nationality",
            "marital status",
            "disability",
            "diagnosis",
            "salary",
        ),
        plain=False,
    ),
)
_BY_KEY = {kind.key: kind for kind in KINDS}
# An address of something else than a home or an office.
_NOT_A_PLACE = frozenset({"mac", "web", "wallet", "url", "contract", "memory", "host", "server"})
_SAID_OF_PEOPLE = frozenset({"display", "legal", "preferred", "real"})


def look(
    table: str, column: str, type_name: str | None, values: Iterable[Any] | None = None
) -> Finding | None:
    """What personal data ``column`` looks like it holds, or ``None``.

    ``values`` are some of the column's values. Without them only the name counts.
    """
    if type_name and _NEVER.match(type_name):
        return None
    named = _kind_by_name(table, column)
    seen = list(dict.fromkeys(_leaves(values))) if values is not None else []
    if not seen:
        if named is None:
            return None
        why = "Its name says so." if values is None else "Its name says so. It has no values yet."
        return Finding(named.key, named.called, "likely" if named.plain else "maybe", why)
    if _share(seen, lambda one: _HASH.fullmatch(one) or _HIDDEN.fullmatch(one)) >= _MOST:
        return None
    if len(seen) >= _DIFFERENT:
        for kind in KINDS:
            if kind.alone is not None and _share(seen, kind.alone) >= _MOST:
                return Finding(kind.key, kind.called, "likely", _counted(seen, kind.alone, kind))
    if named is not None and (found := _with_name(named, seen)):
        return found
    email = _BY_KEY["email"]
    if len(inside := [one for one in seen if _EMAIL_INSIDE.search(one)]) >= _DIFFERENT and (
        len(inside) / len(seen) >= 0.05
    ):
        return Finding(
            email.key,
            email.called,
            "maybe",
            f"{len(inside)} of {len(seen)} different values have an email address in them.",
        )
    return None


def _with_name(kind: Kind, seen: Sequence[str]) -> Finding | None:
    if kind.fits is None:
        return Finding(kind.key, kind.called, "likely" if kind.plain else "maybe", _BY_NAME)
    share = _share(seen, kind.fits)
    if share < _FEW and len(seen) >= _ENOUGH:
        return None
    return Finding(
        kind.key,
        kind.called,
        "likely" if share >= 0.5 else "maybe",
        f"Its name says so, and {_counted(seen, kind.fits, kind)}",
    )


_BY_NAME = "Its name says so. The values cannot tell."


def _counted(seen: Sequence[str], fits: Callable[[str], object], kind: Kind) -> str:
    matching = sum(1 for one in seen if fits(one))
    of = f"{matching} of {len(seen)} different values" if len(seen) > 1 else "its one value"
    if len(seen) == 1:
        return f"{of} {'can' if matching else 'cannot'} be one of the {kind.called}."
    return f"{of} look like {kind.called}."


def _share(seen: Sequence[str], fits: Callable[[str], object]) -> float:
    return sum(1 for one in seen if fits(one)) / len(seen)


def _leaves(values: Iterable[Any]) -> Iterable[str]:
    """Each value as text, and what is inside lists and records one by one."""
    for value in values:
        if value is None or isinstance(value, bool):
            continue
        if isinstance(value, Mapping):
            yield from _leaves(value.values())
        elif isinstance(value, list | tuple | set):
            yield from _leaves(value)
        elif text := str(value).strip():
            yield text


# -- names -------------------------------------------------------------------------------------


def words_of(name: str) -> list[str]:
    """The words in ``customerEmail``, ``CUSTOMER_EMAIL`` or ``customer-email``."""
    words = [word.lower() for word in _WORDS.findall(name)]
    return [part for word in words for part in _JOINED.get(_one(word), word).split()]


def _one(word: str) -> str:
    """A word without the s of several."""
    if word.endswith("addresses"):
        return word.removesuffix("es")
    return word if len(word) < 4 or word.endswith(("ss", "us", "is")) else word.removesuffix("s")


def _kind_by_name(table: str, column: str) -> Kind | None:
    words = [_one(word) for word in words_of(column)]
    while words and words[-1].isdigit():
        words.pop()
    if not words or words[0] in _ASKS:
        return None
    for kind in KINDS:
        for phrase in kind.names:
            end = _end_of(words, phrase)
            # In `phone_type` the last word says that it is about a phone number.
            if end is None or (end < len(words) and words[-1] in _ABOUT):
                continue
            if kind.key == "address" and _NOT_A_PLACE.intersection(words):
                continue
            return kind
    return _BY_KEY["name"] if _names_a_person(table, words) else None


def _end_of(words: Sequence[str], phrase: tuple[str, ...]) -> int | None:
    """Where ``phrase`` ends in ``words``, if it is there."""
    size = len(phrase)
    wanted = [_one(word) for word in phrase]
    for at in range(len(words) - size + 1):
        if list(words[at : at + size]) == wanted:
            return at + size
    return None


def _names_a_person(table: str, words: Sequence[str]) -> bool:
    """Whether this is ``customer_name``, or ``name`` in a table of customers."""
    if words[-1] != "name":
        return False
    if len(words) > 1 and words[-2] in _PEOPLE:
        return True
    if len(words) > 1 and words[-2] not in _SAID_OF_PEOPLE:
        return False
    about = [_one(word) for word in words_of(table.rpartition(".")[2]) if not word.isdigit()]
    return bool(about) and about[-1] in _PEOPLE


# -- hiding ------------------------------------------------------------------------------------


def is_text(type_name: str) -> bool:
    """Whether a column of this type holds texts, and not lists of them."""
    return _TEXT.fullmatch(type_name.strip()) is not None


def suggested_mask(type_name: str | None) -> str:
    """SQL to show in place of a column: stars for a text, and nothing for another type.

    The result has the type of the column, as every engine asks of a mask.
    """
    kind = (type_name or "varchar").strip()
    if re.match(r"n?char\b", kind, re.IGNORECASE):
        return f"CAST('***' AS {kind})"
    return "'***'" if is_text(kind) else f"CAST(NULL AS {kind})"
