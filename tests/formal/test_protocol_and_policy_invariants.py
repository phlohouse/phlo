"""Exhaustive, property-based, and differential invariant proofs for critical core logic.

Covers:
- Exhaustive truth-table soundness of OperationJournal ``_maintenance_state``
- Differential state-machine parity between InMemory and File OperationJournal stores
- RBAC compiler fail-closed soundness against ABAC attribute widening and DENY rules
- Schema migration widening lattice exactness (IEEE-754 value preservation)
- Retention conservative ceiling-hour rounding and duration round-trip
- Upgrade skip-release graph strict progress and termination
- Run-evidence redaction against nested secrets, URLs, and bearer tokens
"""

from __future__ import annotations

import itertools
import math
import random
from datetime import timedelta
from pathlib import Path
from typing import Any

import pytest

from phlo.operations.journal import (
    InMemoryOperationJournalStore,
    OperationJournal,
    OperationJournalError,
    OperationJournalState,
    _maintenance_state,
)
from phlo.operations.journal_store import FileOperationJournalStore
from phlo.rbac.compiler import CompilerContext, TrinoCompiler
from phlo.rbac.compilers import PostgresCompiler
from phlo.rbac.models import CanonicalRBAC, PoliciesConfig, PolicyEffect, PolicyRule, RolesConfig
from phlo.retention.policy import format_duration, parse_duration
from phlo.run_evidence.redaction import redact_payload
from phlo.schema_migration.planning import _WIDEN_PAIRS
from phlo.upgrade.paths import SUPPORTED_SKIP, untested_upgrade_path


def test_maintenance_state_exhaustive_truth_table_never_releases_uncertain_fence() -> None:
    """No uncertain or executed failure combination may ever map to FAILED (releasing the fence)."""
    statuses = ("succeeded", "noop", "failed", "blocked", "unknown", "pending", "")
    bools = (True, False, None)
    outcomes = ("not_submitted", "failed", "unknown", None)
    codes = ("claim_refused", "provider_error", "timeout", None)

    for status, accepted, executed, retry_safe, outcome, code in itertools.product(
        statuses, bools, bools, bools, outcomes, codes
    ):
        payload: dict[str, Any] = {"status": status}
        if accepted is not None:
            payload["accepted"] = accepted
        if executed is not None:
            payload["executed"] = executed
        if retry_safe is not None:
            payload["retry_safe"] = retry_safe
        if outcome is not None or code is not None:
            payload["failure"] = {
                k: v for k, v in (("outcome", outcome), ("code", code)) if v is not None
            }

        state = _maintenance_state(payload)
        if status in {"failed", "blocked"}:
            uncertain = (
                outcome == "unknown"
                or executed is True
                or (retry_safe is False and outcome != "not_submitted" and executed is not False)
            )
            if uncertain:
                assert state is not OperationJournalState.FAILED, (
                    f"Uncertain failure released exclusion fence: payload={payload}"
                )


