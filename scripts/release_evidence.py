#!/usr/bin/env python3
"""Canonical phlo release-candidate evidence bundles.

One evidence bundle records every required runtime demonstration executed
against one immutable candidate BOM: the candidate identity pair, the digest
of every artifact actually exercised, the executing environment identity, UTC
timestamps, one structured result per demonstration, and a pass/fail
conclusion. The bundle is sanitized (secret-shaped values never enter it),
canonical (sorted keys, no whitespace), BOM-bound (it names the exact
canonical candidate digest it qualifies), and checksummed (a SHA-256 over the
canonical bundle content, excluding the checksum itself).

``validate_bundle`` re-derives every invariant and is exposed through
``scripts/validate_release_evidence.py``.
"""

from __future__ import annotations

import hashlib
import json
import re
from datetime import UTC, datetime
from typing import TYPE_CHECKING

import release_candidate_bom

if TYPE_CHECKING:
    from pathlib import Path

EVIDENCE_SCHEMA = "phlo.release-candidate-evidence/v1"

#: Every required runtime demonstration the golden-path runner must record
#: before a bundle can carry a ``passed`` conclusion.
REQUIRED_DEMONSTRATIONS: tuple[tuple[str, str], ...] = (
    ("candidate_bom_verification", "Candidate BOM verification"),
    ("operator_installation", "Exact BOM artifact installation"),
    ("observatory_fresh_install", "Fresh installed Observatory journey"),
    ("observatory_retained_upgrade", "Retained-volume Observatory upgrade journey"),
    ("lakehouse_upgrade_rollback", "In-place upgrade from the previous release and rollback"),
    (
        "lakehouse_upgrade_skip_release",
        "In-place upgrade from the release before the previous one (N-2) and rollback",
    ),
    ("project_scaffold", "Project scaffold from installed artifacts"),
    ("production_preflight", "Production readiness preflight"),
    ("negative_security", "Negative security enforcement"),
    ("stack_start", "Exact image digest stack start without build"),
    ("ingestion_materialization", "Ingestion materialization"),
    ("storage_probe", "Object storage readiness and owned write"),
    ("row_query_initial", "Initial row query"),
    ("transformation_materialization", "Transformation materialization"),
    ("row_query_transform", "Transformed row query"),
    ("wap_configuration", "WAP configuration"),
    ("wap_promotion", "WAP materialization and promotion"),
    ("wap_rejection", "WAP quality rejection"),
    ("run_report", "Run report and scoped denial"),
    ("api_access_matrix", "API access matrix (401, 403 with audit, 503)"),
    ("alert_delivery", "Alert delivery from one alerts: setting"),
    ("plan_first_maintenance", "Plan-first table maintenance"),
    ("backup_creation", "Whole-lakehouse backup creation"),
    ("backup_verification", "Independent backup verification"),
    ("restore_in_place", "Wipe and in-place restore"),
    ("row_query_final", "Final row query"),
    ("openbao_secret_provider", "Stack secrets from OpenBao (phlo secrets use openbao)"),
    ("support_boundary_consistency", "Support-boundary consistency"),
)


def required_demonstrations(qualification: str) -> tuple[tuple[str, str], ...]:
    """Alpha artifacts do not certify a production deployment."""
    production_only = {"production_preflight"}
    return tuple(
        item
        for item in REQUIRED_DEMONSTRATIONS
        if qualification != "artifact" or item[0] not in production_only
    )


STATUS_PASSED = "passed"
STATUS_FAILED = "failed"
CONCLUSION_PASSED = "passed"
CONCLUSION_FAILED = "failed"
_SECRET_KEY_RE = re.compile(
    r"secret|password|passwd|token|credential|authorization|api[-_]?key|"
    r"private[-_]?key|access[-_]?key|bearer|cookie",
    re.IGNORECASE,
)
_REDACTED = "[REDACTED]"


class EvidenceError(ValueError):
    """An evidence bundle is not canonical, sanitized, or BOM-bound."""


def utc_now() -> str:
    """Return the current UTC time as a sortable ISO-8601 string."""
    return datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def canonical_json(value: object) -> bytes:
    """Return the canonical encoding of one JSON value (sorted keys, no whitespace)."""
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode(
        "utf-8"
    )


def sanitize(value: object) -> object:
    """Return a deep copy with every secret-shaped key's value redacted."""
    if isinstance(value, dict):
        return {
            str(key): (_REDACTED if _SECRET_KEY_RE.search(str(key)) else sanitize(item))
            for key, item in value.items()
        }
    if isinstance(value, list):
        return [sanitize(item) for item in value]
    if isinstance(value, tuple):
        return [sanitize(item) for item in value]
    return value


