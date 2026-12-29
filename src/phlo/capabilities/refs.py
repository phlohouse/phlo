"""Names of the refs phlo makes for itself, and what each kind is for.

phlo creates two kinds of short-lived ref. A write-audit-publish run writes on
``pipeline-run-<id>`` and is published from it. A try (``phlo try``) writes on
``try-<name>-<time>`` and is never published. Query engines may only create and
drop query catalogues for these refs, so every package asks here instead of
comparing prefixes of its own.
"""

from __future__ import annotations

import re
from datetime import UTC, datetime
from typing import Any

from phlo.exceptions import PhloConfigError

WAP_REF_PREFIX = "pipeline-run-"
TRY_REF_PREFIX = "try-"

_TRY_SLUG_LENGTH = 40
_TRY_REF = re.compile(r"^try-[a-z0-9_-]+-(\d{14})$")


def is_wap_ref(ref: str | None) -> bool:
    """Whether ``ref`` belongs to one write-audit-publish run."""
    return bool(ref) and str(ref).startswith(WAP_REF_PREFIX)


def is_try_ref(ref: str | None) -> bool:
    """Whether ``ref`` is a private copy made by ``phlo try``."""
    return bool(ref) and str(ref).startswith(TRY_REF_PREFIX)


def is_owned_ref(ref: str | None) -> bool:
    """Whether phlo made ``ref`` for one run, so its query catalogue is phlo's to manage."""
    return is_wap_ref(ref) or is_try_ref(ref)


def engine_on_ref(engine: Any, name: str, ref: str | None) -> Any:
    """Return the query engine ``engine`` reading ``ref``, the branch or copy a run works on.

    An engine without refs reads as it is. It refuses a try, whose tables only
    exist in the copy: a check there would read the live tables and seem to pass.
    """
    if not ref:
        return engine
    if callable(getattr(engine, "for_ref", None)):
        return engine.for_ref(ref)
    if is_try_ref(ref):
        raise PhloConfigError(
            message=(
                f"The {name!r} query engine cannot read the private copy {ref!r}, "
                "and would read the live tables instead"
            ),
            suggestions=["Use the project's own query engine for this check, or leave it out"],
        )
    return engine


def new_try_ref(name: str, created_at: datetime) -> str:
    """Return the ref of a try called ``name``.

    The time is part of the name, so a copy's age is known from any store,
    whether or not the store records when it was made. A long name keeps its
    end, which is what tells two refs of one try apart, and the whole ref fits
    the 63 characters a Postgres identifier may have.
    """
    slug = re.sub(r"[^a-z0-9_-]+", "_", name.lower())[-_TRY_SLUG_LENGTH:].strip("-_") or "model"
    return f"{TRY_REF_PREFIX}{slug}-{created_at.astimezone(UTC):%Y%m%d%H%M%S}"


def try_ref_created_at(ref: str) -> datetime | None:
    """Return when the try ref ``ref`` was made, or None when its name does not say."""
    match = _TRY_REF.match(ref)
    if match is None:
        return None
    try:
        return datetime.strptime(match.group(1), "%Y%m%d%H%M%S").replace(tzinfo=UTC)
    except ValueError:
        return None


__all__ = [
    "TRY_REF_PREFIX",
    "WAP_REF_PREFIX",
    "engine_on_ref",
    "is_owned_ref",
    "is_try_ref",
    "is_wap_ref",
    "new_try_ref",
    "try_ref_created_at",
]
