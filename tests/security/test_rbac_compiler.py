"""Tests for RBAC compiler behavior.

Covers the Trino policy compiler: privilege-to-action mapping, control-plane
and deny-rule exclusion, and rejection of unsafe role names or wildcard
patterns outside the final resource segment.
"""

from __future__ import annotations

from typing import cast

import pytest

from phlo.capabilities.interfaces import GovernanceBackend
from phlo.rbac.compiler import CompilerContext, TrinoCompiler
from phlo.rbac.models import (
    BackendArtifact,
    CanonicalRBAC,
    PoliciesConfig,
    RolesConfig,
)


class _FakeTrinoBackend:
    def __init__(self) -> None:
        self.applied_policies = []
        self.revoked_policy_ids = []
        self._policies = []

    def list_policies(self, *, table_name: str | None = None) -> list[dict[str, str]]:
        return list(self._policies)

    def apply_policy(self, *, policy) -> None:
        self.applied_policies.append(policy)

    def revoke_policy(self, *, policy_id: str) -> None:
        self.revoked_policy_ids.append(policy_id)


def test_trino_apply_uses_privilege_as_action() -> None:
    backend = _FakeTrinoBackend()
    compiler = TrinoCompiler(backend=cast(GovernanceBackend, backend))
    artifact = BackendArtifact(
        backend="trino",
        artifact_type="grant",
        name="phlo_admin_dataset_analytics.table",
        statement="GRANT SELECT ON TABLE analytics.table TO ROLE phlo_admin",
        metadata={
            "role": "phlo_admin",
            "privilege": "SELECT",
            "resource": "analytics.table",
        },
    )

    compiler._apply_artifact(artifact)

    assert len(backend.applied_policies) == 1
    assert backend.applied_policies[0].action == "SELECT"
    assert backend.applied_policies[0].effect == "ALLOW"
    assert backend.applied_policies[0].table_pattern == "analytics.table"


def test_trino_read_current_state_uses_compile_compatible_names() -> None:
    backend = _FakeTrinoBackend()
    backend._policies = [
        {
            "grantee": "phlo_admin",
            "schema": "analytics",
            "table": "table",
            "privilege": "SELECT",
        }
    ]
    compiler = TrinoCompiler(backend=cast(GovernanceBackend, backend))
    context = CompilerContext(backend_name="trino")

    artifacts = compiler.read_current_state(context)

    assert len(artifacts) == 1
    assert artifacts[0].name == "phlo_admin_dataset_analytics.table"
    assert artifacts[0].metadata["resource_type"] == "dataset"


@pytest.mark.parametrize(
    ("role", "action", "resource_type"),
    [
        ("admin", "admin.manage", "admin"),
        ("operator", "service.manage", "service"),
    ],
    ids=["admin-manage", "service-manage"],
)
def test_trino_does_not_compile_control_plane_policies(
    role: str, action: str, resource_type: str
) -> None:
    compiler = TrinoCompiler()
    roles = RolesConfig.from_dict({"version": 1, "roles": {role: {"inherits": []}}})
    policies = PoliciesConfig.from_dict(
        {
            "version": 1,
            "policies": [
                {
                    "policy_id": f"allow_{resource_type}_manage",
                    "effect": "allow",
                    "principal": {"roles": [role]},
                    "action": action,
                    "resource": {"type": resource_type, "id_pattern": "dagster"},
                }
            ],
        }
    )
    rbac = CanonicalRBAC.from_configs(roles, policies)
    context = CompilerContext(backend_name="trino")

    artifacts = compiler.compile(rbac, context)

    assert artifacts == []


def test_trino_compile_allows_catch_all_resource_pattern() -> None:
    compiler = TrinoCompiler()
    roles = RolesConfig.from_dict({"version": 1, "roles": {"admin": {"inherits": []}}})
    policies = PoliciesConfig.from_dict(
        {
            "version": 1,
            "policies": [
                {
                    "policy_id": "allow_all",
                    "effect": "allow",
                    "principal": {"roles": ["admin"]},
                    "action": "dataset.read",
                    "resource": {"type": "dataset", "id_pattern": "*"},
                }
            ],
        }
    )
    rbac = CanonicalRBAC.from_configs(roles, policies)
    context = CompilerContext(backend_name="trino")

    artifacts = compiler.compile(rbac, context)

    assert len(artifacts) == 1
    assert artifacts[0].statement == "GRANT SELECT ON TABLE % TO ROLE admin"
    assert artifacts[0].metadata["resource"] == "%"


