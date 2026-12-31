"""data product commands preserve persisted state and fail closed on stale plans."""

from __future__ import annotations

import json

import pytest
from click.testing import CliRunner

from phlo.cli.commands import products as commands
from phlo.data_product_projection import DataProductAuthority
from phlo.data_product_state import SettingsDataProductStateStore
from phlo.governance.surface import GovernanceSurface, GovernedTable
from phlo.project_records import FileSettingsStore


@pytest.fixture
def project(tmp_path, monkeypatch, make_service):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("PHLO_PROJECT_PATH", str(tmp_path))
    monkeypatch.setenv("PHLO_AUTH_SUBJECT", "operator-alice")
    monkeypatch.delenv("PHLO_SERVICE_ACCOUNT", raising=False)
    monkeypatch.setenv("PHLO_REGULATED", "false")
    monkeypatch.setattr(commands, "discover_capabilities", lambda: None)
    monkeypatch.setattr("phlo.orchestrators.pipelines.import_project_pipelines", lambda _: None)

    def store(*_args, **_kwargs):
        return SettingsDataProductStateStore(
            FileSettingsStore(tmp_path), namespace="data-product-cli"
        )

    def authority(*_args, **_kwargs):
        return DataProductAuthority(
            service=make_service(store=store(), records=[]),
            surface=GovernanceSurface(
                tables={"gold.customer_health": GovernedTable(table="gold.customer_health")}
            ),
        )

    monkeypatch.setattr(commands, "build_data_product_authority", authority)
    return tmp_path, store


@pytest.mark.parametrize("output_json", [False, True])
def test_transition_replay_conflict_and_blocked_promotion_persist(project, output_json):
    _, store = project
    invoke = CliRunner().invoke
    options = ["--json"] if output_json else []
    claim = [
        "transition",
        "candidate:gold.customer_health",
        "claim",
        "--action-id",
        "claim-1",
        "--expected-state",
        "open",
        "--owner",
        "team-sales",
        *options,
    ]
    first = invoke(commands.products_group, claim)
    replay = invoke(commands.products_group, claim)
    assert first.exit_code == replay.exit_code == 0
    assert "committed" in first.stdout
    assert "replayed" in replay.stdout
    claimed = store().load("candidate:gold.customer_health")
    assert claimed.current_state == "claimed"
    assert claimed.owner == "team-sales"

    conflict = invoke(
        commands.products_group,
        [
            "transition",
            "candidate:gold.customer_health",
            "review",
            "--action-id",
            "stale",
            "--expected-state",
            "open",
            *options,
        ],
    )
    assert conflict.exit_code == 1
    assert "conflict" in (conflict.stdout if output_json else conflict.stderr)
    assert store().load("candidate:gold.customer_health") == claimed

    review = invoke(
        commands.products_group,
        [
            "transition",
            "candidate:gold.customer_health",
            "review",
            "--action-id",
            "review-1",
            *options,
        ],
    )
    assert review.exit_code == 0, review.output
    blocked = invoke(
        commands.products_group,
        [
            "transition",
            "candidate:gold.customer_health",
            "promote",
            "--action-id",
            "promote-1",
            *options,
        ],
    )
    assert blocked.exit_code == 1
    assert "blocked" in (blocked.stdout if output_json else blocked.stderr)
    assert "quality checks" in blocked.output.lower()
    assert store().load("candidate:gold.customer_health").current_state == "review"
    assert store().load("gold.customer_health") is None
    events = store().audit_events()
    assert [event.outcome for event in events] == [
        "committed",
        "replayed",
        "conflict",
        "committed",
        "blocked",
    ]
    assert {event.actor for event in events} == {"operator-alice"}
    if output_json:
        payload = json.loads(blocked.stdout)["data"]
        assert payload["reasons"]
        assert payload["before_state"] == "review"
        assert payload["after_state"] is None