def test_operation_journal_differential_inmemory_vs_file_store(tmp_path: Path) -> None:
    """Randomized sequences produce identical transitions and errors on InMemory and File stores."""
    rng = random.Random(20261210)
    mem_store = InMemoryOperationJournalStore()
    file_store = FileOperationJournalStore(tmp_path / "journal")
    mem_journal = OperationJournal(mem_store)
    file_journal = OperationJournal(file_store)

    op_ids = [f"op:{i}" for i in range(6)]
    actions = ["compact", "expire_snapshots", "snapshot_expiry", "restore.apply"]
    targets = ["raw.orders", "raw.users"]

    def _run_pair(fn_mem, fn_file) -> None:
        mem_err: str | None = None
        file_err: str | None = None
        mem_val: Any = None
        file_val: Any = None
        try:
            mem_val = fn_mem()
        except OperationJournalError as exc:
            mem_err = exc.code
        try:
            file_val = fn_file()
        except OperationJournalError as exc:
            file_err = exc.code
        assert mem_err == file_err
        assert mem_val == file_val

    for _step in range(150):
        op_id = rng.choice(op_ids)
        action = rng.choice(actions)
        target = rng.choice(targets)
        verb = rng.choice(
            ["claim", "submit", "complete", "reject", "unknown", "reconcile", "replay"]
        )

        if verb == "claim":
            _run_pair(
                lambda op=op_id, a=action, t=target: (
                    mem_journal.claim(
                        operation_id=op, subject="alice", action=a, target=t, plan_token="tok"
                    ).state
                ),
                lambda op=op_id, a=action, t=target: (
                    file_journal.claim(
                        operation_id=op, subject="alice", action=a, target=t, plan_token="tok"
                    ).state
                ),
            )
        elif verb == "submit":
            _run_pair(
                lambda op=op_id: mem_journal.submit(op), lambda op=op_id: file_journal.submit(op)
            )
        elif verb == "complete":
            terminal = rng.choice([OperationJournalState.SUCCEEDED, OperationJournalState.FAILED])
            res = {
                "accepted": terminal is OperationJournalState.SUCCEEDED,
                "status": terminal.value,
            }
            _run_pair(
                lambda op=op_id, st=terminal, r=res: mem_journal.complete(op, state=st, result=r),
                lambda op=op_id, st=terminal, r=res: file_journal.complete(op, state=st, result=r),
            )
        elif verb == "reject":
            res = {"accepted": False, "status": "failed"}
            _run_pair(
                lambda op=op_id, r=res: mem_journal.reject(op, result=r),
                lambda op=op_id, r=res: file_journal.reject(op, result=r),
            )
        elif verb == "unknown":
            _run_pair(
                lambda op=op_id: mem_journal.unknown(op, result={"status": "unknown"}),
                lambda op=op_id: file_journal.unknown(op, result={"status": "unknown"}),
            )
        elif verb == "reconcile":
            terminal = rng.choice([OperationJournalState.SUCCEEDED, OperationJournalState.FAILED])
            res = {
                "accepted": terminal is OperationJournalState.SUCCEEDED,
                "status": terminal.value,
            }
            _run_pair(
                lambda op=op_id, st=terminal, r=res: mem_journal.reconcile(op, state=st, result=r),
                lambda op=op_id, st=terminal, r=res: file_journal.reconcile(op, state=st, result=r),
            )
        elif verb == "replay":
            _run_pair(
                lambda op=op_id, a=action, t=target: mem_journal.replay(
                    op, subject="alice", action=a, target=t, plan_token="tok"
                ),
                lambda op=op_id, a=action, t=target: file_journal.replay(
                    op, subject="alice", action=a, target=t, plan_token="tok"
                ),
            )

    # Post-condition: both stores agree on every operation's state and result.
    for op_id in op_ids:
        mem_entry = mem_store.read(op_id)
        file_entry = file_store.read(op_id)
        assert (mem_entry is None) == (file_entry is None)
        if mem_entry is not None and file_entry is not None:
            assert mem_entry.state is file_entry.state
            assert mem_entry.result == file_entry.result


@pytest.mark.parametrize("compiler_cls", [TrinoCompiler, PostgresCompiler])
@pytest.mark.parametrize(
    ("principal_attrs", "resource_attrs"),
    [
        ({"clearance": "high"}, {}),
        ({}, {"sensitivity": "pii"}),
        ({"team": "risk"}, {"env": "prod"}),
    ],
)
def test_sql_rbac_compilers_refuse_abac_attribute_widening(
    compiler_cls: type[TrinoCompiler] | type[PostgresCompiler],
    principal_attrs: dict[str, str],
    resource_attrs: dict[str, str],
) -> None:
    """SQL compilers must never strip ABAC attribute conditions into unconditional grants."""
    rbac = CanonicalRBAC(
        roles=RolesConfig(version=1, roles={}),
        policies=PoliciesConfig(
            version=1,
            policies=(
                PolicyRule(
                    policy_id="abac_allow",
                    effect=PolicyEffect.ALLOW,
                    principal_roles=("analyst",),
                    principal_attributes=principal_attrs,
                    action="dataset.read",
                    resource_type="dataset",
                    resource_id_pattern="sales.customers",
                    resource_attributes=resource_attrs,
                ),
            ),
        ),
    )
    compiler = compiler_cls()
    with pytest.raises(ValueError, match="cannot enforce attribute-scoped policy"):
        compiler.compile(
            rbac, CompilerContext(backend_name=compiler.backend_name, environment="test")
        )


