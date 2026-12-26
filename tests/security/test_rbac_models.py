"""Tests for RBAC models and configuration.

Validates role and policy config parsing, canonicalization into CanonicalRBAC,
and policy-rule semantics.
"""

from __future__ import annotations

from typing import Any

import pytest

from phlo.rbac.models import (
    CanonicalRBAC,
    PoliciesConfig,
    PolicyEffect,
    PolicyRule,
    RolesConfig,
)


class TestRolesConfig:
    """Tests for RolesConfig."""

    def test_parse_roles(self):
        """Test parsing roles from dict."""
        data = {
            "version": 1,
            "roles": {
                "viewer": {"inherits": []},
                "analyst": {"inherits": ["viewer"]},
                "admin": {"inherits": ["analyst"]},
            },
        }
        config = RolesConfig.from_dict(data)

        assert config.version == 1
        assert "viewer" in config.roles
        assert "analyst" in config.roles
        assert "admin" in config.roles

    def test_expand_role_hierarchy(self):
        """Test expanding role hierarchy."""
        data = {
            "version": 1,
            "roles": {
                "viewer": {"inherits": []},
                "analyst": {"inherits": ["viewer"]},
                "admin": {"inherits": ["analyst"]},
            },
        }
        config = RolesConfig.from_dict(data)

        expanded = config.expand_role_hierarchy("admin")
        assert "admin" in expanded
        assert "analyst" in expanded
        assert "viewer" in expanded

    def test_expand_unknown_role_raises(self):
        """Test that expanding unknown role raises."""
        data = {
            "version": 1,
            "roles": {
                "viewer": {"inherits": []},
            },
        }
        config = RolesConfig.from_dict(data)

        with pytest.raises(ValueError, match="Unknown role"):
            config.expand_role_hierarchy("unknown_role")

    def test_detect_cycle(self):
        """Test that cycles are detected."""
        data = {
            "version": 1,
            "roles": {
                "role_a": {"inherits": ["role_b"]},
                "role_b": {"inherits": ["role_a"]},
            },
        }
        config = RolesConfig.from_dict(data)

        with pytest.raises(ValueError, match="Cycle"):
            config.expand_role_hierarchy("role_a")

    def test_diamond_hierarchy(self):
        """Test that diamond hierarchies are handled correctly."""
        data = {
            "version": 1,
            "roles": {
                "viewer": {"inherits": []},
                "left": {"inherits": ["viewer"]},
                "right": {"inherits": ["viewer"]},
                "admin": {"inherits": ["left", "right"]},
            },
        }
        config = RolesConfig.from_dict(data)

        expanded = config.expand_role_hierarchy("admin")
        assert "admin" in expanded
        assert "left" in expanded
        assert "right" in expanded
        assert "viewer" in expanded
        assert len(expanded) == 4

    def test_expand_missing_inherited_role_raises_value_error(self):
        """Test missing inherited roles fail with a validation-friendly error."""
        data = {
            "version": 1,
            "roles": {
                "admin": {"inherits": ["nonexistent_role"]},
            },
        }
        config = RolesConfig.from_dict(data)

        with pytest.raises(ValueError, match="referenced in hierarchy does not exist"):
            config.expand_role_hierarchy("admin")


class TestPoliciesConfig:
    """Tests for PoliciesConfig."""

    def test_parse_policies(self):
        """Test parsing policies from dict."""
        data = {
            "version": 1,
            "policies": [
                {
                    "policy_id": "allow_analyst_read",
                    "effect": "allow",
                    "principal": {"roles": ["analyst"]},
                    "action": "dataset.read",
                    "resource": {
                        "type": "dataset",
                        "id_pattern": "analytics.*",
                    },
                }
            ],
        }
        config = PoliciesConfig.from_dict(data)

        assert config.version == 1
        assert len(config.policies) == 1
        policy = config.policies[0]
        assert policy.policy_id == "allow_analyst_read"
        assert policy.effect == PolicyEffect.ALLOW
        assert "analyst" in policy.principal_roles

    def test_action_matching(self):
        """Test action matching with wildcards."""
        data = {
            "version": 1,
            "policies": [
                {
                    "policy_id": "allow_all_read",
                    "effect": "allow",
                    "principal": {"roles": ["viewer"]},
                    "action": "*",
                    "resource": {"type": "*", "id_pattern": "*"},
                }
            ],
        }
        config = PoliciesConfig.from_dict(data)

        assert config._action_matches("*", "dataset.read")
        assert config._action_matches("dataset.*", "dataset.read")
        assert not config._action_matches("asset.*", "dataset.read")