def test_trino_compile_rejects_deny_rules() -> None:
    compiler = TrinoCompiler()
    roles = RolesConfig.from_dict({"version": 1, "roles": {"admin": {"inherits": []}}})
    policies = PoliciesConfig.from_dict(
        {
            "version": 1,
            "policies": [
                {
                    "policy_id": "deny_read",
                    "effect": "deny",
                    "principal": {"roles": ["admin"]},
                    "action": "dataset.read",
                    "resource": {"type": "dataset", "id_pattern": "analytics.table"},
                },
                {
                    "policy_id": "allow_object",
                    "effect": "allow",
                    "principal": {"roles": ["admin"]},
                    "action": "object.read",
                    "resource": {"type": "object", "id_pattern": "bucket/*"},
                },
            ],
        }
    )
    rbac = CanonicalRBAC.from_configs(roles, policies)
    context = CompilerContext(backend_name="trino")

    with pytest.raises(ValueError, match="does not support canonical 'deny' policies"):
        compiler.compile(rbac, context)


def test_trino_compile_rejects_unsafe_role_names() -> None:
    compiler = TrinoCompiler()
    roles = RolesConfig.from_dict({"version": 1, "roles": {"bad-role": {"inherits": []}}})
    policies = PoliciesConfig.from_dict(
        {
            "version": 1,
            "policies": [
                {
                    "policy_id": "allow_read",
                    "effect": "allow",
                    "principal": {"roles": ["bad-role"]},
                    "action": "dataset.read",
                    "resource": {"type": "dataset", "id_pattern": "analytics.table"},
                }
            ],
        }
    )
    rbac = CanonicalRBAC.from_configs(roles, policies)
    context = CompilerContext(backend_name="trino")

    with pytest.raises(ValueError, match="Unsafe role_name"):
        compiler.compile(rbac, context)


def test_trino_compile_rejects_wildcards_before_final_resource_segment() -> None:
    compiler = TrinoCompiler()
    roles = RolesConfig.from_dict({"version": 1, "roles": {"admin": {"inherits": []}}})
    policies = PoliciesConfig.from_dict(
        {
            "version": 1,
            "policies": [
                {
                    "policy_id": "allow_read",
                    "effect": "allow",
                    "principal": {"roles": ["admin"]},
                    "action": "dataset.read",
                    "resource": {"type": "dataset", "id_pattern": "analytics.*.events"},
                }
            ],
        }
    )
    rbac = CanonicalRBAC.from_configs(roles, policies)
    context = CompilerContext(backend_name="trino")

    with pytest.raises(ValueError, match="Wildcards only allowed in final segment"):
        compiler.compile(rbac, context)


def test_trino_skips_control_plane_deny_for_surface_pdp() -> None:
    compiler = TrinoCompiler()
    roles = RolesConfig.from_dict({"version": 1, "roles": {"operator": {"inherits": []}}})
    policies = PoliciesConfig.from_dict(
        {
            "version": 1,
            "policies": [
                {
                    "policy_id": "deny_service_manage",
                    "effect": "deny",
                    "principal": {"roles": ["operator"]},
                    "action": "service.manage",
                    "resource": {"type": "service", "id_pattern": "dagster"},
                }
            ],
        }
    )

    assert (
        compiler.compile(
            CanonicalRBAC.from_configs(roles, policies),
            CompilerContext(backend_name="trino"),
        )
        == []
    )


def test_trino_rejects_invalid_action_resource_pair() -> None:
    compiler = TrinoCompiler()
    roles = RolesConfig.from_dict({"version": 1, "roles": {"operator": {"inherits": []}}})
    policies = PoliciesConfig.from_dict(
        {
            "version": 1,
            "policies": [
                {
                    "policy_id": "invalid_asset_read",
                    "effect": "allow",
                    "principal": {"roles": ["operator"]},
                    "action": "dataset.read",
                    "resource": {"type": "asset", "id_pattern": "orders"},
                }
            ],
        }
    )
    rbac = CanonicalRBAC.from_configs(roles, policies)

    with pytest.raises(ValueError, match="cannot compile policy"):
        compiler.compile(rbac, CompilerContext(backend_name="trino"))