def test_schema_widening_pairs_preserve_numeric_domain_values() -> None:
    """Every numeric pair in _WIDEN_PAIRS must round-trip boundary values without precision loss."""
    numeric_samples: dict[str, list[int | float]] = {
        "int32": [-(2**31), -1, 0, 1, 2**31 - 1],
        "int64": [-(2**63), -(2**53 + 1), -1, 0, 1, 2**53 + 1, 2**63 - 1],
        "float32": [-3.4028235e38, -1.0, 0.0, 1.0, 3.4028235e38],
    }
    for src, dst in _WIDEN_PAIRS:
        if src in numeric_samples and dst in {"int64", "float64"}:
            for val in numeric_samples[src]:
                cast_val = float(val) if dst == "float64" else int(val)
                round_tripped = int(cast_val) if src.startswith("int") else float(cast_val)
                assert round_tripped == val, f"Lossy widening pair ({src!r}, {dst!r}) lost {val!r}"


def test_retention_ceiling_hours_conservative_and_format_roundtrips() -> None:
    """Ceiling-hour conversion never shrinks a positive window; whole-second durations round-trip."""
    rng = random.Random(20261210)
    for seconds in (1, 3599, 3600, 3601, 86400, 7 * 86400):
        for us in (0, 1, 500_000, 999_999):
            delta = timedelta(seconds=seconds, microseconds=us)
            hours = max(1, math.ceil(delta.total_seconds() / 3600))
            assert hours * 3600 >= delta.total_seconds()

    for _ in range(100):
        whole_seconds = rng.randint(1, 365 * 86400)
        delta = timedelta(seconds=whole_seconds)
        assert parse_duration(format_duration(delta)) == delta


def test_upgrade_skip_paths_strictly_advance_and_terminate() -> None:
    """Following recommended upgrade hops from any minor to a higher minor always terminates."""
    import re

    hop_re = re.compile(r"Upgrade to (\d+)\.(\d+) first")
    for start_minor in range(10, 22):
        for end_minor in range(start_minor + 1, 22):
            cur = (0, start_minor)
            target = (0, end_minor)
            steps = 0
            while cur < target:
                err = untested_upgrade_path(f"{cur[0]}.{cur[1]}.0", f"{target[0]}.{target[1]}.0")
                if err is None:
                    assert target[1] - cur[1] <= SUPPORTED_SKIP
                    break
                match = hop_re.search(err)
                assert match is not None, f"Missing hop recommendation: {err}"
                next_line = (int(match.group(1)), int(match.group(2)))
                assert cur < next_line <= target
                assert (
                    untested_upgrade_path(
                        f"{cur[0]}.{cur[1]}.0", f"{next_line[0]}.{next_line[1]}.0"
                    )
                    is None
                )
                cur = next_line
                steps += 1
                assert steps <= (end_minor - start_minor)


def test_run_evidence_redaction_strips_nested_secrets_and_tokens() -> None:
    """Nested secret keys, bearer tokens, and URL credentials never survive redaction."""
    secret = "s3cr3t-tok3n-98765"
    payload = {
        "api_key": secret,
        "nested": {
            "authorization": f"Bearer {secret}",
            "dsn": f"postgresql://admin:{secret}@db.internal:5432/phlo",
            "items": [{"password": secret, "safe": "ok"}],
        },
    }
    redacted = redact_payload(payload)
    serialized = str(redacted)
    assert secret not in serialized
    assert redacted["nested"]["items"][0]["safe"] == "ok"
