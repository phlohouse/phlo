"""Private copies of the lakehouse, made by whichever installed store can make one.

A copy starts as the live tables, costs no extra data, and takes writes that
the live tables never see. Two kinds of store offer one:

- a table store that implements :class:`LakeCopyStore` copies itself;
- a table store that writes on refs is copied by branching the versioned
  catalogue it lives in (:class:`BranchLakeCopies`).

:func:`resolve_lake_copies` picks one from what the selected stores declare and
refuses when neither applies. It never falls back to the live tables.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from phlo.capabilities.interfaces import LakeCopyStore, VersionedCatalog
from phlo.capabilities.refs import is_try_ref, try_ref_created_at
from phlo.capabilities.resolver import resolve_capability
from phlo.exceptions import PhloConfigError

#: How long a copy is kept before phlo may delete it.
LAKE_COPY_DAYS = 7


def lake_copy_expired(ref: str, *, now: datetime | None = None) -> bool:
    """Whether the copy ``ref`` is past its keep time; False when its age is unknown."""
    created = try_ref_created_at(ref)
    if created is None:
        return False
    return (now or datetime.now(UTC)) - created >= timedelta(days=LAKE_COPY_DAYS)


class BranchLakeCopies:
    """Lake copies as branches of a versioned catalogue."""

    def __init__(self, catalog: VersionedCatalog) -> None:
        self._catalog = catalog

    def create_lake_copy(self, ref: str, *, source: str) -> None:
        """Branch ``source`` as it is now."""
        source_hash = self._catalog.get_branch_hash(source)
        if source_hash is None:
            raise PhloConfigError(message=f"The catalogue has no ref {source!r} to copy")
        if self._catalog.create_branch(ref, source, from_hash=source_hash) is None:
            raise RuntimeError(f"The catalogue did not create the branch {ref!r}")

    def list_lake_copies(self) -> list[str]:
        """Return the refs of every copy that exists."""
        return sorted(
            branch.name for branch in self._catalog.list_branches() if is_try_ref(branch.name)
        )

    def drop_lake_copy(self, ref: str) -> None:
        """Delete the branch; one that is already gone is fine."""
        if not is_try_ref(ref):
            raise ValueError(f"{ref!r} is not a copy phlo made")
        if self._catalog.get_branch_hash(ref) is None:
            return
        self._catalog.delete_branch(ref)
        if self._catalog.get_branch_hash(ref) is not None:
            raise RuntimeError(f"The catalogue did not delete the branch {ref!r}")


def resolve_lake_copies() -> LakeCopyStore:
    """Return what copies the selected table store, or refuse with the reason."""
    store = resolve_capability("table_store")
    if store is None:
        raise PhloConfigError(
            message="No table store is selected, so there is nothing to copy",
            suggestions=["Set capabilities.defaults.table_store in phlo.yaml"],
        )
    if isinstance(store.provider, LakeCopyStore):
        return store.provider
    if store.support.supports_refs:
        catalog = resolve_capability("catalog")
        if (
            catalog is not None
            and catalog.support.supports_refs
            and isinstance(catalog.provider, VersionedCatalog)
        ):
            return BranchLakeCopies(catalog.provider)
    raise PhloConfigError(
        message=f"The {store.name!r} table store cannot make a private copy of its tables",
        suggestions=[
            "Use a table store with branches or its own lakehouse copies",
            "Nothing was run, and the live tables were not touched",
        ],
    )


def drop_expired_lake_copies(copies: LakeCopyStore) -> list[str]:
    """Delete copies past their keep time and return their refs."""
    dropped: list[str] = []
    for ref in copies.list_lake_copies():
        if lake_copy_expired(ref):
            copies.drop_lake_copy(ref)
            dropped.append(ref)
    return dropped


__all__ = [
    "LAKE_COPY_DAYS",
    "BranchLakeCopies",
    "drop_expired_lake_copies",
    "lake_copy_expired",
    "resolve_lake_copies",
]