def bundle_checksum(bundle: dict[str, object]) -> str:
    """Compute the bundle's SHA-256 over its canonical content without the checksum."""
    content = {key: value for key, value in bundle.items() if key != "checksum"}
    return hashlib.sha256(canonical_json(content)).hexdigest()


def new_bundle(
    *,
    release_commit: str,
    canonical_candidate_digest: str,
    artifact_count: int,
    environment: dict[str, object],
) -> dict[str, object]:
    """Start one evidence bundle for a candidate identity pair."""
    started = utc_now()
    bundle: dict[str, object] = {
        "schema": EVIDENCE_SCHEMA,
        "candidate": {
            "release_commit": release_commit,
            "canonical_candidate_digest": canonical_candidate_digest,
            "artifact_count": artifact_count,
        },
        "environment": sanitize(environment) | {"clean_host": True, "source_checkout": False},
        "started_utc": started,
        "finished_utc": started,
        "conclusion": CONCLUSION_FAILED,
        "demonstrations": [],
        "artifacts_exercised": [],
        "failure": None,
        "checksum": {"algorithm": "sha256", "value": ""},
    }
    bundle["checksum"] = {"algorithm": "sha256", "value": bundle_checksum(bundle)}
    return bundle


def record_demonstration(
    bundle: dict[str, object],
    *,
    demonstration_id: str,
    title: str,
    status: str,
    result: dict[str, object],
    artifacts: list[dict[str, object]] | None = None,
    error: str | None = None,
    started_utc: str | None = None,
    finished_utc: str | None = None,
) -> None:
    """Append one structured demonstration result and re-seal the bundle."""
    demonstrations = bundle["demonstrations"]
    if not isinstance(demonstrations, list):
        raise EvidenceError("bundle demonstrations must be a list")
    entry = sanitize(
        {
            "id": demonstration_id,
            "title": title,
            "status": status,
            "started_utc": started_utc or utc_now(),
            "finished_utc": finished_utc or utc_now(),
            "result": result,
            "artifacts": artifacts or [],
            "error": error,
        }
    )
    if not isinstance(entry, dict):
        raise EvidenceError("demonstration entry must be an object")
    demonstrations.append(entry)
    exercised = {
        json.dumps(artifact, sort_keys=True) for artifact in demonstrations[-1]["artifacts"]
    }
    existing = bundle["artifacts_exercised"]
    if isinstance(existing, list):
        for artifact in existing:
            exercised.add(json.dumps(artifact, sort_keys=True))
    # The set already contains canonical JSON strings. Decode once so later
    # demonstrations deduplicate objects instead of repeatedly escaping strings.
    bundle["artifacts_exercised"] = [json.loads(item) for item in sorted(exercised)]
    bundle["checksum"] = {"algorithm": "sha256", "value": bundle_checksum(bundle)}


def finalize_bundle(bundle: dict[str, object]) -> dict[str, object]:
    """Set the terminal conclusion and failure record, then re-seal the checksum."""
    demonstrations = bundle.get("demonstrations")
    if not isinstance(demonstrations, list):
        raise EvidenceError("bundle demonstrations must be a list")
    failed = [
        demonstration
        for demonstration in demonstrations
        if isinstance(demonstration, dict) and demonstration.get("status") != STATUS_PASSED
    ]
    if failed:
        bundle["conclusion"] = CONCLUSION_FAILED
        first = failed[0]
        bundle["failure"] = {
            "demonstration": first.get("id"),
            "error": first.get("error"),
        }
    else:
        bundle["conclusion"] = CONCLUSION_PASSED
        bundle["failure"] = None
    if bundle["conclusion"] == CONCLUSION_FAILED and not bundle["failure"]:
        bundle["failure"] = {
            "demonstration": None,
            "error": "no demonstration completed",
        }
    bundle["finished_utc"] = utc_now()
    bundle["checksum"] = {"algorithm": "sha256", "value": bundle_checksum(bundle)}
    return bundle


