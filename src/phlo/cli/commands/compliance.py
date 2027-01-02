"""Click commands for compliance evidence packs.

``export-evidence`` bundles the audit logs, run records and signatures into a signed pack;
``verify-evidence`` re-checks pack integrity. Both exit nonzero on failure.

Wired into the phlo CLI main as the compliance command group.
"""

from __future__ import annotations

import json
import platform
import sqlite3
import sys
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import click

from phlo.audit.operations import operations_log, read_operations
from phlo.capabilities.runtime import configured_project_id
from phlo.cli import show
from phlo.cli.commands.evidence_database import DatabaseUnreadableError, read_project_database
from phlo.cli.output import echo_json, json_option, user_error
from phlo.compliance.evidence.database import RUN_TABLES, nothing, read_local_runs
from phlo.compliance.evidence.pack import (
    EvidenceKeyError,
    create_evidence_pack,
    verify_evidence_pack,
)
from phlo.config.env import resolve_project_root
from phlo.config.process import get_process_settings
from phlo.config.settings import get_settings
from phlo.installed_packages import installed_phlo_packages
from phlo.logging import get_logger
from phlo.security.mode import is_regulated

logger = get_logger(__name__)


def _json_lines(path: Path) -> list[dict[str, Any]]:
    try:
        return [json.loads(line) for line in path.read_text().splitlines() if line.strip()]
    except ValueError as exc:
        raise ValueError(f"{path} is not JSON lines: {exc}") from exc


@dataclass
class _Collected:
    """What goes into a pack, and what its ``contents.json`` says about it."""

    audit_records: list[dict[str, Any]]
    signed_audit: list[dict[str, Any]]
    signatures: list[dict[str, Any]]
    runs: dict[str, list[dict[str, Any]]]
    chains: list[dict[str, Any]]
    database: str
    """``read``, ``none`` for a project without one, or ``left out``."""

    def contents(self) -> dict[str, Any]:
        """Count what is here, so that a reader sees what is missing."""
        return {
            "database": self.database,
            "audit_records": len(self.audit_records),
            "signed_audit_log": {"records": len(self.signed_audit), "chains": self.chains},
            "signatures": len(self.signatures),
            "runs": {kind: len(records) for kind, records in self.runs.items()},
        }


def _merged(
    first: dict[str, list[dict[str, Any]]], second: dict[str, list[dict[str, Any]]]
) -> dict[str, list[dict[str, Any]]]:
    """Both stores' run records, each once: a project that moved has some in both."""
    merged: dict[str, list[dict[str, Any]]] = {}
    for kind in RUN_TABLES:
        records = {
            json.dumps(record, sort_keys=True): record
            for record in [*first.get(kind, []), *second.get(kind, [])]
        }
        if records:
            merged[kind] = list(records.values())
    return merged


def _collect(
    audit_records: Path | None, signatures: Path | None, without_database: bool
) -> _Collected:
    root = resolve_project_root()
    project_id = configured_project_id()
    found = None if without_database else read_project_database(project_id)
    stored = found or nothing()
    runs_file = Path(
        get_process_settings().get("PHLO_RUN_EVIDENCE_SQLITE_PATH", "")
        or ".phlo/run-evidence.sqlite"
    )
    try:
        local_runs = read_local_runs(root / runs_file, project_id)
    except sqlite3.Error as exc:
        raise ValueError(f"{runs_file} cannot be read: {exc}") from exc
    return _Collected(
        audit_records=(
            _json_lines(audit_records) if audit_records else read_operations(operations_log(root))
        ),
        # The file that somebody gives stands for both audit logs.
        signed_audit=[] if audit_records else stored["signed_audit"],
        chains=[] if audit_records else stored["chains"],
        signatures=_json_lines(signatures) if signatures else stored["signatures"],
        runs=_merged(stored["runs"], local_runs),
        database="left out" if without_database else "read" if found else "none",
    )


