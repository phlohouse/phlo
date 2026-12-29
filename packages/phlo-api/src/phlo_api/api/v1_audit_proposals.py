"""Constrained declarative source generation for reviewed asset checks."""

from __future__ import annotations

import ast
import hashlib
import json
import keyword
import re
from datetime import UTC, datetime
from difflib import unified_diff
from pathlib import Path
from typing import Annotated, Any, Literal

from phlo.project_layout import CHECKS, part_of
from pydantic import AwareDatetime, Field, StringConstraints, model_validator

from phlo_api.errors import UnprocessableInputError
from phlo_api.observatory_api.observatory_durable_state import load_collection, mutate_collection
from phlo_api.v1_contract import Environment, WireModel

ColumnName = Annotated[
    str,
    StringConstraints(min_length=1, max_length=128, pattern=r"^[A-Za-z_][A-Za-z0-9_]*$"),
]


class NotNullRule(WireModel):
    kind: Literal["not_null"]
    column: ColumnName


class UniqueRule(WireModel):
    kind: Literal["unique"]
    column: ColumnName


class RangeRule(WireModel):
    kind: Literal["range"]
    column: ColumnName
    minimum: float = Field(allow_inf_nan=False)
    maximum: float = Field(allow_inf_nan=False)

    @model_validator(mode="after")
    def require_ordered_bounds(self) -> RangeRule:
        if self.minimum > self.maximum:
            raise ValueError("minimum must not exceed maximum")
        return self


AuditRule = Annotated[NotNullRule | UniqueRule | RangeRule, Field(discriminator="kind")]


class AssetAuditProposalRequest(WireModel):
    """Request for a review-only code proposal; never executes an audit."""

    check_name: Annotated[
        str,
        StringConstraints(min_length=1, max_length=64, pattern=r"^[A-Za-z][A-Za-z0-9_]*$"),
    ]
    rules: list[AuditRule] = Field(min_length=1, max_length=20)
    failure_policy: Literal["block", "warn"] = "block"
    idempotency_key: Annotated[
        str, StringConstraints(min_length=1, max_length=128, pattern=r"^\S(?:.*\S)?$")
    ]
    previous_source_digest: str | None = Field(default=None, pattern=r"^[a-f0-9]{64}$")


class AssetAuditProposal(WireModel):
    """A source-only quality check proposal awaiting human Git review."""

    proposal_id: str
    env: Environment
    asset_id: str
    nessie_ref: str
    check_name: str
    file_path: str
    source_digest: str
    source: str
    patch: str
    status: Literal["pending_review"]
    created_at: AwareDatetime
    rules: list[AuditRule] = Field(default_factory=list, max_length=20)
    failure_policy: Literal["block", "warn"] = "block"
    schema_digest: str | None = None
    table_relation: str | None = None
    domain: str | None = None
    previous_source: str | None = None
    previous_source_digest: str | None = None

    @model_validator(mode="after")
    def validate_previous_source(self) -> AssetAuditProposal:
        expected = (
            hashlib.sha256(self.previous_source.encode()).hexdigest()
            if self.previous_source is not None
            else None
        )
        if self.previous_source_digest != expected:
            raise ValueError("Previous contract source and digest must match.")
        return self


class AssetAuditProposalView(AssetAuditProposal):
    """A proposal, and the ways there are to get it into this project."""

    can_save: bool
    can_open_pull_request: bool


class AuditRuleResult(WireModel):
    kind: Literal["not_null", "unique", "range"]
    column: str
    passed: bool
    failure_count: int = Field(ge=0)
    failure_message: str | None


class AssetAuditTestResult(WireModel):
    proposal_id: str
    source_digest: str
    env: Environment
    nessie_ref: str
    executed_at: AwareDatetime
    rows_checked: int = Field(ge=0, le=100)
    sampled: bool
    passed: bool
    results: list[AuditRuleResult]


def audit_schema_digest(columns: list[tuple[str, str | None]]) -> str:
    """Bind review and execution to the observed column names and types."""
    return hashlib.sha256(json.dumps(sorted(columns)).encode()).hexdigest()


_NUMBER = re.compile(
    r"^(u?(tiny|small|medium|big|huge)?int(eger)?\d*|long|short|float\d*|double|real|decimal|numeric|number)\b",
    re.IGNORECASE,
)