def merge_bundles(parts: list[dict[str, object]]) -> dict[str, object]:
    """Combine the bundles of golden-path parts that ran on separate runners.

    Every part must be a valid bundle for the same candidate and qualification.
    A demonstration may appear in several parts (each part verifies the BOM)
    only with an identical result; any other repeat is an error. The merged
    bundle passes only when every part passed.
    """
    if not parts:
        raise EvidenceError("no evidence bundles to merge")
    for part in parts:
        if part.get("schema") != EVIDENCE_SCHEMA:
            raise EvidenceError(f"bundle schema must be {EVIDENCE_SCHEMA!r}")
        _validate_checksum(part)
        _validate_demonstrations(part)
    first = parts[0]
    for part in parts[1:]:
        for field in ("candidate", "qualification"):
            if part.get(field) != first.get(field):
                raise EvidenceError(f"evidence parts disagree on {field}")
    demonstrations: list[dict[str, object]] = []
    by_id: dict[str, dict[str, object]] = {}
    exercised: set[str] = set()
    for part in parts:
        for demonstration in part["demonstrations"]:
            key = str(demonstration["id"])
            if key in by_id:
                if by_id[key]["result"] != demonstration["result"] or (
                    by_id[key]["status"] != demonstration["status"]
                ):
                    raise EvidenceError(f"evidence parts disagree on {key!r}")
                continue
            by_id[key] = demonstration
            demonstrations.append(demonstration)
        for artifact in part.get("artifacts_exercised") or []:
            exercised.add(json.dumps(artifact, sort_keys=True))
    merged: dict[str, object] = {
        **first,
        "environment": first["environment"] | {"parts": [part["environment"] for part in parts]},
        "started_utc": min(str(part["started_utc"]) for part in parts),
        "demonstrations": demonstrations,
        "artifacts_exercised": [json.loads(item) for item in sorted(exercised)],
    }
    failed = [part["failure"] for part in parts if part.get("conclusion") != CONCLUSION_PASSED]
    merged["conclusion"] = CONCLUSION_FAILED if failed else CONCLUSION_PASSED
    merged["failure"] = failed[0] if failed else None
    merged["finished_utc"] = max(str(part["finished_utc"]) for part in parts)
    merged["checksum"] = {"algorithm": "sha256", "value": bundle_checksum(merged)}
    return merged


def _validate_candidate(bundle: dict[str, object]) -> dict[str, object]:
    candidate = bundle.get("candidate")
    if not isinstance(candidate, dict):
        raise EvidenceError("bundle candidate must be an object")
    for field in ("release_commit", "canonical_candidate_digest", "artifact_count"):
        if field not in candidate:
            raise EvidenceError(f"bundle candidate is missing {field!r}")
    return candidate


def _validate_checksum(bundle: dict[str, object]) -> None:
    checksum = bundle.get("checksum")
    if (
        not isinstance(checksum, dict)
        or checksum.get("algorithm") != "sha256"
        or not isinstance(checksum.get("value"), str)
        or not re.fullmatch(r"[0-9a-f]{64}", str(checksum["value"]))
    ):
        raise EvidenceError("bundle checksum must be a sha256 hex value")
    recomputed = bundle_checksum(bundle)
    if checksum["value"] != recomputed:
        raise EvidenceError(
            f"bundle checksum mismatch: recorded {checksum['value']!r}, "
            f"canonical content hashes to {recomputed!r}"
        )


def _validate_demonstration(index: int, demonstration: object, seen: set[str]) -> None:
    if not isinstance(demonstration, dict):
        raise EvidenceError(f"demonstration {index} must be an object")
    for field in ("id", "title", "status", "started_utc", "finished_utc", "result"):
        if field not in demonstration:
            raise EvidenceError(f"demonstration {index} is missing {field!r}")
    if not isinstance(demonstration["result"], dict):
        raise EvidenceError(f"demonstration {index} result must be an object")
    if demonstration["status"] not in (STATUS_PASSED, STATUS_FAILED):
        raise EvidenceError(
            f"demonstration {index} status must be {STATUS_PASSED!r} or {STATUS_FAILED!r}"
        )
    if demonstration["id"] in seen:
        raise EvidenceError(f"demonstration {demonstration['id']!r} is recorded twice")
    seen.add(str(demonstration["id"]))
    if not _is_sanitized(demonstration):
        raise EvidenceError(f"demonstration {index} carries a secret-shaped value")


def _validate_demonstrations(bundle: dict[str, object]) -> tuple[list[dict[str, object]], set[str]]:
    """Validate each demonstration and return them with the set of recorded ids."""
    demonstrations = bundle.get("demonstrations")
    if not isinstance(demonstrations, list):
        raise EvidenceError("bundle demonstrations must be a list")
    seen: set[str] = set()
    for index, demonstration in enumerate(demonstrations):
        _validate_demonstration(index, demonstration, seen)
    return demonstrations, seen


