"""Paged inventory for a store that is not S3, through the provider's own listing.

Proves that inventory_owned_listed_prefix follows every page token to the end,
and fails closed on a repeated token, an object outside the owned prefix, or a
listing error, so a partial listing never becomes an orphan-deletion plan.
"""

from __future__ import annotations

from datetime import UTC, datetime

from phlo.config.object_store import ListedObject, ObjectListPage

from phlo_iceberg.resource import inventory_owned_listed_prefix

CUTOFF = datetime(2026, 1, 2, tzinfo=UTC)
LOCATION = "gs://lake/warehouse/raw/events"


class _Store:
    def __init__(self, pages: list[ObjectListPage | Exception]) -> None:
        self.pages = pages
        self.requests: list[tuple[str, str, int, str | None]] = []

    def list_page(
        self, bucket: str, prefix: str, *, page_size: int, token: str | None
    ) -> ObjectListPage:
        self.requests.append((bucket, prefix, page_size, token))
        page = self.pages.pop(0)
        if isinstance(page, Exception):
            raise page
        return page


def _object(name: str, generation: str = "1") -> ListedObject:
    return ListedObject(
        key=f"warehouse/raw/events/{name}",
        size=3,
        modified_at=datetime(2026, 1, 1, tzinfo=UTC),
        version=generation,
    )


def test_every_page_is_followed_to_the_end() -> None:
    store = _Store(
        [
            ObjectListPage(objects=(_object("a"), _object("b")), next_token="t2"),
            ObjectListPage(objects=(_object("c"),), next_token=None),
        ]
    )
    inventory = inventory_owned_listed_prefix(
        location=LOCATION, retention_cutoff=CUTOFF, store=store, page_size=2
    )
    assert inventory.complete and inventory.failure is None
    assert inventory.page_count == 2
    assert [item.identity for item in inventory.objects] == [
        "gs://lake/warehouse/raw/events/a",
        "gs://lake/warehouse/raw/events/b",
        "gs://lake/warehouse/raw/events/c",
    ]
    assert store.requests == [
        ("lake", "warehouse/raw/events/", 2, None),
        ("lake", "warehouse/raw/events/", 2, "t2"),
    ]


def test_a_repeated_token_discards_the_listing() -> None:
    store = _Store(
        [
            ObjectListPage(objects=(_object("a"),), next_token="t2"),
            ObjectListPage(objects=(_object("b"),), next_token="t2"),
        ]
    )
    inventory = inventory_owned_listed_prefix(
        location=LOCATION, retention_cutoff=CUTOFF, store=store
    )
    assert not inventory.complete and not inventory.objects
    assert inventory.failure


def test_an_object_outside_the_prefix_discards_the_listing() -> None:
    stray = ListedObject(key="warehouse/raw/other/x", size=1, modified_at=None, version=None)
    store = _Store([ObjectListPage(objects=(_object("a"), stray), next_token=None)])
    inventory = inventory_owned_listed_prefix(
        location=LOCATION, retention_cutoff=CUTOFF, store=store
    )
    assert not inventory.complete and not inventory.objects
    assert "outside the owned prefix" in (inventory.failure or "")


def test_a_listing_error_discards_the_listing() -> None:
    store = _Store(
        [ObjectListPage(objects=(_object("a"),), next_token="t2"), ConnectionError("reset")]
    )
    inventory = inventory_owned_listed_prefix(
        location=LOCATION, retention_cutoff=CUTOFF, store=store
    )
    assert not inventory.complete and not inventory.objects
    assert "ConnectionError: reset" in (inventory.failure or "")


def test_a_root_prefix_is_refused() -> None:
    inventory = inventory_owned_listed_prefix(
        location="gs://lake", retention_cutoff=CUTOFF, store=_Store([])
    )
    assert not inventory.complete
    assert "non-root" in (inventory.failure or "")