def require_fitting_rules(rules: list[AuditRule], types: dict[str, str | None]) -> None:
    """Refuse a range for a column that is known to hold something else than numbers."""
    for rule in rules:
        kind = types.get(rule.column)
        if isinstance(rule, RangeRule) and kind and not _NUMBER.match(kind):
            raise UnprocessableInputError(
                f"{rule.column} holds no numbers ({kind}), so it cannot be between two numbers."
            )


def evaluate_audit_rules(
    rules: list[AuditRule], rows: list[dict[str, Any]], columns: dict[str, str | None]
) -> list[AuditRuleResult]:
    """Use the same check implementations as the generated runtime contract."""
    import pandas as pd
    from phlo.application.discovery import require_capability

    backend = require_capability(
        "quality_backend",
        needed_for="Audit rule evaluation",
        install_hint="install a quality provider such as phlo-pandera",
    ).provider

    require_fitting_rules(rules, columns)
    frame = pd.DataFrame(rows, columns=list(columns))
    results = []
    for rule in rules:
        match rule:
            case NotNullRule(column=column):
                check = backend.create_check("not_null", columns=[column])
                metric_key = column
            case UniqueRule(column=column):
                check = backend.create_check("unique", columns=[column])
                metric_key = "duplicate_count"
            case RangeRule(column=column, minimum=minimum, maximum=maximum):
                # An answer has decimals and very large numbers as text.
                frame[column] = pd.to_numeric(frame[column])
                check = backend.create_check(
                    "range", column=column, min_value=minimum, max_value=maximum
                )
                metric_key = "out_of_range"
        # phlo_pandera skips an empty table before calling individual rules.
        result = check.execute(frame, None) if rows else None
        results.append(
            AuditRuleResult(
                kind=rule.kind,
                column=rule.column,
                passed=bool(result.passed) if result is not None else True,
                failure_count=int(result.metric_value.get(metric_key, 0))
                if result is not None and isinstance(result.metric_value, dict)
                else 0,
                failure_message=result.failure_message if result is not None else None,
            )
        )
    return results


_MAX_STORED_PROPOSALS = 200