def _say_what_is_wrong(collected: _Collected) -> None:
    """Warn about a pack that holds no log, or a log that somebody changed."""
    if not collected.audit_records and not collected.signed_audit:
        show.warning("The audit log has no records, so the pack holds none.")
    for chain in collected.chains:
        if chain["intact"] is False:
            show.warning(
                f"The signed audit log of {chain['surface']} was changed after it was written. "
                f"The pack holds it as it is. {chain['problem']}."
            )
        elif chain["intact"] is None:
            show.warning(
                f"The signed audit log of {chain['surface']} is in the pack, unchecked: "
                f"{chain['problem']}."
            )


def _this_system() -> dict[str, Any]:
    """Describe this installation: versions, environment, and how it is secured."""
    versions = installed_phlo_packages()
    return {
        "captured_at": datetime.now(UTC).isoformat(),
        "phlo_version": versions.get("phlo"),
        "packages": versions,
        "python": platform.python_version(),
        "platform": platform.platform(),
        "environment": get_settings().phlo_environment,
        "regulated": is_regulated(),
    }


@click.group(name="compliance")
def compliance_group():
    """Manage compliance features and evidence.

    This command group provides tools for:
    - Exporting compliance evidence packs
    - Verifying evidence integrity
    - Managing access governance

    For regulated deployments, evidence packs are used to demonstrate
    compliance during audits.
    """


@compliance_group.command(name="export-evidence")
@click.option(
    "--output",
    "-o",
    type=click.Path(path_type=Path),
    required=True,
    help="Output path for the evidence pack ZIP file.",
)
@click.option(
    "--created-by",
    required=True,
    help="Subject creating the evidence pack (email or user ID).",
)
@click.option(
    "--domain",
    help="Compliance domain (e.g., sox, hipaa, pci).",
)
@click.option(
    "--description",
    "-d",
    help="Description of the evidence pack.",
)
@click.option(
    "--audit-records",
    type=click.Path(exists=True, dir_okay=False, path_type=Path),
    help="JSONL file with audit records, instead of the project's own audit logs.",
)
@click.option(
    "--signatures",
    type=click.Path(exists=True, dir_okay=False, path_type=Path),
    help="JSONL file with signatures, instead of those in the project's database.",
)
@click.option(
    "--manifest",
    type=click.Path(exists=True, dir_okay=False, path_type=Path),
    help="JSON file that describes the system, instead of this installation.",
)
@click.option(
    "--without-database",
    is_flag=True,
    help="Leave out what only the database holds: the signed audit log, signatures and its run records.",
)
@json_option
def export_evidence(
    output: Path,
    created_by: str,
    domain: str | None,
    description: str | None,
    audit_records: Path | None,
    signatures: Path | None,
    manifest: Path | None,
    without_database: bool,
    output_json: bool,
):
    """Export a compliance evidence pack.

    Creates a tamper-evident ZIP archive with the project's audit logs, the
    records of its runs, what people signed, and a description of the
    installed system. The signed audit log is checked on the way, and the
    pack's contents.json says what it holds and whether that log is intact.

    The archive is authenticated with HMAC-SHA256 using key material
    from the ``PHLO_EVIDENCE_HMAC_KEY`` or ``PHLO_AUDIT_HMAC_KEY``
    environment variable.  Export fails when no key is available.

    Examples:
        phlo compliance export-evidence -o evidence.zip --created-by admin@example.com
        phlo compliance export-evidence -o evidence.zip --created-by admin@example.com --domain sox

    Exit code 0 means export succeeded. Non-zero means failures occurred.
    """
    try:
        collected = _collect(audit_records, signatures, without_database)
        manifest_data = json.loads(manifest.read_text()) if manifest else _this_system()
    except DatabaseUnreadableError as e:
        raise user_error(
            "the project's database cannot be read, so there is no evidence pack",
            details=[
                str(e),
                "It holds the signed audit log, the signatures and the run records. "
                "--without-database makes a pack that lacks them, and says so.",
            ],
            run="phlo services start",
        ) from e
    except (OSError, ValueError) as e:
        raise user_error("the evidence could not be read", details={"Reason": e}) from e
    _say_what_is_wrong(collected)

    try:
        pack = create_evidence_pack(
            created_by=created_by,
            compliance_domain=domain,
            description=description,
            audit_records=collected.audit_records,
            signed_audit=collected.signed_audit,
            signatures=collected.signatures,
            runs=collected.runs,
            contents=collected.contents(),
            manifest_data=manifest_data,
        )

        output.parent.mkdir(parents=True, exist_ok=True)
        pack.write_zip(output)

        if output_json:
            echo_json(
                {
                    "path": str(output),
                    "pack_id": pack.manifest.pack_id,
                    "created_at": str(pack.manifest.created_at),
                    "records": pack.manifest.record_count,
                    "files": pack.manifest.file_count,
                    "contents": collected.contents(),
                }
            )
            return
        show.done(
            "Made the evidence pack",
            [
                ("File", output),
                ("Commands", len(collected.audit_records)),
                ("Audit log", len(collected.signed_audit)),
                ("Signatures", len(collected.signatures)),
                ("Runs", len(collected.runs.get("pipeline_run", []))),
                ("Files", pack.manifest.file_count),
                ("Pack", pack.manifest.pack_id),
                ("Made", show.minute(pack.manifest.created_at)),
            ],
            next=[(f"phlo compliance verify-evidence {output}", "check that nobody changed it")],
        )
    except EvidenceKeyError as e:
        raise user_error("the evidence pack was not made", details={"Reason": e}) from e
    except Exception as e:
        logger.exception("evidence_export_failed")
        raise user_error("the evidence pack was not made", details={"Reason": e}) from e


