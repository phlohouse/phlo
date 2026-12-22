"""Tests the Observatory workflow wizard HTTP surface.

Exercises the FastAPI app with an authenticated project:write token: listing
package contributions, proposal validation (graph nodes, stages), file
previews, and the write paths guarded behind project-write scope.
"""

from __future__ import annotations

import ast
import os
from collections.abc import Callable
from pathlib import Path

import pytest
from fastapi import HTTPException
from phlo.capabilities import WorkflowFilePreview, WorkflowProposal
from security_test_support import _regulated_api_boundary, authenticated_client  # noqa: F401

from phlo_api.observatory_api import observatory_workflow_wizard as wizard

client = authenticated_client("admin")


@pytest.fixture(autouse=True)
def _workflow_project_write_auth(monkeypatch: pytest.MonkeyPatch, tmp_path: Path):
    # Operations also list maintenance runs from telemetry; keep other tests' events out.
    monkeypatch.setenv("PHLO_TELEMETRY_PATH", str(tmp_path / "telemetry" / "events.jsonl"))
    monkeypatch.setenv(
        "PHLO_API_TOKENS",
        '{"project-token":{"subject":"operator","scopes":["project:write"]}}',
    )
    client.headers.update({"Authorization": "Bearer project-token"})
    yield
    client.headers.pop("Authorization", None)


