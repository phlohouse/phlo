"""A forced regeneration reports, and keeps, hand edits it replaces (#1538)."""

from __future__ import annotations

import json
from typing import TYPE_CHECKING

from phlo.operations.generated_stack import BASELINE, digest
from phlo.plugins.compose.local_edits import describe, find_local_edits, keep_copies
from phlo.plugins.compose.service_files import prepare_service_files
from phlo.plugins.discovery import ServiceDefinition

if TYPE_CHECKING:
    from pathlib import Path

BUNDLED = "query.max-memory-per-node=256MB\nspill-enabled=true\n"


def _project(tmp_path: Path) -> tuple[Path, ServiceDefinition]:
    package = tmp_path / "package"
    package.mkdir()
    (package / "config.properties").write_text(BUNDLED)
    (package / "jvm.config").write_text("-Xmx1G\n")
    service = ServiceDefinition(
        name="trino",
        description="test",
        image="trino:1",
        files=[
            {"source": "config.properties", "dest": "trino/config.properties"},
            {"source": "jvm.config", "dest": "trino/jvm.config"},
        ],
        file_settings={
            "trino/config.properties": {
                "query.max-memory-per-node": "trino.guardrails.query_max_memory_per_node"
            }
        },
        source_path=package,
    )
    phlo_dir = tmp_path / "project" / ".phlo"
    (phlo_dir / "trino").mkdir(parents=True)
    (phlo_dir / "trino/config.properties").write_text(BUNDLED)
    (phlo_dir / "trino/jvm.config").write_text("-Xmx1G\n")
    files = {
        ".phlo/trino/config.properties": digest(BUNDLED.encode()),
        ".phlo/trino/jvm.config": digest(b"-Xmx1G\n"),
    }
    (phlo_dir / BASELINE).write_text(json.dumps({"files": files}))
    return phlo_dir, service


def test_an_edit_is_found_named_and_kept(tmp_path: Path) -> None:
    phlo_dir, service = _project(tmp_path)
    edited = BUNDLED.replace("256MB", "512MB")
    (phlo_dir / "trino/config.properties").write_text(edited)
    plan = prepare_service_files([service], phlo_dir)

    edits = find_local_edits(phlo_dir, plan, [service])
    kept = keep_copies(phlo_dir, edits)
    plan.write()

    assert [edit.path for edit in edits] == ["trino/config.properties"]
    assert edits[0].edited_lines == ("query.max-memory-per-node=512MB",)
    assert kept is not None
    assert (kept / "trino/config.properties").read_text() == edited
    assert (phlo_dir / "trino/config.properties").read_text() == BUNDLED
    text = "\n".join(describe(edits, kept, phlo_dir.parent))
    assert "trino.guardrails.query_max_memory_per_node" in text
    assert "replaced-edits/" in text


def test_an_edit_without_a_setting_points_at_a_file_override(tmp_path: Path) -> None:
    phlo_dir, service = _project(tmp_path)
    (phlo_dir / "trino/jvm.config").write_text("-Xmx4G\n")
    plan = prepare_service_files([service], phlo_dir)

    text = "\n".join(describe(find_local_edits(phlo_dir, plan, [service]), None, tmp_path))

    assert "infrastructure.services.trino.files.trino/jvm.config" in text


def test_unedited_and_unrecorded_files_are_not_reported(tmp_path: Path) -> None:
    phlo_dir, service = _project(tmp_path)
    plan = prepare_service_files([service], phlo_dir)
    assert find_local_edits(phlo_dir, plan, [service]) == []

    (phlo_dir / BASELINE).unlink()
    (phlo_dir / "trino/jvm.config").write_text("-Xmx4G\n")
    assert find_local_edits(phlo_dir, plan, [service]) == []
