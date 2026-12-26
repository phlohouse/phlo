"""Dataset commands preserve persisted state and fail closed on stale plans."""

from __future__ import annotations

import json

import pytest
from click.testing import CliRunner

from phlo.cli.commands import dataset as commands
from phlo.dataset_projection import DatasetAuthority
from phlo.dataset_state import SettingsDatasetStateStore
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
    monkeypatch.setattr("phlo.orchestrators.workflows.import_project_workflows", lambda _: None)

    def store(*_args, **_kwargs):
        return SettingsDatasetStateStore(FileSettingsStore(tmp_path), namespace="dataset-cli")

    def authority(*_args, **_kwargs):
        return DatasetAuthority(
            service=make_service(store=store(), records=[]),
            surface=GovernanceSurface(
                tables={"gold.customer_health": GovernedTable(table="gold.customer_health")}
            ),
        )

    monkeypatch.setattr(commands, "resolve_dataset_state_store", store)
    monkeypatch.setattr(commands, "build_dataset_authority", authority)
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
    first = invoke(commands.dataset_group, claim)
    replay = invoke(commands.dataset_group, claim)
    assert first.exit_code == replay.exit_code == 0
    assert "committed" in first.stdout
    assert "replayed" in replay.stdout
    claimed = store().load("candidate:gold.customer_health")
    assert claimed.current_state == "claimed"
    assert claimed.owner == "team-sales"

    conflict = invoke(
        commands.dataset_group,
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
    assert "conflict" in conflict.stdout
    assert store().load("candidate:gold.customer_health") == claimed

    review = invoke(
        commands.dataset_group,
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
        commands.dataset_group,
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
    assert "blocked" in blocked.stdout
    assert "quality checks" in blocked.stdout.lower()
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
        commands.dataset_group,
        [
            "inspect",
            "candidate:gold.customer_health",
            "--action",
            "promote",
            *options,
        ],
    )
    listed = invoke(commands.dataset_group, ["list", *options])
    assert inspected.exit_code == listed.exit_code == 0
    if output_json:
        projection = json.loads(inspected.stdout)["data"]
        assert projection["dataset_id"] == "candidate:gold.customer_health"
        assert projection["workflow_state"] == "open"
        assert projection["readiness"]["ready"] is False
        assert projection["readiness"]["missing_evidence"]
        assert [item["table_id"] for item in json.loads(listed.stdout)["data"]["datasets"]] == [
            "gold.customer_health",
        ]
    else:
        assert "open" in inspected.stdout
        assert "quality checks" in inspected.stdout.lower()
        assert "gold.customer_health" in listed.stdout
    assert store().load("candidate:gold.customer_health") is None
    assert store().audit_events() == ()
    assert not (root / ".phlo/observatory/dataset_workflow.json").exists()


@pytest.fixture
def overlay(project):
    root, _ = project
    source = root / "legacy.json"
    source.write_text(
        json.dumps(
            {
                "datasets": {"gold.orders": {"owner": "sales", "publication_state": "published"}},
                "candidates": {"raw.events": {"state": "teleported"}},
                "config": {"default_owner": "data-platform"},
            }
        )
    )
    plan_path = root / "plan.json"
    planned = CliRunner().invoke(
        commands.dataset_group,
        [
            "migrate-overlay",
            "plan",
            "--source",
            str(source),
            "--output",
            str(plan_path),
            "--json",
        ],
    )
    assert planned.exit_code == 0, planned.output
    document = json.loads(plan_path.read_text())
    assert document == json.loads(planned.stdout)["data"]
    assert not (root / ".phlo/state/records.sqlite").exists()
    return source, plan_path, document["plan_digest"]


@pytest.mark.parametrize("action", ["apply", "discard"])
@pytest.mark.parametrize("output_json", [False, True])
def test_migration_retains_legacy_and_replays_without_duplicate_writes(
    project,
    overlay,
    action,
    output_json,
):
    _, store = project
    source, plan_path, digest = overlay
    before = source.read_bytes()
    args = [
        "migrate-overlay",
        action,
        "--source",
        str(source),
        "--plan",
        str(plan_path),
        "--digest",
        digest,
    ]
    if output_json:
        args.append("--json")
    first = CliRunner().invoke(commands.dataset_group, args)
    second = CliRunner().invoke(commands.dataset_group, args)
    assert first.exit_code == second.exit_code == 0, first.output
    assert source.read_bytes() == before
    assert len(store().audit_events()) == 1
    assert store().audit_events()[0].actor == "operator-alice"
    if action == "apply":
        assert store().load("gold.orders").owner == "sales"
        assert store().load("gold.orders").publication_state == "published"
        assert store().workflow_config() == {
            "default_owner": "data-platform",
            "approval_states": [],
        }
        assert "replayed" in second.stdout
    else:
        assert store().load("gold.orders") is None
        assert store().workflow_config() == {}
        assert "discarded" in second.stdout
    assert store().load("candidate:raw.events") is None


@pytest.mark.parametrize("action", ["apply", "discard"])
@pytest.mark.parametrize("damage", ["source", "digest", "plan-json", "plan-shape"])
def test_migration_refuses_stale_or_invalid_confirmation_without_writing(
    project,
    overlay,
    action,
    damage,
):
    root, _ = project
    source, plan_path, digest = overlay
    if damage == "source":
        source.write_text('{"datasets": {"gold.other": {}}}')
    elif damage == "digest":
        digest = "wrong-digest"
    elif damage == "plan-json":
        plan_path.write_text("{")
    else:
        plan_path.write_text("[]")
    before = source.read_bytes()
    result = CliRunner().invoke(
        commands.dataset_group,
        [
            "migrate-overlay",
            action,
            "--source",
            str(source),
            "--plan",
            str(plan_path),
            "--digest",
            digest,
        ],
    )
    assert result.exit_code == 1
    assert "Error" in result.output
    assert source.read_bytes() == before
    assert not (root / ".phlo/state/records.sqlite").exists()


@pytest.mark.parametrize("content", ["{", "[]", '{"schema_version": 999}'])
def test_invalid_overlay_cannot_create_a_plan(project, content):
    root, _ = project
    source = root / "invalid.json"
    source.write_text(content)
    output = root / "plan.json"
    result = CliRunner().invoke(
        commands.dataset_group,
        [
            "migrate-overlay",
            "plan",
            "--source",
            str(source),
            "--output",
            str(output),
        ],
    )
    assert result.exit_code == 1
    assert not output.exists()
    assert source.read_text() == content