def test_workflow_wizard_publish_does_not_replace_competing_destination(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    workflows = tmp_path / "workflows"
    workflows.mkdir()
    original_link = wizard.os.link
    injected: set[str] = set()

    def inject_competing_destination(
        source: str,
        destination: str,
        *,
        src_dir_fd: int | None = None,
        dst_dir_fd: int | None = None,
        follow_symlinks: bool = True,
    ) -> None:
        if destination not in injected:
            injected.add(destination)
            assert dst_dir_fd is not None
            descriptor = wizard.os.open(
                destination,
                os.O_WRONLY | os.O_CREAT | os.O_EXCL,
                0o600,
                dir_fd=dst_dir_fd,
            )
            try:
                wizard.os.write(descriptor, b"competing content")
            finally:
                wizard.os.close(descriptor)
        original_link(
            source,
            destination,
            src_dir_fd=src_dir_fd,
            dst_dir_fd=dst_dir_fd,
            follow_symlinks=follow_symlinks,
        )

    monkeypatch.setattr(wizard.os, "link", inject_competing_destination)
    fail_preview = WorkflowFilePreview(path="workflows/race-fail.py", content="generated")
    with pytest.raises(HTTPException) as error:
        wizard._apply_workflow_file(
            tmp_path,
            fail_preview,
            conflict_policy="fail-on-conflict",
        )

    skip_preview = WorkflowFilePreview(path="workflows/race-skip.py", content="generated")
    outcome = wizard._apply_workflow_file(
        tmp_path,
        skip_preview,
        conflict_policy="skip-if-exists",
    )

    assert error.value.status_code == 409
    assert outcome == "skipped"
    assert (workflows / "race-fail.py").read_text(encoding="utf-8") == "competing content"
    assert (workflows / "race-skip.py").read_text(encoding="utf-8") == "competing content"


def test_workflow_wizard_rejects_absolute_traversal_and_symlink_paths(tmp_path: Path) -> None:
    outside = tmp_path.parent / "outside-workflow-sentinel.py"
    cases = [
        "/tmp/absolute.py",
        "workflows/../outside.py",
        "workflows/../../outside.py",
    ]
    for path in cases:
        with pytest.raises(HTTPException) as error:
            wizard._validated_workflow_targets(
                tmp_path,
                WorkflowProposal(
                    workflow_name="unsafe",
                    domain="unsafe",
                    files=[WorkflowFilePreview(path=path, content="x")],
                ),
            )
        assert error.value.status_code == 400

    outside.mkdir(exist_ok=True)
    workflow_root = tmp_path / "workflows"
    workflow_root.mkdir()
    (workflow_root / "escape").symlink_to(outside, target_is_directory=True)
    with pytest.raises(HTTPException) as error:
        wizard._validated_workflow_targets(
            tmp_path,
            WorkflowProposal(
                workflow_name="unsafe",
                domain="unsafe",
                files=[WorkflowFilePreview(path="workflows/escape/file.py", content="x")],
            ),
        )
    assert error.value.status_code == 400


def test_workflow_wizard_integrity_key_is_stable_across_calls(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("PHLO_WORKFLOW_WIZARD_SECRET", raising=False)
    key_file = tmp_path / ".phlo" / "workflow-wizard" / "integrity.key"
    other_project = tmp_path / "other"
    other_project.mkdir()

    first = wizard._workflow_integrity_key(tmp_path)
    second = wizard._workflow_integrity_key(tmp_path)

    assert first == second
    assert key_file.read_bytes() == first
    assert len(first) == 32

    other_key = wizard._workflow_integrity_key(other_project)
    assert other_key != first
    other_key_file = other_project / ".phlo" / "workflow-wizard" / "integrity.key"
    assert other_key_file.read_bytes() == other_key


def test_workflow_wizard_apply_retries_after_completion_record_failure(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    proposal = wizard.build_workflow_proposal(
        tmp_path,
        wizard.ObservatoryWorkflowProposalRequest(
            workflow_name="customer_health",
            domain="customers",
            graph=wizard.ObservatoryWorkflowGraph(
                nodes=[
                    wizard.ObservatoryWorkflowGraphNode(
                        id="source",
                        contribution_id="dlt.rest-api-source",
                        stage="source",
                        values={"table_name": "orders"},
                    )
                ]
            ),
        ),
        issuer_subject="operator",
    )
    request = wizard.ObservatoryWorkflowActionRequest(
        action_id=proposal["actions"][0]["id"],
        proposal_id=proposal["proposal_id"],
    )
    original_write = wizard._write_state_json
    failed = False

    def fail_completion(
        project_root: Path,
        storage_name: str,
        filename: str,
        payload: dict[str, object],
    ) -> None:
        nonlocal failed
        if storage_name == "applied" and payload.get("status") == "succeeded" and not failed:
            failed = True
            raise OSError("simulated completion-record failure")
        original_write(project_root, storage_name, filename, payload)

    monkeypatch.setattr(wizard, "_write_state_json", fail_completion)
    with pytest.raises(OSError):
        wizard.apply_workflow_action(tmp_path, request, "operator")

    monkeypatch.setattr(wizard, "_write_state_json", original_write)
    result = wizard.apply_workflow_action(tmp_path, request, "operator")

    assert result.status == "succeeded"
    assert len(result.files) == len(proposal["files"])


def test_workflow_wizard_integrity_key_rejects_symlink(tmp_path: Path) -> None:
    state_dir = tmp_path / ".phlo" / "workflow-wizard"
    state_dir.mkdir(parents=True)
    outside = tmp_path / "outside.key"
    outside.write_bytes(b"attacker-controlled")
    (state_dir / "integrity.key").symlink_to(outside)

    with pytest.raises(HTTPException) as error:
        wizard._workflow_integrity_key(tmp_path)

    assert error.value.status_code == 503


def test_workflow_wizard_state_directory_rejects_symlink(tmp_path: Path) -> None:
    phlo_dir = tmp_path / ".phlo"
    phlo_dir.mkdir()
    outside = tmp_path / "outside-state"
    outside.mkdir()
    (phlo_dir / "workflow-wizard").symlink_to(outside, target_is_directory=True)

    with pytest.raises(HTTPException) as error:
        wizard._open_workflow_state_fd(tmp_path)

    assert error.value.status_code == 503


def test_workflow_wizard_state_writes_remain_anchored_after_directory_swap(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def swap_storage(
        project_root: Path,
        storage_name: str,
        outside: Path,
        original_open: Callable[..., int],
    ) -> int:
        fd = original_open(project_root, storage_name, create=True)
        storage = project_root / ".phlo" / "workflow-wizard" / storage_name
        backup = storage.with_name(f"{storage_name}-safe")
        storage.rename(backup)
        storage.symlink_to(outside, target_is_directory=True)
        return fd

    proposal_root = tmp_path / "issuance"
    proposal_root.mkdir()
    proposal_outside = tmp_path / "proposal-outside"
    proposal_outside.mkdir()
    original_open = wizard._open_state_storage_fd

    def swap_proposals(project_root: Path, storage_name: str, *, create: bool) -> int:
        if storage_name == "proposals":
            return swap_storage(project_root, storage_name, proposal_outside, original_open)
        return original_open(project_root, storage_name, create=create)

    monkeypatch.setattr(wizard, "_open_state_storage_fd", swap_proposals)
    proposal = wizard.build_workflow_proposal(
        proposal_root,
        wizard.ObservatoryWorkflowProposalRequest(
            workflow_name="customer_health",
            domain="customers",
            graph=wizard.ObservatoryWorkflowGraph(
                nodes=[
                    wizard.ObservatoryWorkflowGraphNode(
                        id="source",
                        contribution_id="dlt.rest-api-source",
                        stage="source",
                        values={"table_name": "orders"},
                    )
                ]
            ),
        ),
        issuer_subject="operator",
    )
    proposal_files = list(
        (proposal_root / ".phlo" / "workflow-wizard" / "proposals-safe").glob("*.json")
    )
    assert proposal_files
    assert not list(proposal_outside.iterdir())
    assert proposal["proposal_id"] in proposal_files[0].name

    applied_root = tmp_path / "applied-record"
    applied_dir = applied_root / ".phlo" / "workflow-wizard" / "applied"
    applied_dir.mkdir(parents=True)
    applied_outside = tmp_path / "applied-outside"
    applied_outside.mkdir()
    swapped = False

    def swap_applied(project_root: Path, storage_name: str, *, create: bool) -> int:
        nonlocal swapped
        fd = original_open(project_root, storage_name, create=create)
        if storage_name == "applied" and not swapped:
            swapped = True
            storage = project_root / ".phlo" / "workflow-wizard" / storage_name
            backup = storage.with_name("applied-safe")
            storage.rename(backup)
            storage.symlink_to(applied_outside, target_is_directory=True)
        return fd

    monkeypatch.setattr(wizard, "_open_state_storage_fd", swap_applied)
    wizard._write_state_json(applied_root, "applied", "claim.json", {"status": "applying"})

    assert (applied_root / ".phlo" / "workflow-wizard" / "applied-safe" / "claim.json").exists()
    assert not list(applied_outside.iterdir())


def test_workflow_wizard_escapes_caller_values_in_generated_python(tmp_path: Path) -> None:
    marker = tmp_path / "injected-marker"
    payload = f'" or __import__("os").system("touch {marker}") or "'
    proposal = wizard.build_workflow_proposal(
        tmp_path,
        wizard.ObservatoryWorkflowProposalRequest(
            workflow_name="customer_health",
            domain="customers",
            graph=wizard.ObservatoryWorkflowGraph(
                nodes=[
                    wizard.ObservatoryWorkflowGraphNode(
                        id="source",
                        contribution_id="sling.replication-source",
                        stage="source",
                        values={
                            "table_name": "orders",
                            "source_stream": payload,
                            "source_name": payload,
                            "schedule": payload,
                        },
                    )
                ]
            ),
        ),
        issuer_subject="operator",
    )

    generated = next(
        item["content"] for item in proposal["files"] if item["path"].endswith("_sling.py")
    )
    tree = ast.parse(generated)
    executable_calls = [
        node
        for node in ast.walk(tree)
        if isinstance(node, ast.Call)
        and (
            getattr(node.func, "id", None) == "__import__"
            or getattr(node.func, "attr", None) in {"system", "popen"}
        )
    ]
    assert executable_calls == [], "caller values must be emitted as inert data"
    compile(generated, "generated_sling.py", "exec")
    assert not marker.exists()


def test_workflow_wizard_uses_a_contribution_scaffold(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from phlo.capabilities import WorkflowScaffold, WorkflowScaffoldContext

    seen: list[WorkflowScaffoldContext] = []

    def scaffold(context: WorkflowScaffoldContext) -> WorkflowScaffold:
        seen.append(context)
        return WorkflowScaffold(
            files=[WorkflowFilePreview(path="transforms/staging/orders_clean.sql", content="x")],
            planned_models=["staging.orders_clean"],
        )

    monkeypatch.setattr(wizard, "_workflow_scaffolders", lambda: {"engine.model": scaffold})
    proposal = wizard.build_workflow_proposal(
        tmp_path,
        wizard.ObservatoryWorkflowProposalRequest(
            workflow_name="orders",
            domain="sales",
            graph=wizard.ObservatoryWorkflowGraph(
                nodes=[
                    wizard.ObservatoryWorkflowGraphNode(
                        id="source",
                        contribution_id="sling.replication-source",
                        stage="source",
                        values={"table_name": "orders", "unique_key": "order_id"},
                    ),
                    wizard.ObservatoryWorkflowGraphNode(
                        id="transform",
                        contribution_id="engine.model",
                        stage="transform",
                        values={"model_name": "orders_clean"},
                    ),
                ]
            ),
        ),
        issuer_subject="operator",
    )

    assert "transforms/staging/orders_clean.sql" in {item["path"] for item in proposal["files"]}
    assert seen[0].table_name == "orders"
    assert seen[0].values == {"model_name": "orders_clean"}


@pytest.mark.parametrize(
    ("auth", "secret"),
    [("bearer-token", "SHOP_API_TOKEN"), ("api-key-header", "SHOP_API_KEY"), ("none", None)],
)
def test_generated_dlt_asset_reads_its_credential_from_the_environment(auth, secret) -> None:
    from phlo_api.observatory_api.observatory_workflow_wizard import _render_dlt_asset

    source = _render_dlt_asset(
        "shop", "orders", "id", "https://shop.example", "0 1 * * *", "", "none", auth
    )

    compile(source, "orders.py", "exec")
    assert "${" not in source
    assert (secret in source) if secret else ("os.environ" not in source)