@compliance_group.command(name="verify-evidence")
@click.argument("zip_path", type=click.Path(exists=True, path_type=Path))
@json_option
def verify_evidence(zip_path: Path, output_json: bool):
    """Verify the integrity of an evidence pack.

    Checks that the evidence pack has not been tampered with by
    validating the HMAC-SHA256 signature over the canonical
    ``checksums.json`` bytes using key material from the
    ``PHLO_EVIDENCE_HMAC_KEY`` or ``PHLO_AUDIT_HMAC_KEY`` environment
    variable.

    ``valid`` means the pack's integrity is externally authenticated,
    not merely internally checksum-consistent.  Unsigned version-1
    packs and packs with missing key material fail verification.

    Examples:
        phlo compliance verify-evidence evidence.zip

    Exit code 0 means verification passed. Non-zero means failures occurred.
    """
    try:
        result = verify_evidence_pack(zip_path)

        if output_json:
            echo_json({"path": str(zip_path), **result})
            if not result.get("valid"):
                show.raw(f"Evidence pack did not verify: {zip_path}", err=True)
                sys.exit(1)
            sys.exit(0)

        if result.get("valid"):
            show.done(
                f"{zip_path} is as it was signed",
                [
                    ("Pack", result.get("pack_id", "unknown")),
                    ("Made", show.minute(result.get("created_at"))),
                    ("Records", result.get("record_count", 0)),
                    ("Files", result.get("file_count", 0)),
                    ("Format", f"v{result.get('format_version', '?')}"),
                    ("Key", result.get("key_id", "unknown")),
                ],
            )
            return
        why = (
            "It has no signature (format version 1)"
            if result.get("format_version") == 1
            else "It is not what was signed"
        )
        show.failed(
            f"{zip_path} cannot be trusted", [("Because", why), ("Found", result.get("error"))]
        )
        sys.exit(1)
    except Exception as e:
        logger.exception("evidence_verification_failed")
        raise user_error(f"{zip_path} could not be checked", details={"Reason": e}) from e