@pytest.mark.parametrize("output_json", [False, True])
def test_reads_report_missing_evidence_without_changing_state(project, output_json):
    root, store = project
    invoke = CliRunner().invoke
    options = ["--json"] if output_json else []
    inspected = invoke(
        commands.products_group,
        [
            "inspect",
            "candidate:gold.customer_health",
            "--action",
            "promote",
            *options,
        ],
    )
    listed = invoke(commands.products_group, ["list", *options])
    assert inspected.exit_code == listed.exit_code == 0
    if output_json:
        projection = json.loads(inspected.stdout)["data"]
        assert projection["product_id"] == "candidate:gold.customer_health"
        assert projection["review_state"] == "open"
        assert projection["readiness"]["ready"] is False
        assert projection["readiness"]["missing_evidence"]
        assert [
            item["table_id"] for item in json.loads(listed.stdout)["data"]["data_products"]
        ] == [
            "gold.customer_health",
        ]
    else:
        assert "open" in inspected.stdout
        assert "quality checks" in inspected.stdout.lower()
        assert "gold.customer_health" in listed.stdout
    assert store().load("candidate:gold.customer_health") is None
    assert store().audit_events() == ()
    assert not (root / ".phlo/observatory/data_product_review.json").exists()


@pytest.fixture
def shop(project, monkeypatch, make_service):
    """A project with a data product that somebody made in Observatory."""
    from phlo.data_product.evidence import EvidenceRecord
    from phlo.data_product_publish import groups_namespace_by_folder
    from phlo.plugins.observatory_settings import InMemorySettingsService, SettingsScope

    folder, store = project
    kinds = ("governance_surface", "ownership", "quality_checks", "run_evidence")
    payload = {"declared": True, "owner": "Sales", "passed": True}
    evidence = [
        EvidenceRecord(kind=kind, subject="gold.customer_health", payload=payload, source="test")
        for kind in kinds
    ]
    table = GovernedTable(table="gold.customer_health")
    monkeypatch.setattr(
        commands,
        "build_data_product_authority",
        lambda *_args, **_kwargs: DataProductAuthority(
            service=make_service(store=store(), records=evidence),
            surface=GovernanceSurface(tables={table.table: table}),
        ),
    )
    item = {
        "product_id": "health",
        "env": "sandbox",
        "name": "Customer health",
        "owner": "Sales",
        "status": "draft",
        "member_table_ids": ["gold.customer_health"],
    }
    kept = InMemorySettingsService()
    items = {"schema_version": 1, "items": [item, {**item, "env": "prod"}]}
    kept.put(SettingsScope.GLOBAL, groups_namespace_by_folder(folder), items)
    monkeypatch.setattr(commands, "get_settings_service", lambda: kept)
    return store


def test_a_data_product_is_published_by_its_name_or_its_table(shop):
    invoke = CliRunner().invoke

    unclear = invoke(commands.products_group, ["publish", "health"])
    assert unclear.exit_code == 1 and "health in sandbox, health in prod" in unclear.output

    looked = invoke(
        commands.products_group,
        ["publish", "customer health", "--env", "sandbox", "--dry-run"],
    )
    assert looked.exit_code == 0 and "ready to publish" in looked.output
    assert shop().load("candidate:gold.customer_health") is None

    done = invoke(commands.products_group, ["publish", "health", "--env", "sandbox", "--json"])
    assert json.loads(done.stdout)["data"]["state"] == "published", done.output
    assert shop().load("gold.customer_health").owner == "Sales"

    table = invoke(commands.products_group, ["publish", "gold.customer_health"])
    assert table.exit_code == 0 and "gold.customer_health is published" in table.output

    gone = invoke(commands.products_group, ["publish", "nothing"])
    assert gone.exit_code == 1 and "called nothing" in gone.output


def test_a_table_that_lacks_something_is_named_and_not_published(project, monkeypatch):
    from phlo.plugins.observatory_settings import StorageUnavailableError

    def closed():
        raise StorageUnavailableError("The database is not running.")

    monkeypatch.setattr(commands, "get_settings_service", closed)
    invoke = CliRunner().invoke

    done = invoke(commands.products_group, ["publish", "gold.customer_health"])
    assert done.exit_code == 1
    assert "not ready to publish" in done.output and "nothing was published" in done.output

    gone = invoke(commands.products_group, ["publish", "health"])
    assert gone.exit_code == 1 and "The database is not running" in gone.output
