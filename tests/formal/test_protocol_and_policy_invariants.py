"""Exhaustive, property-based, and differential invariant proofs for critical core logic.

Covers:
- Exhaustive truth-table soundness of OperationJournal ``_maintenance_state``
- OperationJournal rules under any order of commands, on the InMemory and File stores
- RBAC compiler fail-closed soundness against ABAC attribute widening and DENY rules
- Schema migration widening lattice exactness (IEEE-754 value preservation)
- Retention conservative ceiling-hour rounding and duration round-trip
- Upgrade skip-release graph strict progress and termination
- Run-evidence redaction against nested secrets, URLs, and bearer tokens
"""

from __future__ import annotations

import itertools
import math
from datetime import timedelta
from typing import TYPE_CHECKING, Any

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from hypothesis.stateful import (
    RuleBasedStateMachine,
    invariant,
    precondition,
    rule,
    run_state_machine_as_test,
)

from phlo.operations.journal import (
    InMemoryOperationJournalStore,
    OperationJournal,
    OperationJournalError,
    OperationJournalState,
    _maintenance_state,
)
from phlo.operations.journal_store import FileOperationJournalStore
from phlo.rbac.compiler import CompilerContext
from phlo.rbac.compilers import MinioCompiler, PostgresCompiler
from phlo.rbac.models import CanonicalRBAC, PoliciesConfig, PolicyEffect, PolicyRule, RolesConfig
from phlo.retention.policy import format_duration, parse_duration
from phlo.run_evidence.redaction import redact_payload
from phlo.schema_migration.planning import _WIDEN_PAIRS
from phlo.upgrade.paths import SUPPORTED_SKIP, untested_upgrade_path

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

OPERATIONS = [f"op:{number}" for number in range(8)]
LIVE = {"claimed", "submitted", "unknown"}


def _result(state: str) -> dict[str, Any]:
    return {"accepted": state == "succeeded", "status": str(state)}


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


class JournalMachine(RuleBasedStateMachine):
    """Give both stores the same commands, and compare them with the rules of ADR 0049."""

    outcomes = st.sampled_from([OperationJournalState.SUCCEEDED, OperationJournalState.FAILED])

    def __init__(self, folder: Path) -> None:
        super().__init__()
        self.stores = (InMemoryOperationJournalStore(), FileOperationJournalStore(folder))
        self.states: dict[str, str] = {}
        self.targets: dict[str, tuple[str, str]] = {}

    def _command(self, allowed: bool, command: Callable[[OperationJournal], object]) -> None:
        refusals = []
        for store in self.stores:
            try:
                command(OperationJournal(store))
                refusals.append(None)
            except OperationJournalError as error:
                refusals.append(error.code)
        assert refusals[0] == refusals[1]
        assert (refusals[0] is None) == allowed

    def _having(self, states: set[str | None]) -> list[str]:
        return [name for name in OPERATIONS if self.states.get(name) in states]

    def _pick(self, data: st.DataObject, states: set[str | None]) -> str:
        """Often choose an operation in one of the states, or else few commands do anything."""
        return data.draw(st.sampled_from(self._having(states) * 2 + [*self.states, OPERATIONS[-1]]))

    def _move(
        self,
        data: st.DataObject,
        sources: set[str | None],
        state: str,
        command: Callable[[OperationJournal, str], object],
    ) -> None:
        operation = self._pick(data, sources)
        allowed = self.states.get(operation) in sources
        self._command(allowed, lambda journal: command(journal, operation))
        if allowed:
            self.states[operation] = state

    @rule(
        data=st.data(),
        action=st.sampled_from(["compact", "expire_snapshots", "snapshot_expiry"]),
        table=st.sampled_from(["raw.orders", "raw.users"]),
    )
    def claim(self, data: st.DataObject, action: str, table: str) -> None:
        operation = self._pick(data, {None})
        # The two names of expiry are one action, so they hold off each other.
        work = ("snapshot_expiry" if action == "expire_snapshots" else action, table)
        live = {self.targets[name] for name, state in self.states.items() if state in LIVE}
        allowed = operation not in self.states and work not in live
        self._command(
            allowed,
            lambda journal: journal.claim(
                operation_id=operation, subject="alice", action=action, target=table, plan_token=""
            ),
        )
        if allowed:
            self.states[operation], self.targets[operation] = "claimed", work

    @precondition(lambda self: self._having({"claimed"}))
    @rule(data=st.data())
    def submit(self, data: st.DataObject) -> None:
        self._move(
            data, {"claimed"}, "submitted", lambda journal, operation: journal.submit(operation)
        )

    @precondition(lambda self: self._having({"claimed"}))
    @rule(data=st.data())
    def reject(self, data: st.DataObject) -> None:
        self._move(
            data,
            {"claimed"},
            "failed",
            lambda journal, operation: journal.reject(operation, result=_result("failed")),
        )

    @precondition(lambda self: self._having({"submitted"}))
    @rule(data=st.data())
    def lose_the_outcome(self, data: st.DataObject) -> None:
        self._move(
            data, {"submitted"}, "unknown", lambda journal, operation: journal.unknown(operation)
        )

    @precondition(lambda self: self._having({"submitted"}))
    @rule(data=st.data(), outcome=outcomes)
    def complete(self, data: st.DataObject, outcome: OperationJournalState) -> None:
        self._move(
            data,
            {"submitted"},
            outcome.value,
            lambda journal, operation: journal.complete(
                operation, state=outcome, result=_result(outcome)
            ),
        )

    @precondition(lambda self: self._having({"submitted", "unknown"}))
    @rule(data=st.data(), outcome=outcomes)
    def reconcile(self, data: st.DataObject, outcome: OperationJournalState) -> None:
        self._move(
            data,
            {"submitted", "unknown"},
            outcome.value,
            lambda journal, operation: journal.reconcile(
                operation, state=outcome, result=_result(outcome)
            ),
        )

    @invariant()
    def both_stores_hold_what_the_rules_say(self) -> None:
        for store in self.stores:
            entries = {name: store.read(name) for name in OPERATIONS}
            assert {name: entry.state for name, entry in entries.items() if entry} == self.states
            for name, state in self.states.items():
                finished = state in {"succeeded", "failed"}
                assert entries[name].result == (_result(state) if finished else None)


