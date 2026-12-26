"""Click commands for compliance evidence packs.

``export-evidence`` bundles audit records and signatures into a signed pack;
``verify-evidence`` re-checks pack integrity. Both exit nonzero on failure.

Wired into the phlo CLI main as the compliance command group.
"""

from __future__ import annotations

import json
import platform
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import click

from phlo.audit.operations import operations_log, read_operations
from phlo.cli.output import echo_json, json_option
from phlo.compliance.evidence.pack import (
    EvidenceKeyError,
    create_evidence_pack,
    verify_evidence_pack,
)
from phlo.config.env import resolve_project_root
from phlo.config.settings import get_settings
from phlo.identity.authority import IdentityAuthority
from phlo.installed_packages import installed_phlo_packages
from phlo.logging import get_logger
from phlo.plugins.observatory_settings import (
    ObservatorySettingsStorageConfig,
    StorageUnavailableError,
)
from phlo.security.mode import is_regulated

logger = get_logger(__name__)


def _ensure_compliance_capabilities() -> None:
    """Ensure compliance capabilities are available."""


def _json_lines(path: Path) -> list[dict[str, Any]]:
    try:
        return [json.loads(line) for line in path.read_text().splitlines() if line.strip()]
    except ValueError as exc:
        raise ValueError(f"{path} is not JSON lines: {exc}") from exc


def _stored_signatures() -> list[dict[str, Any]]:
    """What people signed. Signing needs the shared database, so without it there is none."""
    if ObservatorySettingsStorageConfig().observatory_settings_backend != "postgres":
        return []
    return IdentityAuthority().every_signature()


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
    _ensure_compliance_capabilities()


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
    help="JSONL file with audit records, instead of the project's own audit log.",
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
    "--without-signatures",
    is_flag=True,
    help="Leave the signatures out, for a project without the database that keeps them.",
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
    without_signatures: bool,
    output_json: bool,
):
    """Export a compliance evidence pack.

    Creates a tamper-evident ZIP archive with the project's audit log, the
    signatures in its database, and a description of the installed system.

    The archive is authenticated with HMAC-SHA256 using key material
    from the ``PHLO_EVIDENCE_HMAC_KEY`` or ``PHLO_AUDIT_HMAC_KEY``
    environment variable.  Export fails when no key is available.

    Examples:
        phlo compliance export-evidence -o evidence.zip --created-by admin@example.com
        phlo compliance export-evidence -o evidence.zip --created-by admin@example.com --domain sox

    Exit code 0 means export succeeded. Non-zero means failures occurred.
    """
    try:
        audit_data = (
            _json_lines(audit_records)
            if audit_records
            else read_operations(operations_log(resolve_project_root()))
        )
        if signatures:
            sig_data = _json_lines(signatures)
        else:
            sig_data = [] if without_signatures else _stored_signatures()
        manifest_data = json.loads(manifest.read_text()) if manifest else _this_system()
    except StorageUnavailableError as e:
        click.echo(
            f"Evidence export failed: the signatures cannot be read ({e}). Start the "
            "services, or add --without-signatures if nobody signs anything here.",
            err=True,
        )
        sys.exit(1)
    except (OSError, ValueError) as e:
        click.echo(f"Evidence export failed: {e}", err=True)
        sys.exit(1)
    if not audit_data:
        click.echo("The audit log has no records, so the pack holds none.", err=True)

    try:
        pack = create_evidence_pack(
            created_by=created_by,
            compliance_domain=domain,
            description=description,
            audit_records=audit_data,
            signatures=sig_data,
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
                }
            )
            sys.exit(0)
        click.echo(f"Evidence pack created: {output}")
        click.echo(f"  Pack ID: {pack.manifest.pack_id}")
        click.echo(f"  Created: {pack.manifest.created_at}")
        click.echo(f"  Records: {pack.manifest.record_count}")
        click.echo(f"  Files: {pack.manifest.file_count}")

    except EvidenceKeyError as e:
        click.echo(f"Evidence export failed: {e}", err=True)
        sys.exit(1)
    except Exception as e:
        logger.exception("evidence_export_failed")
        click.echo(f"Evidence export failed: {e}", err=True)
        sys.exit(1)

    sys.exit(0)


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
                click.echo(f"Evidence pack did not verify: {zip_path}", err=True)
                sys.exit(1)
            sys.exit(0)

        if result.get("valid"):
            click.echo(f"Evidence pack is valid: {zip_path}")
            click.echo(f"  Pack ID: {result.get('pack_id', 'unknown')}")
            click.echo(f"  Created: {result.get('created_at', 'unknown')}")
            click.echo(f"  Files: {result.get('file_count', 0)}")
            click.echo(f"  Records: {result.get('record_count', 0)}")
            click.echo(f"  Format: v{result.get('format_version', '?')}")
            click.echo(f"  Key ID: {result.get('key_id', 'unknown')}")
            sys.exit(0)
        else:
            error = result.get("error")
            fmt = result.get("format_version")
            if fmt == 1:
                click.echo(f"Evidence pack is unsigned (format version 1): {zip_path}", err=True)
                click.echo(f"  {error}", err=True)
            else:
                click.echo(f"Evidence pack verification failed: {error}", err=True)
            sys.exit(1)

    except Exception as e:
        logger.exception("evidence_verification_failed")
        click.echo(f"Evidence verification failed: {e}", err=True)
        sys.exit(1)