def create_audit_proposal(
    *,
    project_root: Path,
    env: Environment,
    asset_id: str,
    nessie_ref: str,
    check_name: str,
    file_path: str,
    source: str,
    rules: list[AuditRule] | None = None,
    failure_policy: Literal["block", "warn"] = "block",
    schema_digest: str | None = None,
    table_relation: str | None = None,
    domain: str | None = None,
    previous_source: str | None = None,
) -> AssetAuditProposal:
    """Persist a deterministic, reviewable Git patch without writing project code."""
    source_digest = hashlib.sha256(source.encode("utf-8")).hexdigest()
    previous_source_digest = (
        hashlib.sha256(previous_source.encode("utf-8")).hexdigest()
        if previous_source is not None
        else None
    )
    identity_parts = [env, asset_id, nessie_ref, file_path, source_digest, schema_digest]
    if previous_source_digest is not None:
        identity_parts.append(previous_source_digest)
    identity = json.dumps(identity_parts, separators=(",", ":"))
    proposal_id = hashlib.sha256(identity.encode("utf-8")).hexdigest()[:32]
    patch = "".join(
        unified_diff(
            previous_source.splitlines(keepends=True) if previous_source is not None else [],
            source.splitlines(keepends=True),
            fromfile=f"a/{file_path}" if previous_source is not None else "/dev/null",
            tofile=f"b/{file_path}",
        )
    )
    record = AssetAuditProposal(
        proposal_id=proposal_id,
        env=env,
        asset_id=asset_id,
        nessie_ref=nessie_ref,
        check_name=check_name,
        file_path=file_path,
        source_digest=source_digest,
        source=source,
        patch=patch,
        status="pending_review",
        created_at=datetime.now(UTC),
        rules=rules or [],
        failure_policy=failure_policy,
        schema_digest=schema_digest,
        table_relation=table_relation,
        domain=domain,
        previous_source=previous_source,
        previous_source_digest=previous_source_digest,
    )
    payload = record.model_dump(mode="json")

    def upsert(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
        existing = next((item for item in items if item.get("proposal_id") == proposal_id), None)
        if existing is not None:
            if (
                existing.get("source_digest") != source_digest
                or existing.get("file_path") != file_path
                or existing.get("nessie_ref") != nessie_ref
            ):
                raise ValueError("Audit proposal identity conflicts with stored content.")
            return items
        if len(items) >= _MAX_STORED_PROPOSALS:
            raise RuntimeError("Audit proposal storage limit reached.")
        return [*items, payload]

    stored = mutate_collection(project_root, "v1_audit_proposals", upsert)
    stored_record = next(item for item in stored if item.get("proposal_id") == proposal_id)
    return AssetAuditProposal.model_validate_json(json.dumps(stored_record))


def get_audit_proposal(project_root: Path, proposal_id: str) -> AssetAuditProposal | None:
    """Load a persisted proposal by its opaque stable identifier."""
    records = load_collection(project_root, "v1_audit_proposals")
    stored = next((item for item in records if item.get("proposal_id") == proposal_id), None)
    if stored is None:
        return None
    proposal = AssetAuditProposal.model_validate_json(json.dumps(stored))
    if hashlib.sha256(proposal.source.encode("utf-8")).hexdigest() != proposal.source_digest:
        raise ValueError("Stored audit proposal integrity check failed.")
    if proposal.rules:
        path, source = generate_check_file(
            proposal.asset_id.split("/"),
            proposal.check_name,
            proposal.rules,
            failure_policy=proposal.failure_policy,
            table_relation=proposal.table_relation,
            domain=proposal.domain,
        )
        if source != proposal.source or path != proposal.file_path:
            raise ValueError("Stored audit rule contract conflicts with source.")
    return proposal


def generate_check_file(
    asset_key: list[str],
    check_name: str,
    rules: list[AuditRule],
    *,
    failure_policy: Literal["block", "warn"] = "block",
    table_relation: str | None = None,
    domain: str | None = None,
) -> tuple[str, str]:
    """Return a safe pipeline path and syntactically validated Pandera source."""
    if not asset_key or any(
        not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", part) for part in asset_key
    ):
        raise ValueError("Asset key cannot be represented as a project table identifier.")
    if not re.fullmatch(r"[A-Za-z][A-Za-z0-9_]{0,63}", check_name) or keyword.iskeyword(check_name):
        raise ValueError("Check name is not a valid Python identifier.")
    if not 1 <= len(rules) <= 20:
        raise ValueError("A check proposal must contain 1 to 20 rules.")

    lines = ["        " + _render_rule(rule) + "," for rule in rules]
    table = table_relation or ".".join(asset_key)
    if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*\.[A-Za-z_][A-Za-z0-9_]*", table):
        raise ValueError("Audit table must be a validated schema and table identifier.")
    source = (
        '"""A check that was made in Observatory."""\n\n'
        "from phlo_pandera import NullCheck, RangeCheck, UniqueCheck, phlo_pandera\n\n\n"
        "@phlo_pandera(\n"
        f"    table={json.dumps(table)},\n"
        f"    asset_key={json.dumps('.'.join(asset_key))},\n"
        f"    blocking={failure_policy == 'block'!r},\n"
        f"    warn_threshold={0.0 if failure_policy == 'block' else 1.0},\n"
        f"    description={json.dumps('; '.join(map(_rule_words, rules)), ensure_ascii=False)},\n"
        "    full_table=True,\n"
        "    partition_aware=False,\n"
        "    checks=[\n" + "\n".join(lines) + "\n    ],\n)\n"
        f"def {check_name}():\n"
        "    pass\n"
    )
    ast.parse(source, mode="exec")
    path = (part_of(domain, CHECKS) / f"{'_'.join(asset_key)}_{check_name}.py").as_posix()
    return path, source


def _rule_words(rule: AuditRule) -> str:
    match rule:
        case NotNullRule(column=column):
            return f"{column} is never empty"
        case UniqueRule(column=column):
            return f"No two rows have the same {column}"
        case RangeRule(column=column, minimum=minimum, maximum=maximum):
            return f"{column} is between {_plain(minimum)} and {_plain(maximum)}"


def _plain(value: float) -> str:
    """100.0 as 100, and never 1e+16 for a number a person typed out."""
    return str(int(value)) if value.is_integer() else repr(value)


def _render_rule(rule: AuditRule) -> str:
    match rule:
        case NotNullRule(column=column):
            return f"NullCheck(columns=[{json.dumps(column)}])"
        case UniqueRule(column=column):
            return f"UniqueCheck(columns=[{json.dumps(column)}])"
        case RangeRule(column=column, minimum=minimum, maximum=maximum):
            return (
                f"RangeCheck(column={json.dumps(column)}, min_value={minimum!r}, "
                f"max_value={maximum!r})"
            )