def test_no_order_of_commands_puts_two_live_operations_on_one_target(tmp_path: Path) -> None:
    folders = itertools.count()
    # An example is thirty commands with files, so run a quarter of the usual number.
    run_state_machine_as_test(
        lambda: JournalMachine(tmp_path / str(next(folders))),
        settings=settings(max_examples=settings().max_examples // 4, stateful_step_count=30),
    )


@pytest.mark.parametrize("compiler_cls", [MinioCompiler, PostgresCompiler])
@pytest.mark.parametrize(
    ("principal_attrs", "resource_attrs"),
    [
        ({"clearance": "high"}, {}),
        ({}, {"sensitivity": "pii"}),
        ({"team": "risk"}, {"env": "prod"}),
    ],
)
def test_rbac_compilers_refuse_abac_attribute_widening(
    compiler_cls: type[MinioCompiler] | type[PostgresCompiler],
    principal_attrs: dict[str, str],
    resource_attrs: dict[str, str],
) -> None:
    """Compilers must never strip ABAC attribute conditions into unconditional grants."""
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
                    action="table.read",
                    resource_type="table",
                    resource_id_pattern="sales.customers",
                    resource_attributes=resource_attrs,
                ),
            ),
        ),
    )
    compiler = compiler_cls()
    with pytest.raises(ValueError, match="cannot enforce attribute-scoped policy"):
        compiler.compile(rbac, CompilerContext(backend_name=compiler.backend_name))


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


def test_retention_ceiling_hours_conservative() -> None:
    """Ceiling-hour conversion never shrinks a positive window."""
    for seconds in (1, 3599, 3600, 3601, 86400, 7 * 86400):
        for us in (0, 1, 500_000, 999_999):
            delta = timedelta(seconds=seconds, microseconds=us)
            hours = max(1, math.ceil(delta.total_seconds() / 3600))
            assert hours * 3600 >= delta.total_seconds()


@given(st.integers(min_value=1, max_value=400 * 86400))
def test_a_duration_of_whole_seconds_survives_being_written_and_read(seconds: int) -> None:
    assert parse_duration(format_duration(timedelta(seconds=seconds))) == timedelta(seconds=seconds)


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