class TestCanonicalRBAC:
    """Tests for CanonicalRBAC."""

    def test_from_configs(self):
        """Test creating CanonicalRBAC from configs."""
        roles_data = {
            "version": 1,
            "roles": {
                "viewer": {"inherits": []},
                "analyst": {"inherits": ["viewer"]},
            },
        }
        policies_data = {
            "version": 1,
            "policies": [
                {
                    "policy_id": "allow_analyst_read",
                    "effect": "allow",
                    "principal": {"roles": ["analyst"]},
                    "action": "dataset.read",
                    "resource": {
                        "type": "dataset",
                        "id_pattern": "analytics.*",
                    },
                }
            ],
        }

        roles = RolesConfig.from_dict(roles_data)
        policies = PoliciesConfig.from_dict(policies_data)
        rbac = CanonicalRBAC.from_configs(roles, policies)

        repeat = CanonicalRBAC.from_configs(
            RolesConfig.from_dict(roles_data), PoliciesConfig.from_dict(policies_data)
        )
        assert rbac.version_hash == repeat.version_hash

        policies_data["policies"][0]["action"] = "dataset.write"
        changed = CanonicalRBAC.from_configs(
            RolesConfig.from_dict(roles_data), PoliciesConfig.from_dict(policies_data)
        )
        assert changed.version_hash != rbac.version_hash

    def test_validate(self):
        """Test validation catches errors."""
        roles_data = {
            "version": 1,
            "roles": {
                "viewer": {"inherits": []},
            },
        }
        policies_data = {
            "version": 1,
            "policies": [
                {
                    "policy_id": "allow_unknown_role",
                    "effect": "allow",
                    "principal": {"roles": ["nonexistent_role"]},
                    "action": "dataset.read",
                    "resource": {
                        "type": "dataset",
                        "id_pattern": "*",
                    },
                }
            ],
        }

        roles = RolesConfig.from_dict(roles_data)
        policies = PoliciesConfig.from_dict(policies_data)
        rbac = CanonicalRBAC.from_configs(roles, policies)

        errors = rbac.validate()
        assert len(errors) > 0
        assert "nonexistent_role" in errors[0]

    def test_validate_reports_missing_inherited_role(self):
        """Test validation returns an error string for missing inherited roles."""
        roles_data = {
            "version": 1,
            "roles": {
                "admin": {"inherits": ["nonexistent_role"]},
            },
        }
        policies_data = {
            "version": 1,
            "policies": [],
        }

        roles = RolesConfig.from_dict(roles_data)
        policies = PoliciesConfig.from_dict(policies_data)
        rbac = CanonicalRBAC.from_configs(roles, policies)

        errors = rbac.validate()
        assert errors == ["Role 'nonexistent_role' referenced in hierarchy does not exist"]

    def test_validate_rejects_deny_policies(self):
        """Test validation fails when canonical RBAC includes deny rules."""
        roles_data = {
            "version": 1,
            "roles": {
                "admin": {"inherits": []},
            },
        }
        policies_data = {
            "version": 1,
            "policies": [
                {
                    "policy_id": "deny_admin_read",
                    "effect": "deny",
                    "principal": {"roles": ["admin"]},
                    "action": "dataset.read",
                    "resource": {
                        "type": "dataset",
                        "id_pattern": "analytics.*",
                    },
                }
            ],
        }

        roles = RolesConfig.from_dict(roles_data)
        policies = PoliciesConfig.from_dict(policies_data)
        rbac = CanonicalRBAC.from_configs(roles, policies)

        errors = rbac.validate()

        assert errors == [
            "Canonical RBAC does not support 'deny' policies yet. Remove those rules until "
            "backend compilation semantics are implemented."
        ]


class TestPolicyRule:
    """Tests for PolicyRule."""

    def test_from_dict(self):
        """Test parsing PolicyRule from dict."""
        data = {
            "policy_id": "test_policy",
            "effect": "allow",
            "principal": {"roles": ["viewer"], "attributes": {"team": "data"}},
            "action": "dataset.read",
            "resource": {
                "type": "dataset",
                "id_pattern": "analytics.*",
                "attributes": {"env": "prod"},
            },
        }

        rule = PolicyRule.from_dict(data)

        assert rule.policy_id == "test_policy"
        assert rule.effect == PolicyEffect.ALLOW
        assert rule.principal_roles == ("viewer",)
        assert rule.principal_attributes == {"team": "data"}
        assert rule.action == "dataset.read"
        assert rule.resource_type == "dataset"
        assert rule.resource_id_pattern == "analytics.*"
        assert rule.resource_attributes == {"env": "prod"}

    def test_default_deny_effect(self):
        """Test default effect is deny."""
        data = {
            "policy_id": "test_policy",
            "principal": {"roles": ["viewer"]},
            "action": "dataset.read",
            "resource": {"type": "dataset", "id_pattern": "*"},
        }

        rule = PolicyRule.from_dict(data)

        assert rule.effect == PolicyEffect.DENY


def test_a_rule_may_be_about_a_built_in_role_that_roles_yaml_does_not_name() -> None:
    """Observatory lists these roles, so a rule for one must not spoil both files."""

    def problems(role: str) -> list[str]:
        policy = {"policy_id": "p", "effect": "allow", "principal": {"roles": [role]}}
        return CanonicalRBAC.from_configs(
            RolesConfig.from_dict({"roles": {}, "subjects": {"users": {"ada": ["viewer"]}}}),
            PoliciesConfig.from_dict({"policies": [policy]}),
        ).validate()

    assert problems("viewer") == []
    roles = RolesConfig.from_dict({"roles": {"admin": {"inherits": ["operator"]}}, "subjects": {}})
    assert roles.expand_role_hierarchy("admin") == ("admin", "operator")
    assert problems("steward") == ["Policy p references unknown role: steward"]


@pytest.mark.parametrize(
    ("document", "named"),
    [
        ({"assignments": {"users": {"ann": ["admin"]}}}, "assignments"),
        ({"subjects": {"groups": {"team": ["admin"]}}}, "subjects.groups"),
    ],
)
def test_a_block_that_nothing_reads_is_refused(document: dict[str, Any], named: str) -> None:
    with pytest.raises(ValueError, match=f"^{named} is not a setting"):
        RolesConfig.from_dict(document)
