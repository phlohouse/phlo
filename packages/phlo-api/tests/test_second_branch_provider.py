"""Another catalogue with branches fills the same pages, with what it can do and no more."""

from __future__ import annotations

import json
from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient
from made_up_branches import MadeUpBranches, orchard
from phlo.capabilities import CatalogSpec, get_capability_registry
from security_test_support import authenticated_client

from phlo_api.api import v1_branches
from phlo_api.capability_pages import has_capability_page


@pytest.fixture
def shop(monkeypatch: pytest.MonkeyPatch, tmp_path) -> Iterator[MadeUpBranches]:
    """A project whose only catalogue is the made-up one."""
    monkeypatch.setenv("PHLO_PROJECT_PATH", str(tmp_path))
    monkeypatch.setenv(
        "PHLO_V1_ENVIRONMENTS",
        json.dumps({"prod": {"dagster_location": "prod", "nessie_ref": "main"}}),
    )
    for name in ("SINGLE_REPLICA", "SINGLE_PROCESS", "REF_TAG_CONTRACT"):
        monkeypatch.setenv(f"PHLO_V1_ACTIONS_{name}", "1")
    # Nessie is installed in this checkout too, as it may be next to another catalogue.
    monkeypatch.setenv("PHLO_DEFAULT_CAPABILITIES", json.dumps({"catalog": "orchard"}))
    registry = get_capability_registry()
    stores = registry.list("table_store")
    others = registry.list("catalog")
    registry.clear("table_store")
    made_up = orchard()
    registry.register("catalog", CatalogSpec(name="orchard", provider=made_up))
    monkeypatch.setattr(v1_branches, "_audit_callback", lambda *_args, **_kwargs: None)
    yield made_up.branches
    for family, specs in (("catalog", others), ("table_store", stores)):
        registry.clear(family)
        for spec in specs:
            registry.register(family, spec)
    monkeypatch.undo()


def _pages(client: TestClient) -> dict[str, dict[str, object]]:
    answer = client.get("/api/v1/environments")
    assert answer.status_code == 200, answer.text
    return {page["page"]: page for page in answer.json()["capability_pages"]}


def test_the_page_names_the_product_and_what_it_can_do(shop) -> None:
    found = _pages(authenticated_client("operator"))
    assert found["branches"] == {
        "page": "branches",
        "provider": "Orchard",
        "actions": ["create", "delete", "merge"],
    }
    assert "staging" not in found
    assert has_capability_page("branches")


def test_without_a_catalogue_with_branches_there_is_no_page(shop) -> None:
    get_capability_registry().register("catalog", CatalogSpec(name="orchard", provider=object()))
    client = authenticated_client("operator")
    assert "branches" not in _pages(client)
    assert not has_capability_page("branches")
    assert client.get("/api/v1/branches/refs?env=prod").json()["items"] == []


def test_its_branches_can_be_read(shop) -> None:
    client = authenticated_client("operator")
    named = client.get("/api/v1/branches/refs?env=prod").json()["items"]
    assert [item["name"] for item in named] == ["main", "prod-refunds"]
    commits = client.get("/api/v1/branches/prod-refunds/commits?env=prod").json()["items"]
    assert [(item["message"], item["author"]) for item in commits] == [
        ("Add refunds", "maya"),
        ("Load the shop", "ann"),
    ]
    compared = client.get("/api/v1/branches/prod-refunds/compare?env=prod&target=main").json()
    assert (compared["ahead"], compared["behind"], compared["merged"]) == (1, 1, False)
    changed = client.get("/api/v1/branches/prod-refunds/diff?env=prod&target=main").json()
    assert [(item["key"], item["status"]) for item in changed["items"]] == [
        ("raw.refunds", "added")
    ]


def test_its_branches_can_be_made_and_deleted(shop) -> None:
    client = authenticated_client("operator")
    made = client.post(
        "/api/v1/branches?env=prod",
        headers={"Idempotency-Key": "make"},
        json={"name": "prod-returns", "from_ref": "main"},
    )
    assert made.status_code < 300, made.text
    assert shop.heads["prod-returns"] == shop.heads["main"]
    gone = client.request(
        "DELETE",
        "/api/v1/branches/prod-returns?env=prod",
        headers={"Idempotency-Key": "delete"},
        json={"expected_hash": shop.heads["main"]},
    )
    assert gone.status_code == 200, gone.text
    assert "prod-returns" not in shop.heads


def test_what_it_cannot_do_is_refused_and_says_who_cannot(shop) -> None:
    client = authenticated_client("operator")
    heads = dict(shop.heads)
    offered = client.get("/api/v1/action-availability?env=prod").json()["actions"]
    assert offered["v1_branch_create"]["allowed"] is True
    assert offered["v1_branch_rebase"] == {
        **offered["v1_branch_rebase"],
        "allowed": False,
        "reason": "Orchard cannot do this with a branch.",
    }
    refused = [
        client.post(
            "/api/v1/branches/prod-refunds/rebase?env=prod",
            headers={"Idempotency-Key": "update"},
            json={
                "target": "main",
                "expected_source_hash": heads["prod-refunds"],
                "expected_target_hash": heads["main"],
            },
        ),
        client.get(
            "/api/v1/branches/prod-refunds/schema-diff?env=prod&target=main&table_key=raw.orders"
            f"&source_hash={heads['prod-refunds']}&target_hash={heads['main']}"
        ),
    ]
    for answer in refused:
        assert answer.status_code == 422, answer.text
        assert answer.json()["error"]["message"] == "Orchard cannot do this with a branch."
    assert shop.heads == heads