def _validate_conclusion(
    bundle: dict[str, object],
    demonstrations: list[dict[str, object]],
    seen: set[str],
    qualification: str,
) -> None:
    conclusion = bundle.get("conclusion")
    if conclusion not in (CONCLUSION_PASSED, CONCLUSION_FAILED):
        raise EvidenceError(
            f"bundle conclusion must be {CONCLUSION_PASSED!r} or {CONCLUSION_FAILED!r}"
        )
    if conclusion != CONCLUSION_PASSED:
        if not bundle.get("failure"):
            raise EvidenceError("failed bundle must carry a failure record")
        return
    missing = [
        title
        for demonstration_id, title in required_demonstrations(qualification)
        if demonstration_id not in seen
    ]
    if missing:
        raise EvidenceError(f"passed bundle is missing demonstrations: {missing!r}")
    failed = [
        str(demonstration["id"])
        for demonstration in demonstrations
        if demonstration["status"] != STATUS_PASSED
    ]
    if failed:
        raise EvidenceError(f"passed bundle records failed demonstrations: {failed!r}")


def _validate_bom_binding(
    candidate: dict[str, object], exercised: list[object], bom: dict[str, object]
) -> None:
    canonical_digest = str(bom.get("canonical_candidate_digest", ""))
    if candidate["canonical_candidate_digest"] != canonical_digest:
        raise EvidenceError(
            "bundle is bound to candidate "
            f"{candidate['canonical_candidate_digest']!r}, but the BOM is candidate "
            f"{canonical_digest!r}"
        )
    if candidate.get("release_commit") != bom.get("release_commit"):
        raise EvidenceError("bundle release_commit does not match the BOM release_commit")
    bom_digests = {str(artifact["digest"]) for artifact in bom.get("artifacts", [])}
    unknown = [
        str(artifact.get("digest"))
        for artifact in exercised
        if isinstance(artifact, dict) and str(artifact.get("digest")) not in bom_digests
    ]
    if unknown:
        raise EvidenceError(f"bundle exercised artifacts outside the BOM: {sorted(set(unknown))!r}")


def validate_bundle(bundle: object, bom: dict[str, object] | None = None) -> dict[str, object]:
    """Re-derive every bundle invariant; optionally bind it to a BOM document.

    Returns the validated bundle. Raises :class:`EvidenceError` when the bundle
    is not canonical, not sanitized, not checksummed, or incomplete.
    """
    if not isinstance(bundle, dict):
        raise EvidenceError("evidence bundle must be a JSON object")
    if bundle.get("schema") != EVIDENCE_SCHEMA:
        raise EvidenceError(f"bundle schema must be {EVIDENCE_SCHEMA!r}")
    candidate = _validate_candidate(bundle)
    _validate_checksum(bundle)
    required = release_candidate_bom.qualification_profile(bom) if bom else "production"
    qualification = str(bundle.get("qualification", "production"))
    # Production scope runs every demonstration, so it may qualify a candidate
    # more strictly than required, never less.
    if qualification != required and (required, qualification) != ("artifact", "production"):
        raise EvidenceError(
            "bundle qualification does not match the candidate's required qualification"
        )
    demonstrations, seen = _validate_demonstrations(bundle)
    _validate_conclusion(bundle, demonstrations, seen, qualification)
    exercised = bundle.get("artifacts_exercised")
    if not isinstance(exercised, list):
        raise EvidenceError("bundle artifacts_exercised must be a list")
    if bom is not None:
        _validate_bom_binding(candidate, exercised, bom)
    return bundle


def _is_sanitized(value: object) -> bool:
    """Require secret-shaped fields to be empty or carry the canonical redaction."""
    if isinstance(value, dict):
        for key, item in value.items():
            if _SECRET_KEY_RE.search(str(key)) and item not in (None, "", [], {}, _REDACTED):
                return False
            if not _is_sanitized(item):
                return False
        return True
    if isinstance(value, list):
        return all(_is_sanitized(item) for item in value)
    return True


def load_bundle(path: Path) -> dict[str, object]:
    """Load one evidence bundle from disk."""
    try:
        bundle = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise EvidenceError(f"could not read evidence bundle {path}: {exc}") from exc
    if not isinstance(bundle, dict):
        raise EvidenceError(f"evidence bundle {path} is not a JSON object")
    return bundle


def write_bundle(bundle: dict[str, object], path: Path) -> None:
    """Write one bundle as canonical, sorted JSON."""
    path.parent.mkdir(parents=True, exist_ok=True)
    rendered = json.dumps(bundle, indent=2, sort_keys=True, ensure_ascii=False) + "\n"
    path.write_text(rendered, encoding="utf-8")
