"""Tests for the postgres, minio, and nessie governance compilers.

Covers canonical-pair routing, artifact emission, verify semantics
(coverage, content drift, attachment), and each backend's
apply/revoke/list/check_access behavior through fakes.
"""

from __future__ import annotations

import base64
import json
import shlex
from typing import Any, cast

import pytest

from phlo.capabilities.interfaces import AccessPolicy, GovernanceBackend
from phlo.rbac.compiler import CompilerContext
from phlo.rbac.compilers import MinioCompiler, NessieCompiler, PostgresCompiler
from phlo.rbac.models import CanonicalRBAC, PoliciesConfig, RolesConfig
from phlo.rbac.registry import COMPILER_REGISTRY, get_compiler


def _rbac(policies: list[dict[str, Any]], roles: dict[str, Any] | None = None) -> CanonicalRBAC:
    roles_config = RolesConfig.from_dict(
        {"version": 1, "roles": roles or {"phlo_analyst": {"inherits": []}}}
    )
    policies_config = PoliciesConfig.from_dict({"version": 1, "policies": policies})
    return CanonicalRBAC.from_configs(roles_config, policies_config)


def _policy(
    policy_id: str,
    action: str,
    resource_type: str,
    id_pattern: str,
    effect: str = "allow",
    roles: tuple[str, ...] = ("phlo_analyst",),
) -> dict[str, Any]:
    return {
        "policy_id": policy_id,
        "effect": effect,
        "principal": {"roles": list(roles)},
        "action": action,
        "resource": {"type": resource_type, "id_pattern": id_pattern},
    }


def _ctx(backend: str) -> CompilerContext:
    return CompilerContext(backend_name=backend)


class _FakePostgres:
    """PostgresResource fake capturing executed SQL and serving canned rows."""

    def __init__(self, rows: dict[str, list[tuple]] | None = None) -> None:
        self.executed: list[str] = []
        self._rows = rows or {}
        self._default_rows: list[tuple] = []
        self.rolled_back = 0

    def rollback(self) -> None:
        self.rolled_back += 1

    def execute(self, sql_stmt: str, params: tuple | None = None) -> None:
        self.executed.append(sql_stmt)

    def query(self, sql_stmt: str, params: tuple | None = None) -> list[tuple]:
        for marker, rows in self._rows.items():
            if marker in sql_stmt:
                return list(rows)
        return list(self._default_rows)

    def query_one(self, sql_stmt: str, params: tuple | None = None) -> tuple | None:
        rows = self.query(sql_stmt, params)
        return rows[0] if rows else None


class _FakePostgresGovernanceBackend:
    def __init__(self, rows: list[dict[str, Any]] | None = None) -> None:
        self.applied: list[AccessPolicy] = []
        self.revoked: list[str] = []
        self._rows = rows or []

    def list_policies(self, *, table_name: str | None = None) -> list[dict[str, Any]]:
        return list(self._rows)

    def apply_policy(self, *, policy: AccessPolicy) -> None:
        self.applied.append(policy)

    def revoke_policy(self, *, policy_id: str) -> None:
        self.revoked.append(policy_id)


class TestPostgresCompiler:
    def test_registered(self) -> None:
        assert COMPILER_REGISTRY["postgres"] is PostgresCompiler
        compiler = get_compiler("postgres")
        assert isinstance(compiler, PostgresCompiler)

    def test_table_grant_artifact(self) -> None:
        rbac = _rbac([_policy("p1", "dataset.read", "dataset", "analytics.orders")])
        artifacts = PostgresCompiler().compile(rbac, _ctx("postgres"))

        assert len(artifacts) == 1
        artifact = artifacts[0]
        assert artifact.statement == "GRANT SELECT ON TABLE analytics.orders TO phlo_analyst"
        assert artifact.metadata["scope"] == "table"

    def test_schema_wildcard_emits_usage_all_tables_and_defaults(self) -> None:
        rbac = _rbac([_policy("p1", "dataset.write", "dataset", "analytics.*")])
        artifacts = PostgresCompiler().compile(rbac, _ctx("postgres"))
        scopes = sorted(a.metadata["scope"] for a in artifacts)

        # USAGE + 3 privileges x (all_tables + default_privileges)
        assert scopes == [
            "all_tables",
            "all_tables",
            "all_tables",
            "default_privileges",
            "default_privileges",
            "default_privileges",
            "schema_usage",
        ]
        statements = {a.statement for a in artifacts}
        assert "GRANT USAGE ON SCHEMA analytics TO phlo_analyst" in statements
        assert any("ON ALL TABLES IN SCHEMA analytics" in s for s in statements)
        assert any("ALTER DEFAULT PRIVILEGES IN SCHEMA analytics" in s for s in statements)

    def test_catch_all_uses_predefined_roles(self) -> None:
        rbac = _rbac(
            [
                _policy("p1", "dataset.read", "dataset", "*"),
                _policy("p2", "dataset.write", "dataset", "*"),
            ]
        )
        artifacts = PostgresCompiler().compile(rbac, _ctx("postgres"))
        statements = {a.statement for a in artifacts}

        assert "GRANT pg_read_all_data TO phlo_analyst" in statements
        assert "GRANT pg_write_all_data TO phlo_analyst" in statements

    def test_surface_only_pair_skipped_unknown_raises(self) -> None:
        rbac = _rbac(
            [_policy("p1", "admin.manage", "admin", "dagster")],
        )
        assert PostgresCompiler().compile(rbac, _ctx("postgres")) == []

        rbac_unknown = _rbac(
            [_policy("p2", "nonsense.action", "nonsense", "x")],
        )
        with pytest.raises(ValueError, match="postgres cannot compile policy"):
            PostgresCompiler().compile(rbac_unknown, _ctx("postgres"))

    def test_deny_policy_rejected(self) -> None:
        rbac = _rbac(
            [_policy("p1", "dataset.read", "dataset", "a.b", effect="deny")],
        )
        with pytest.raises(ValueError, match="does not support canonical 'deny'"):
            PostgresCompiler().compile(rbac, _ctx("postgres"))

    def test_verify_in_sync(self) -> None:
        backend = _FakePostgresGovernanceBackend(
            rows=[
                {
                    "kind": "table_grant",
                    "grantee": "phlo_analyst",
                    "schema": "analytics",
                    "table": "orders",
                    "privilege": "SELECT",
                }
            ]
        )
        compiler = PostgresCompiler(backend=cast(GovernanceBackend, backend))
        rbac = _rbac([_policy("p1", "dataset.read", "dataset", "analytics.orders")])

        result = compiler.verify(rbac, _ctx("postgres"))

        assert result.in_sync
        assert not result.missing and not result.extra

    def test_object_policies_are_surface_not_postgres(self) -> None:
        """``object.*`` resources are MinIO territory: postgres must not
        claim them (bucket paths cannot compile to schema.table grants)."""
        compiler = PostgresCompiler()
        assert compiler.policy_applicability("object.read", "object") == "surface"
        rbac = _rbac([_policy("p1", "object.read", "object", "lake/orders")])
        assert compiler.compile(rbac, _ctx("postgres")) == []

    def test_verify_detects_missing_and_extra(self) -> None:
        backend = _FakePostgresGovernanceBackend(
            rows=[
                {
                    "kind": "table_grant",
                    "grantee": "phlo_analyst",
                    "schema": "analytics",
                    "table": "stale_table",
                    "privilege": "DELETE",
                }
            ]
        )
        compiler = PostgresCompiler(backend=cast(GovernanceBackend, backend))
        rbac = _rbac([_policy("p1", "dataset.read", "dataset", "analytics.orders")])

        result = compiler.verify(rbac, _ctx("postgres"))

        assert not result.in_sync
        assert [a.name for a in result.missing] == ["phlo_analyst__analytics.orders__SELECT"]
        assert [a.name for a in result.extra] == ["phlo_analyst__analytics.stale_table__DELETE"]

    def test_verify_all_tables_coverage(self) -> None:
        backend = _FakePostgresGovernanceBackend(
            rows=[
                {
                    "kind": "schema_usage",
                    "grantee": "phlo_analyst",
                    "schema": "analytics",
                    "privilege": "USAGE",
                },
                {
                    "kind": "all_tables",
                    "grantee": "phlo_analyst",
                    "schema": "analytics",
                    "privilege": "SELECT",
                    "complete": True,
                },
                {
                    "kind": "default_privileges",
                    "grantee": "phlo_analyst",
                    "schema": "analytics",
                    "privilege": "SELECT",
                },
            ]
        )
        compiler = PostgresCompiler(backend=cast(GovernanceBackend, backend))
        rbac = _rbac([_policy("p1", "dataset.read", "dataset", "analytics.*")])

        result = compiler.verify(rbac, _ctx("postgres"))

        assert result.in_sync

    def test_verify_incomplete_all_tables_is_missing(self) -> None:
        backend = _FakePostgresGovernanceBackend(
            rows=[
                {
                    "kind": "schema_usage",
                    "grantee": "phlo_analyst",
                    "schema": "analytics",
                    "privilege": "USAGE",
                },
                {
                    "kind": "all_tables",
                    "grantee": "phlo_analyst",
                    "schema": "analytics",
                    "privilege": "SELECT",
                    "complete": False,
                },
                {
                    "kind": "default_privileges",
                    "grantee": "phlo_analyst",
                    "schema": "analytics",
                    "privilege": "SELECT",
                },
            ]
        )
        compiler = PostgresCompiler(backend=cast(GovernanceBackend, backend))
        rbac = _rbac([_policy("p1", "dataset.read", "dataset", "analytics.*")])

        result = compiler.verify(rbac, _ctx("postgres"))

        assert not result.in_sync
        assert any(a.metadata.get("scope") == "all_tables" for a in result.missing)

    def test_verify_suppresses_inferred_coverage_from_extra(self) -> None:
        """``all_tables`` coverage rows are derived from concrete grants —
        they satisfy desired wildcards but must not appear as extras; the
        concrete grants underneath still flag as drift."""
        backend = _FakePostgresGovernanceBackend(
            rows=[
                {
                    "kind": "table_grant",
                    "grantee": "phlo_analyst",
                    "schema": "analytics",
                    "table": "orders",
                    "privilege": "SELECT",
                },
                {
                    "kind": "all_tables",
                    "grantee": "phlo_analyst",
                    "schema": "analytics",
                    "table": "",
                    "privilege": "SELECT",
                    "complete": True,
                },
                {
                    "kind": "table_grant",
                    "grantee": "phlo_analyst",
                    "schema": "analytics",
                    "table": "orders",
                    "privilege": "DELETE",
                },
            ]
        )
        compiler = PostgresCompiler(backend=cast(GovernanceBackend, backend))
        rbac = _rbac([_policy("p1", "dataset.read", "dataset", "analytics.orders")])

        result = compiler.verify(rbac, _ctx("postgres"))

        assert not result.in_sync
        assert not result.missing
        assert [a.name for a in result.extra] == ["phlo_analyst__analytics.orders__DELETE"]

    def test_verify_predefined_role_covers_table_grant(self) -> None:
        """A predefined-role membership satisfies a desired table grant but
        is itself flagged as extra — it grants more than the model declares."""
        backend = _FakePostgresGovernanceBackend(
            rows=[
                {
                    "kind": "role_membership",
                    "grantee": "phlo_analyst",
                    "privilege": "pg_read_all_data",
                }
            ]
        )
        compiler = PostgresCompiler(backend=cast(GovernanceBackend, backend))
        rbac = _rbac([_policy("p1", "dataset.read", "dataset", "analytics.orders")])

        result = compiler.verify(rbac, _ctx("postgres"))

        assert not result.in_sync
        assert not result.missing
        assert [a.name for a in result.extra] == ["phlo_analyst__*__pg_read_all_data"]

    def test_verify_predefined_role_in_sync_when_desired(self) -> None:
        backend = _FakePostgresGovernanceBackend(
            rows=[
                {
                    "kind": "role_membership",
                    "grantee": "phlo_analyst",
                    "privilege": "pg_read_all_data",
                }
            ]
        )
        compiler = PostgresCompiler(backend=cast(GovernanceBackend, backend))
        rbac = _rbac([_policy("p1", "dataset.read", "dataset", "*")])

        result = compiler.verify(rbac, _ctx("postgres"))

        assert result.in_sync

    def test_unmanaged_grantees_ignored(self) -> None:
        backend = _FakePostgresGovernanceBackend(
            rows=[
                {
                    "kind": "table_grant",
                    "grantee": "other_role",
                    "schema": "analytics",
                    "table": "orders",
                    "privilege": "SELECT",
                }
            ]
        )
        compiler = PostgresCompiler(backend=cast(GovernanceBackend, backend))
        rbac = _rbac([_policy("p1", "dataset.read", "dataset", "analytics.orders")])

        result = compiler.verify(rbac, _ctx("postgres"))

        assert not result.in_sync
        assert len(result.missing) == 1
        assert len(result.extra) == 0


class TestPostgresGovernanceBackend:
    def test_a_role_that_is_not_there_is_made_without_a_sign_in(self) -> None:
        from phlo_postgres.governance import PostgresGovernanceBackend

        pg = _FakePostgres()
        PostgresGovernanceBackend(postgres=cast(Any, pg)).apply_policy(
            policy=AccessPolicy(
                policy_id="phlo_analyst__sales.orders__SELECT",
                principal="phlo_analyst",
                table_pattern="sales.orders",
                action="SELECT",
            )
        )
        assert pg.executed[0] == 'CREATE ROLE "phlo_analyst" NOLOGIN'

    def test_a_rule_for_a_schema_that_postgres_lacks_is_not_its_to_keep(self) -> None:
        """The tables of a lake are in its catalogue, and the first refused grant failed the rest."""
        from phlo_postgres.governance import PostgresGovernanceBackend

        rbac = _rbac([_policy("p1", "dataset.read", "dataset", "sales.*")])
        elsewhere = PostgresCompiler(PostgresGovernanceBackend(postgres=cast(Any, _FakePostgres())))
        plan = elsewhere.plan(rbac, _ctx("postgres"))
        assert (plan.changes, len(plan.notes)) == ((), 1)
        assert "no schema sales" in plan.notes[0]
        assert elsewhere.verify(rbac, _ctx("postgres")).in_sync

        here = PostgresGovernanceBackend(
            postgres=cast(Any, _FakePostgres({"nspname = %s": [(1,)]}))
        )
        assert PostgresCompiler(here).plan(rbac, _ctx("postgres")).changes

    def test_a_refused_statement_does_not_stop_the_next(self) -> None:
        from phlo_postgres.governance import PostgresGovernanceBackend

        class Refusing(_FakePostgres):
            def execute(self, sql_stmt: str, params: tuple | None = None) -> None:
                raise RuntimeError("permission denied")

        pg = Refusing()
        with pytest.raises(RuntimeError, match="permission denied"):
            PostgresGovernanceBackend(postgres=cast(Any, pg)).revoke_policy(
                policy_id="table:SELECT:sales.orders:phlo_analyst"
            )
        assert pg.rolled_back == 1

    def test_a_role_of_the_project_is_told_apart_from_other_postgres_roles(self) -> None:
        policy = _policy("p1", "dataset.read", "dataset", "sales.orders", roles=("analyst",))
        artifact = PostgresCompiler().compile(_rbac([policy]), _ctx("postgres"))[0]
        assert artifact.metadata["role"] == "phlo_analyst"

    def test_apply_table_grant(self) -> None:
        from phlo_postgres.governance import PostgresGovernanceBackend

        pg = _FakePostgres({"pg_roles": [(1,)]})
        backend = PostgresGovernanceBackend(postgres=cast(Any, pg))
        backend.apply_policy(
            policy=AccessPolicy(
                policy_id="phlo_analyst__analytics.orders__SELECT",
                principal="phlo_analyst",
                table_pattern="analytics.orders",
                action="SELECT",
                effect="ALLOW",
            )
        )

        assert pg.executed == ['GRANT SELECT ON TABLE "analytics"."orders" TO "phlo_analyst"']

    def test_apply_schema_wildcard_shapes(self) -> None:
        from phlo_postgres.governance import PostgresGovernanceBackend

        pg = _FakePostgres({"pg_roles": [(1,)]})
        backend = PostgresGovernanceBackend(postgres=cast(Any, pg))
        backend.apply_policy(
            policy=AccessPolicy(
                policy_id="phlo_analyst__analytics.*__USAGE",
                principal="phlo_analyst",
                table_pattern="analytics.*",
                action="USAGE",
                effect="ALLOW",
            )
        )
        backend.apply_policy(
            policy=AccessPolicy(
                policy_id="phlo_analyst__analytics.*__SELECT",
                principal="phlo_analyst",
                table_pattern="analytics.*",
                action="SELECT",
                effect="ALLOW",
            )
        )
        backend.apply_policy(
            policy=AccessPolicy(
                policy_id="phlo_analyst__analytics.*__SELECT__DEFAULT",
                principal="phlo_analyst",
                table_pattern="analytics.*",
                action="SELECT",
                effect="ALLOW",
            )
        )

        assert pg.executed == [
            'GRANT USAGE ON SCHEMA "analytics" TO "phlo_analyst"',
            'GRANT SELECT ON ALL TABLES IN SCHEMA "analytics" TO "phlo_analyst"',
            'ALTER DEFAULT PRIVILEGES IN SCHEMA "analytics" '
            'GRANT SELECT ON TABLES TO "phlo_analyst"',
        ]

    def test_apply_predefined_role(self) -> None:
        from phlo_postgres.governance import PostgresGovernanceBackend

        pg = _FakePostgres({"pg_roles": [(1,)]})
        backend = PostgresGovernanceBackend(postgres=cast(Any, pg))
        backend.apply_policy(
            policy=AccessPolicy(
                policy_id="phlo_analyst__*__pg_read_all_data",
                principal="phlo_analyst",
                table_pattern="*",
                action="pg_read_all_data",
                effect="ALLOW",
            )
        )

        assert pg.executed == ['GRANT pg_read_all_data TO "phlo_analyst"']

    def test_revoke_scopes(self) -> None:
        from phlo_postgres.governance import PostgresGovernanceBackend

        pg = _FakePostgres()
        backend = PostgresGovernanceBackend(postgres=cast(Any, pg))
        backend.revoke_policy(policy_id="table_grant:SELECT:analytics.orders:phlo_analyst")
        backend.revoke_policy(policy_id="default_privileges:SELECT:analytics.*:phlo_analyst")
        backend.revoke_policy(policy_id="role_membership:pg_read_all_data:*:phlo_analyst")

        assert pg.executed == [
            'REVOKE SELECT ON TABLE "analytics"."orders" FROM "phlo_analyst"',
            'ALTER DEFAULT PRIVILEGES IN SCHEMA "analytics" '
            'REVOKE SELECT ON TABLES FROM "phlo_analyst"',
            'REVOKE pg_read_all_data FROM "phlo_analyst"',
        ]

    def test_revoke_rejects_malformed_id(self) -> None:
        from phlo_postgres.governance import PostgresGovernanceBackend

        backend = PostgresGovernanceBackend(postgres=cast(Any, _FakePostgres()))
        with pytest.raises(ValueError, match="SCOPE:PRIVILEGE:RESOURCE:ROLE"):
            backend.revoke_policy(policy_id="bogus")

    def test_apply_rejects_injection(self) -> None:
        from phlo_postgres.governance import PostgresGovernanceBackend

        backend = PostgresGovernanceBackend(postgres=cast(Any, _FakePostgres()))
        with pytest.raises(ValueError):
            backend.apply_policy(
                policy=AccessPolicy(
                    policy_id="x",
                    principal='evil"; DROP TABLE t; --',
                    table_pattern="analytics.orders",
                    action="SELECT",
                    effect="ALLOW",
                )
            )

    def test_check_access(self) -> None:
        from phlo_postgres.governance import PostgresGovernanceBackend

        pg = _FakePostgres(rows={"has_table_privilege": [(True,)]})
        backend = PostgresGovernanceBackend(postgres=cast(Any, pg))
        assert backend.check_access(
            principal="phlo_analyst", table_name="analytics.orders", action="SELECT"
        )
        pg_empty = _FakePostgres()
        backend = PostgresGovernanceBackend(postgres=cast(Any, pg_empty))
        assert not backend.check_access(
            principal="phlo_analyst", table_name="analytics.orders", action="SELECT"
        )

    def test_probe(self) -> None:
        from phlo_postgres.governance import PostgresGovernanceBackend

        assert PostgresGovernanceBackend(
            postgres=cast(Any, _FakePostgres(rows={"SELECT 1": [(1,)]}))
        ).probe()
        assert not PostgresGovernanceBackend(postgres=cast(Any, _FakePostgres())).probe()


class _FakeMcRunner:
    """Script runner fake: records scripts, serves canned stdout per marker."""

    def __init__(self, outputs: dict[str, str] | None = None) -> None:
        self.scripts: list[str] = []
        self._outputs = outputs or {}
        self.fail = False

    def __call__(self, script: str) -> str:
        self.scripts.append(script)
        if self.fail:
            raise RuntimeError("mc exploded")
        for marker, output in self._outputs.items():
            if marker in script:
                return output
        return ""


class _PolicyMcRunner:
    """Model remote documents and attachments at the mc subprocess boundary."""

    def __init__(self, documents=None, groups=None) -> None:
        self.documents = (
            documents
            if documents is not None
            else {
                "phlo_orders": {
                    "Version": "2012-10-17",
                    "Statement": [
                        {
                            "Effect": "Allow",
                            "Action": "s3:GetObject",
                            "Resource": "arn:aws:s3:::lake/*",
                        }
                    ],
                }
            }
        )
        self.groups = groups if groups is not None else {"phlo_orders": {"old"}}
        self.fail_create = False
        self.fail_detach = False
        self.unreadable: set[str] = set()

    def __call__(self, script: str) -> str:
        tokens = shlex.split(script.split(" && ")[-1])
        operation = tokens[3]
        if operation == "list":
            return "\n".join(json.dumps({"policy": name}) for name in self.documents)
        if operation == "entities":
            if "--policy" in tokens:
                name = tokens[tokens.index("--policy") + 1]
                mappings = [{"policy": name, "groups": sorted(self.groups.get(name, set()))}]
                key = "policyMappings"
            else:
                key = "groupMappings"
                group = tokens[tokens.index("--group") + 1]
                mappings = [
                    {
                        "group": group,
                        "policies": [
                            name for name, groups in self.groups.items() if group in groups
                        ],
                    }
                ]
            return json.dumps({"result": {key: mappings}})
        name = tokens[5]
        if operation == "info":
            if name in self.unreadable:
                raise RuntimeError("policy unavailable")
            return json.dumps({"policyDocument": self.documents[name]})
        if operation == "create":
            if self.fail_create:
                raise RuntimeError("create refused")
            prefix = shlex.split(script.split(" | ")[0].split(" && ")[-1])
            encoded = prefix[1] if prefix[0] == "echo" else prefix[2]
            self.documents[name] = json.loads(base64.b64decode(encoded))
        elif operation == "remove":
            self.documents.pop(name, None)
            self.groups.pop(name, None)
        elif operation in {"attach", "detach"}:
            if operation == "detach" and self.fail_detach:
                raise RuntimeError("detach refused")
            group = tokens[tokens.index("--group") + 1]
            groups = self.groups.setdefault(name, set())
            if operation == "attach":
                groups.add(group)
            else:
                groups.discard(group)
        else:
            raise AssertionError(script)
        return ""


class _FakeMinioGovernanceBackend:
    def __init__(self, rows: list[dict[str, Any]] | None = None) -> None:
        self.applied: list[AccessPolicy] = []
        self.revoked: list[str] = []
        self._rows = rows or []

    def list_policies(self, *, table_name: str | None = None) -> list[dict[str, Any]]:
        return list(self._rows)

    def apply_policy(self, *, policy: AccessPolicy) -> None:
        self.applied.append(policy)

    def revoke_policy(self, *, policy_id: str) -> None:
        self.revoked.append(policy_id)


@pytest.mark.parametrize("compiler", [PostgresCompiler, MinioCompiler])
def test_unsafe_role_names_are_refused(compiler: type[PostgresCompiler | MinioCompiler]) -> None:
    rbac = _rbac(
        [_policy("p1", "dataset.read", "dataset", "a.b", roles=("bad-role",))],
        roles={"bad-role": {"inherits": []}},
    )
    with pytest.raises(ValueError, match="Unsafe role_name"):
        compiler().compile(rbac, _ctx("any"))


def test_postgres_takes_a_wildcard_only_for_the_table() -> None:
    rbac = _rbac([_policy("p1", "dataset.read", "dataset", "analytics.*.events")])
    with pytest.raises(ValueError, match="Wildcards only allowed in final segment"):
        PostgresCompiler().compile(rbac, _ctx("postgres"))


class TestMinioCompiler:
    def test_registered(self) -> None:
        assert COMPILER_REGISTRY["minio"] is MinioCompiler
        assert isinstance(get_compiler("minio"), MinioCompiler)

    def test_dataset_read_policy_document(self) -> None:
        rbac = _rbac([_policy("p1", "dataset.read", "dataset", "lake.orders")])
        artifacts = MinioCompiler().compile(rbac, _ctx("minio"))

        assert len(artifacts) == 1
        artifact = artifacts[0]
        assert artifact.artifact_type == "policy_doc"
        assert artifact.name == "phlo_phlo_analyst__lake_orders__dataset_read"
        document = json.loads(artifact.statement)
        assert document["Version"] == "2012-10-17"
        actions = {action for stmt in document["Statement"] for action in stmt["Action"]}
        assert {"s3:GetObject", "s3:GetObjectVersion", "s3:ListBucket"} <= actions
        assert "s3:PutObject" not in actions
        resources = {resource for stmt in document["Statement"] for resource in stmt["Resource"]}
        assert resources == {
            "arn:aws:s3:::lake",
            "arn:aws:s3:::lake/warehouse/lake/orders/*",
            "arn:aws:s3:::lake/warehouse/lake/orders_????????-????-????-????-????????????/*",
            f"arn:aws:s3:::lake/warehouse/lake/orders-{'?' * 32}/*",
        }

    @staticmethod
    def _opens(resource: str, roots: tuple[str, ...], *paths: str) -> list[bool]:
        """Whether a rule for ``resource`` lets someone read each of ``paths``."""
        from phlo_minio.governance import MinioGovernanceBackend

        context = CompilerContext(backend_name="minio", table_roots=roots)
        [artifact] = MinioCompiler().compile(
            _rbac([_policy("p1", "dataset.read", "dataset", resource)]), context
        )
        backend = MinioGovernanceBackend(runner=_PolicyMcRunner({}, {}))
        backend.apply_policy(
            policy=AccessPolicy(
                policy_id=artifact.name, principal="analyst", table_pattern=artifact.statement
            )
        )
        return [
            backend.check_access(principal="analyst", table_name=path, action="s3:GetObject")
            for path in paths
        ]

    def test_a_rule_covers_the_tables_of_every_store(self) -> None:
        """Files of Delta tables were left out."""
        roots = ("s3://lake/warehouse", "s3://lake/warehouse/delta", "s3://my-other.lake")
        paths = (
            "lake/warehouse/sales/orders/1",
            "lake/warehouse/delta/sales/orders/1",
            "my-other.lake/sales/orders/1",
            "lake/warehouse/delta/hr/pay/1",
            "my-other.lake/hr/pay/1",
        )
        assert self._opens("sales.*", roots, *paths) == [True] * 3 + [False] * 2
        assert self._opens("sales.orders", roots, *paths) == [True] * 3 + [False] * 2
        assert self._opens("*", roots, *paths) == [True] * 5

    @pytest.mark.parametrize("resource", ["delta.*", "delta.hr", "d*"])
    def test_a_rule_never_opens_the_folder_of_another_store(self, resource: str) -> None:
        """Iceberg's schema `delta` would be the folder with everybody's Delta tables."""
        nested = ("s3://lake/warehouse", "s3://lake/warehouse/delta")
        with pytest.raises(ValueError, match="would also open the tables in"):
            self._opens(resource, nested)
        assert self._opens(resource, nested[:1], "lake/warehouse/delta/hr/1") == [True]

    def test_compiled_grant_can_verify_object_access_with_conditional_bucket_listing(self) -> None:
        from phlo_minio.governance import MinioGovernanceBackend

        artifact = MinioCompiler().compile(
            _rbac([_policy("p1", "dataset.read", "dataset", "lake.orders")]), _ctx("minio")
        )[0]
        backend = MinioGovernanceBackend(runner=_PolicyMcRunner({}, {}))
        backend.apply_policy(
            policy=AccessPolicy(
                policy_id=artifact.name, principal="analyst", table_pattern=artifact.statement
            )
        )
        assert backend.check_access(
            principal="analyst", table_name="lake/warehouse/lake/orders/one", action="s3:GetObject"
        )
        folder = "73e106e5-9fd6-4212-af43-2af040246ec2/data/1.parquet"
        assert backend.check_access(
            principal="analyst",
            table_name=f"lake/warehouse/lake/orders_{folder}",
            action="s3:GetObject",
        )
        for neighbour in ("orders_archive/one", f"orders_archive_{folder}"):
            assert not backend.check_access(
                principal="analyst",
                table_name=f"lake/warehouse/lake/{neighbour}",
                action="s3:GetObject",
            )
        assert not backend.check_access(
            principal="analyst", table_name="lake/warehouse/lake/other/one", action="s3:GetObject"
        )
        assert not backend.check_access(
            principal="analyst", table_name="lake", action="s3:ListBucket"
        )

    @pytest.mark.parametrize("there", [True, False])
    def test_the_group_of_a_role_is_made_when_it_is_missing(self, there: bool) -> None:
        """MinIO refused to attach a policy to a group that nobody had joined."""
        from phlo_minio.governance import MinioGovernanceBackend

        scripts: list[str] = []

        def runner(script: str) -> str:
            scripts.append(script)
            return json.dumps({"groups": ["analyst"] if there else []})

        MinioGovernanceBackend(runner=runner)._ensure_group("analyst")
        made = [script for script in scripts if "group add" in script]
        assert len(made) == (0 if there else 1)
        # The user that joins to make it must not stay.
        assert all("user remove" in script and "group remove" in script for script in made)

    def test_dataset_write_includes_put_and_delete(self) -> None:
        rbac = _rbac([_policy("p1", "dataset.write", "dataset", "lake.orders")])
        artifacts = MinioCompiler().compile(rbac, _ctx("minio"))
        document = json.loads(artifacts[0].statement)
        actions = {action for stmt in document["Statement"] for action in stmt["Action"]}
        assert {"s3:PutObject", "s3:DeleteObject"} <= actions

    def test_unknown_pair_raises_surface_skipped(self) -> None:
        rbac = _rbac([_policy("p1", "service.read", "service", "x")])
        assert MinioCompiler().compile(rbac, _ctx("minio")) == []
        rbac_unknown = _rbac([_policy("p2", "nope.nope", "nope", "x")])
        with pytest.raises(ValueError, match="minio cannot compile policy"):
            MinioCompiler().compile(rbac_unknown, _ctx("minio"))

    def test_verify_round_trip(self) -> None:
        rbac = _rbac([_policy("p1", "dataset.read", "dataset", "lake.orders")])
        desired = MinioCompiler().compile(rbac, _ctx("minio"))
        backend = _FakeMinioGovernanceBackend(
            rows=[
                {
                    "policy_name": desired[0].name,
                    "document": desired[0].statement,
                    "role": "phlo_analyst",
                }
            ]
        )
        compiler = MinioCompiler(backend=cast(GovernanceBackend, backend))

        result = compiler.verify(rbac, _ctx("minio"))

        assert result.in_sync

    def test_verify_detects_drift(self) -> None:
        backend = _FakeMinioGovernanceBackend(rows=[])
        compiler = MinioCompiler(backend=cast(GovernanceBackend, backend))
        rbac = _rbac([_policy("p1", "dataset.read", "dataset", "lake.orders")])

        result = compiler.verify(rbac, _ctx("minio"))

        assert not result.in_sync
        assert len(result.missing) == 1

    def test_read_and_write_on_same_resource_do_not_collide(self) -> None:
        rbac = _rbac(
            [
                _policy("p1", "dataset.read", "dataset", "lake.orders"),
                _policy("p2", "dataset.write", "dataset", "lake.orders"),
            ]
        )
        artifacts = MinioCompiler().compile(rbac, _ctx("minio"))
        names = [a.name for a in artifacts]

        assert len(set(names)) == 2
        assert names == [
            "phlo_phlo_analyst__lake_orders__dataset_read",
            "phlo_phlo_analyst__lake_orders__dataset_write",
        ]

        backend = _FakeMinioGovernanceBackend(rows=[])
        compiler = MinioCompiler(backend=cast(GovernanceBackend, backend))
        plan = compiler.plan(rbac, _ctx("minio"))

        creates = [c.artifact.name for c in plan.changes if c.change_type == "create"]
        assert creates == names

    def test_verify_flags_detached_document_as_mismatched(self) -> None:
        rbac = _rbac([_policy("p1", "dataset.read", "dataset", "lake.orders")])
        desired = MinioCompiler().compile(rbac, _ctx("minio"))
        backend = _FakeMinioGovernanceBackend(
            rows=[
                {
                    "policy_name": desired[0].name,
                    "document": desired[0].statement,
                    "role": "",
                }
            ]
        )
        compiler = MinioCompiler(backend=cast(GovernanceBackend, backend))

        result = compiler.verify(rbac, _ctx("minio"))

        assert not result.in_sync
        assert [a.name for a in result.mismatched] == [desired[0].name]
        assert not result.missing and not result.extra

        plan = compiler.plan(rbac, _ctx("minio"))
        sequence = [(c.change_type, c.artifact.name) for c in plan.changes]
        assert sequence == [("delete", desired[0].name), ("create", desired[0].name)]

    def test_verify_flags_stale_document_content_as_mismatched(self) -> None:
        rbac = _rbac([_policy("p1", "dataset.read", "dataset", "lake.orders")])
        desired = MinioCompiler().compile(rbac, _ctx("minio"))
        stale = json.loads(desired[0].statement)
        stale["Statement"][1]["Action"].append("s3:PutObject")
        backend = _FakeMinioGovernanceBackend(
            rows=[
                {
                    "policy_name": desired[0].name,
                    "document": json.dumps(stale, sort_keys=True),
                    "role": "phlo_analyst",
                }
            ]
        )
        compiler = MinioCompiler(backend=cast(GovernanceBackend, backend))

        result = compiler.verify(rbac, _ctx("minio"))

        assert not result.in_sync
        assert len(result.mismatched) == 1

    def test_verify_tolerates_minio_reordered_action_list(self) -> None:
        """MinIO does not preserve Action order; a reordered document is
        still converged, not drift."""
        rbac = _rbac([_policy("p1", "dataset.write", "dataset", "lake.orders")])
        desired = MinioCompiler().compile(rbac, _ctx("minio"))
        stored = json.loads(desired[0].statement)
        stored["Statement"][1]["Action"] = list(reversed(stored["Statement"][1]["Action"]))
        backend = _FakeMinioGovernanceBackend(
            rows=[
                {
                    "policy_name": desired[0].name,
                    "document": json.dumps(stored, sort_keys=True),
                    "role": "phlo_analyst",
                }
            ]
        )
        compiler = MinioCompiler(backend=cast(GovernanceBackend, backend))

        result = compiler.verify(rbac, _ctx("minio"))

        assert result.in_sync

    def test_listing_failure_propagates(self) -> None:
        class _FailingBackend(_FakeMinioGovernanceBackend):
            def list_policies(self, *, table_name: str | None = None) -> list[dict[str, Any]]:
                raise RuntimeError("mc unreachable")

        compiler = MinioCompiler(backend=cast(GovernanceBackend, _FailingBackend()))
        rbac = _rbac([_policy("p1", "dataset.read", "dataset", "lake.orders")])

        with pytest.raises(RuntimeError, match="mc unreachable"):
            compiler.read_current_state(_ctx("minio"))
        with pytest.raises(RuntimeError, match="mc unreachable"):
            compiler.verify(rbac, _ctx("minio"))


class TestMinioGovernanceBackend:
    @pytest.mark.parametrize("existing", [False, True])
    def test_apply_reconciles_document_and_attachments(self, existing: bool) -> None:
        from phlo_minio.governance import MinioGovernanceBackend

        runner = _PolicyMcRunner() if existing else _PolicyMcRunner({}, {})
        backend = MinioGovernanceBackend(runner=runner)
        document = {
            "Version": "2012-10-17",
            "Statement": [
                {
                    "Effect": "Allow",
                    "Action": "s3:GetObject",
                    "Resource": "arn:aws:s3:::lake/orders/*",
                }
            ],
        }
        policy = AccessPolicy(
            policy_id="phlo_orders",
            principal="analyst",
            table_pattern=json.dumps(document),
            action="policy_doc",
            effect="ALLOW",
        )
        backend.apply_policy(policy=policy)
        backend.apply_policy(policy=policy)
        assert backend.list_policies() == [
            {
                "policy_name": "phlo_orders",
                "role": "analyst",
                "document": json.dumps(document, sort_keys=True),
            }
        ]
        assert backend.check_access(
            principal="analyst", table_name="lake/orders/one", action="s3:GetObject"
        )
        assert not backend.check_access(
            principal="old", table_name="lake/orders/one", action="s3:GetObject"
        )
        assert not backend.check_access(
            principal="analyst", table_name="lake/other/one", action="s3:GetObject"
        )

    @pytest.mark.parametrize("replacement", ["{broken", "[]", '{"Statement": 3}'])
    def test_invalid_replacement_preserves_previous_policy(self, replacement: str) -> None:
        from phlo_minio.governance import MinioGovernanceBackend

        runner = _PolicyMcRunner()
        backend = MinioGovernanceBackend(runner=runner)
        previous = backend.list_policies()
        with pytest.raises(ValueError):
            backend.apply_policy(
                policy=AccessPolicy(
                    policy_id="phlo_orders",
                    principal="analyst",
                    table_pattern=replacement,
                    action="policy_doc",
                    effect="ALLOW",
                )
            )
        assert backend.list_policies() == previous
        assert backend.check_access(
            principal="old", table_name="lake/orders/one", action="s3:GetObject"
        )

    def test_failed_create_preserves_policy_and_partial_attachment_can_reconcile(self) -> None:
        from phlo_minio.governance import MinioGovernanceBackend

        runner = _PolicyMcRunner()
        backend = MinioGovernanceBackend(runner=runner)
        previous = backend.list_policies()
        document = {
            "Statement": [
                {
                    "Effect": "Allow",
                    "Action": "s3:GetObject",
                    "Resource": "arn:aws:s3:::lake/orders/*",
                }
            ]
        }
        policy = AccessPolicy(
            policy_id="phlo_orders",
            principal="analyst",
            table_pattern=json.dumps(document),
            action="policy_doc",
            effect="ALLOW",
        )
        runner.fail_create = True
        with pytest.raises(RuntimeError, match="create refused"):
            backend.apply_policy(policy=policy)
        assert backend.list_policies() == previous
        runner.fail_create = False
        runner.fail_detach = True
        with pytest.raises(RuntimeError, match="detach refused"):
            backend.apply_policy(policy=policy)
        runner.fail_detach = False
        backend.apply_policy(policy=policy)
        assert backend.list_policies() == [
            {
                "policy_name": "phlo_orders",
                "role": "analyst",
                "document": json.dumps(document, sort_keys=True),
            }
        ]

    def test_apply_rejects_unmanaged_name(self) -> None:
        from phlo_minio.governance import MinioGovernanceBackend

        backend = MinioGovernanceBackend(runner=_FakeMcRunner())
        with pytest.raises(ValueError, match="phlo_"):
            backend.apply_policy(
                policy=AccessPolicy(
                    policy_id="unmanaged",
                    principal="phlo_analyst",
                    table_pattern="{}",
                    action="policy_doc",
                    effect="ALLOW",
                )
            )

    def test_revoke_detaches_then_removes(self) -> None:
        from phlo_minio.governance import MinioGovernanceBackend

        runner = _FakeMcRunner(
            outputs={
                "policy entities": json.dumps(
                    {"result": {"groupPolicyMappings": [{"group": "phlo_analyst", "policies": []}]}}
                )
            }
        )
        backend = MinioGovernanceBackend(runner=runner)
        backend.revoke_policy(policy_id="phlo_phlo_analyst__lake_orders")

        assert runner.scripts == [
            "mc admin policy entities local --policy phlo_phlo_analyst__lake_orders --json",
            "mc admin policy detach local phlo_phlo_analyst__lake_orders --group phlo_analyst",
            "mc admin policy remove local phlo_phlo_analyst__lake_orders",
        ]

    def test_revoke_detached_policy_just_removes(self) -> None:
        from phlo_minio.governance import MinioGovernanceBackend

        runner = _FakeMcRunner()
        MinioGovernanceBackend(runner=runner).revoke_policy(policy_id="phlo_orphan")
        assert runner.scripts == [
            "mc admin policy entities local --policy phlo_orphan --json",
            "mc admin policy remove local phlo_orphan",
        ]

    def test_list_policies_filters_managed(self) -> None:
        from phlo_minio.governance import MinioGovernanceBackend

        doc = {"Version": "2012-10-17", "Statement": [{"Effect": "Allow"}]}
        runner = _FakeMcRunner(
            outputs={
                "policy list": "\n".join(
                    [
                        json.dumps({"policy": "phlo_phlo_analyst__lake_orders"}),
                        json.dumps({"policy": "consoleAdmin"}),
                    ]
                ),
                "policy info": json.dumps({"policyDocument": doc}),
                "policy entities": json.dumps(
                    {"result": {"groupPolicyMappings": [{"group": "phlo_analyst", "policies": []}]}}
                ),
            }
        )
        rows = MinioGovernanceBackend(runner=runner).list_policies()

        assert len(rows) == 1
        assert rows[0]["policy_name"] == "phlo_phlo_analyst__lake_orders"
        assert rows[0]["role"] == "phlo_analyst"
        assert json.loads(rows[0]["document"]) == doc

    def test_list_policies_parses_current_mc_shapes(self) -> None:
        """Current mc nests the doc under policyInfo.Policy and emits
        attached group names under policyMappings[].groups — both were
        missed by the older shapes and produced false drift on a live run."""
        from phlo_minio.governance import MinioGovernanceBackend

        doc = {"Version": "2012-10-17", "Statement": [{"Effect": "Allow"}]}
        runner = _FakeMcRunner(
            outputs={
                "policy list": json.dumps({"policy": "phlo_phlo_analyst__lake_orders"}),
                "policy info": json.dumps(
                    {
                        "policy": "phlo_phlo_analyst__lake_orders",
                        "policyInfo": {
                            "PolicyName": "phlo_phlo_analyst__lake_orders",
                            "Policy": doc,
                        },
                    }
                ),
                "policy entities": json.dumps(
                    {
                        "result": {
                            "policyMappings": [
                                {
                                    "policy": "phlo_phlo_analyst__lake_orders",
                                    "users": None,
                                    "groups": ["phlo_analyst"],
                                }
                            ]
                        }
                    }
                ),
            }
        )
        rows = MinioGovernanceBackend(runner=runner).list_policies()

        assert rows[0]["role"] == "phlo_analyst"
        assert json.loads(rows[0]["document"]) == doc

    def test_list_policies_reports_detached_document(self) -> None:
        from phlo_minio.governance import MinioGovernanceBackend

        runner = _FakeMcRunner(
            outputs={
                "policy list": json.dumps({"policy": "phlo_phlo_analyst__lake_orders"}),
                "policy info": json.dumps({"policyDocument": {"Statement": []}}),
            }
        )
        rows = MinioGovernanceBackend(runner=runner).list_policies()

        assert rows[0]["role"] == ""

    def test_list_policies_propagates_mc_failure(self) -> None:
        from phlo_minio.governance import MinioGovernanceBackend

        runner = _FakeMcRunner()
        runner.fail = True
        with pytest.raises(RuntimeError, match="mc exploded"):
            MinioGovernanceBackend(runner=runner).list_policies()

    def test_check_access(self) -> None:
        from phlo_minio.governance import MinioGovernanceBackend

        doc = {
            "Version": "2012-10-17",
            "Statement": [
                {
                    "Effect": "Allow",
                    "Action": ["s3:GetObject"],
                    "Resource": ["arn:aws:s3:::lake/lake/orders*"],
                }
            ],
        }
        runner = _FakeMcRunner(
            outputs={
                "policy entities": json.dumps(
                    {
                        "result": {
                            "groupMappings": [
                                {
                                    "group": "phlo_analyst",
                                    "policies": ["phlo_phlo_analyst__lake_orders"],
                                }
                            ]
                        }
                    }
                ),
                "policy info": json.dumps({"policyDocument": doc}),
            }
        )
        backend = MinioGovernanceBackend(runner=runner)
        assert backend.check_access(
            principal="phlo_analyst",
            table_name="arn:aws:s3:::lake/lake/orders/part-1",
            action="s3:GetObject",
        )
        assert not backend.check_access(
            principal="phlo_analyst",
            table_name="arn:aws:s3:::lake/lake/orders/part-1",
            action="s3:PutObject",
        )

    @pytest.mark.parametrize(
        "separate, reverse", [(False, False), (False, True), (True, False), (True, True)]
    )
    def test_explicit_deny_wins_across_all_policies(self, separate, reverse) -> None:
        from phlo_minio.governance import MinioGovernanceBackend

        allow = {"Effect": "Allow", "Action": "s3:GetObject", "Resource": "arn:aws:s3:::lake/*"}
        deny = {
            "Effect": "Deny",
            "Action": "s3:GetObject",
            "Resource": "arn:aws:s3:::lake/orders/*",
        }
        statements = [deny, allow] if reverse else [allow, deny]
        documents = (
            {f"phlo_{i}": {"Statement": [statement]} for i, statement in enumerate(statements)}
            if separate
            else {"phlo_both": {"Statement": statements}}
        )
        runner = _PolicyMcRunner(documents, {name: {"analyst"} for name in documents})
        backend = MinioGovernanceBackend(runner=runner)
        assert not backend.check_access(
            principal="analyst", table_name="lake/orders/one", action="s3:GetObject"
        )
        assert backend.check_access(
            principal="analyst", table_name="lake/other/one", action="s3:GetObject"
        )

    @pytest.mark.parametrize(
        "unsupported",
        [
            {"Condition": {"StringEquals": {"s3:prefix": "private/"}}},
            {"NotAction": "s3:PutObject"},
            {"NotResource": "arn:aws:s3:::private/*"},
            {"Principal": "*"},
        ],
    )
    def test_simulation_refuses_unsupported_iam_constructs(self, unsupported) -> None:
        from phlo_minio.governance import MinioGovernanceBackend

        statement = {
            "Effect": "Allow",
            "Action": "s3:GetObject",
            "Resource": "arn:aws:s3:::lake/*",
            **unsupported,
        }
        runner = _PolicyMcRunner(
            {"phlo_custom": {"Statement": [statement]}}, {"phlo_custom": {"analyst"}}
        )
        assert not MinioGovernanceBackend(runner=runner).check_access(
            principal="analyst", table_name="lake/orders/one", action="s3:GetObject"
        )

    def test_unreadable_policy_cannot_hide_a_deny(self) -> None:
        from phlo_minio.governance import MinioGovernanceBackend

        runner = _PolicyMcRunner()
        runner.documents["phlo_unknown"] = {
            "Statement": [{"Effect": "Deny", "Action": "*", "Resource": "*"}]
        }
        runner.groups["phlo_unknown"] = {"old"}
        runner.unreadable.add("phlo_unknown")
        assert not MinioGovernanceBackend(runner=runner).check_access(
            principal="old", table_name="lake/orders/one", action="s3:GetObject"
        )

    @pytest.mark.parametrize(
        "pattern, target, expected",
        [
            ("part-?", "part-1", True),
            ("part-?", "part-12", False),
            ("part-[12]", "part-1", False),
            ("part-[12]", "part-[12]", True),
        ],
    )
    def test_simulation_matches_iam_wildcards_not_shell_character_classes(
        self, pattern, target, expected
    ) -> None:
        from phlo_minio.governance import MinioGovernanceBackend

        document = {
            "Statement": [
                {"Effect": "Allow", "Action": "s3:Get*", "Resource": f"arn:aws:s3:::lake/{pattern}"}
            ]
        }
        runner = _PolicyMcRunner({"phlo_read": document}, {"phlo_read": {"analyst"}})
        assert (
            MinioGovernanceBackend(runner=runner).check_access(
                principal="analyst", table_name=f"lake/{target}", action="s3:GetObject"
            )
            is expected
        )

    def test_probe(self) -> None:
        from phlo_minio.governance import MinioGovernanceBackend

        assert MinioGovernanceBackend(runner=_FakeMcRunner()).probe()
        failing = _FakeMcRunner()
        failing.fail = True
        assert not MinioGovernanceBackend(runner=failing).probe()


class _FakeNessieGovernanceBackend:
    def __init__(self, rows: list[dict[str, Any]] | None = None) -> None:
        self.applied: list[AccessPolicy] = []
        self.revoked: list[str] = []
        self._rows = rows or []

    def list_policies(self, *, table_name: str | None = None) -> list[dict[str, Any]]:
        return list(self._rows)

    def apply_policy(self, *, policy: AccessPolicy) -> None:
        self.applied.append(policy)

    def revoke_policy(self, *, policy_id: str) -> None:
        self.revoked.append(policy_id)


class TestNessieCompiler:
    def test_registered(self) -> None:
        assert COMPILER_REGISTRY["nessie"] is NessieCompiler
        assert isinstance(get_compiler("nessie"), NessieCompiler)

    def test_catalog_rule_has_no_path(self) -> None:
        rbac = _rbac([_policy("p1", "catalog.read", "catalog", "*")])
        artifacts = NessieCompiler().compile(rbac, _ctx("nessie"))

        assert len(artifacts) == 1
        expression = artifacts[0].metadata["expression"]
        assert "role=='phlo_analyst'" in expression
        assert "'VIEW_REFERENCE'" in expression
        assert "path" not in expression
        assert artifacts[0].statement.startswith("nessie.server.authorization.rules.")

    def test_dataset_rule_scopes_path(self) -> None:
        rbac = _rbac([_policy("p1", "dataset.read", "dataset", "lake.orders")])
        artifacts = NessieCompiler().compile(rbac, _ctx("nessie"))
        expression = artifacts[0].metadata["expression"]

        assert r"path.matches('^lake\.orders$')" in expression

    def test_dataset_rule_escaped_path_does_not_overmatch(self) -> None:
        from phlo_nessie.governance import _evaluate_rule

        rbac = _rbac([_policy("p1", "dataset.read", "dataset", "lake.orders")])
        artifacts = NessieCompiler().compile(rbac, _ctx("nessie"))
        expression = artifacts[0].metadata["expression"]

        assert _evaluate_rule(
            expression, role="phlo_analyst", op="READ_ENTITY_VALUE", ref="main", path="lake.orders"
        )
        assert not _evaluate_rule(
            expression, role="phlo_analyst", op="READ_ENTITY_VALUE", ref="main", path="lakeXorders"
        )
        # CEL matches() is unanchored; the rendered regex must be anchored so a
        # path containing the name as a substring is not authorized.
        assert not _evaluate_rule(
            expression,
            role="phlo_analyst",
            op="READ_ENTITY_VALUE",
            ref="main",
            path="private.lake.orders.archive",
        )

    def test_unknown_pair_raises_surface_skipped(self) -> None:
        rbac = _rbac([_policy("p1", "settings.read", "settings", "x")])
        assert NessieCompiler().compile(rbac, _ctx("nessie")) == []
        rbac_unknown = _rbac([_policy("p2", "nope.nope", "nope", "x")])
        with pytest.raises(ValueError, match="nessie cannot compile policy"):
            NessieCompiler().compile(rbac_unknown, _ctx("nessie"))

    def test_verify_round_trip(self) -> None:
        rbac = _rbac([_policy("p1", "catalog.read", "catalog", "*")])
        desired = NessieCompiler().compile(rbac, _ctx("nessie"))
        backend = _FakeNessieGovernanceBackend(
            rows=[{"policy_id": desired[0].name, "rule": desired[0].metadata["expression"]}]
        )
        compiler = NessieCompiler(backend=cast(GovernanceBackend, backend))

        assert compiler.verify(rbac, _ctx("nessie")).in_sync


class TestNessieGovernanceBackend:
    def test_apply_writes_rules_file(self, tmp_path) -> None:
        from phlo_nessie.governance import NessieGovernanceBackend

        rules_path = tmp_path / "authz.properties"
        backend = NessieGovernanceBackend(rules_path=rules_path)
        backend.apply_policy(
            policy=AccessPolicy(
                policy_id="phlo_phlo_analyst__catalog_read__all",
                principal="phlo_analyst",
                table_pattern="op in ['VIEW_REFERENCE'] && role=='phlo_analyst'",
                action="authz_rule",
                effect="ALLOW",
            )
        )

        content = rules_path.read_text()
        assert (
            "nessie.server.authorization.rules.phlo_phlo_analyst__catalog_read__all="
            "op in ['VIEW_REFERENCE'] && role=='phlo_analyst'" in content
        )

    def test_revoke_removes_rule(self, tmp_path) -> None:
        from phlo_nessie.governance import NessieGovernanceBackend

        rules_path = tmp_path / "authz.properties"
        backend = NessieGovernanceBackend(rules_path=rules_path)
        backend.apply_policy(
            policy=AccessPolicy(
                policy_id="phlo_x__r",
                principal="phlo_x",
                table_pattern="op in ['VIEW_REFERENCE'] && role=='phlo_x'",
                action="authz_rule",
                effect="ALLOW",
            )
        )
        backend.revoke_policy(policy_id="phlo_x__r")

        assert "phlo_x__r" not in rules_path.read_text()

    @pytest.mark.parametrize(
        ("checks", "says"), [("true", "restart nessie"), ("false", "it would refuse them too")]
    )
    def test_says_what_is_left_before_rules_count(self, tmp_path, monkeypatch, checks, says):
        """Turning the checks on without a sign-in locked Trino and phlo out."""
        from phlo_nessie.governance import NessieGovernanceBackend

        monkeypatch.setenv("NESSIE_AUTHZ_ENABLED", checks)
        (note,) = NessieGovernanceBackend(rules_path=tmp_path / "rules").left_to_do()
        assert says in note

    def test_list_policies_parses_file(self, tmp_path) -> None:
        from phlo_nessie.governance import NessieGovernanceBackend

        rules_path = tmp_path / "authz.properties"
        rules_path.write_text(
            "nessie.server.authorization.rules.phlo_a=op in ['VIEW_REFERENCE'] && role=='a'\n"
            "nessie.server.authorization.rules.unmanaged=op in ['X']\n"
        )
        rows = NessieGovernanceBackend(rules_path=rules_path).list_policies()

        assert rows == [{"policy_id": "phlo_a", "rule": "op in ['VIEW_REFERENCE'] && role=='a'"}]

    def test_check_access_evaluates_rules(self, tmp_path) -> None:
        from phlo_nessie.governance import NessieGovernanceBackend

        rules_path = tmp_path / "authz.properties"
        backend = NessieGovernanceBackend(rules_path=rules_path)
        backend.apply_policy(
            policy=AccessPolicy(
                policy_id="phlo_analyst__read",
                principal="phlo_analyst",
                table_pattern=(
                    "op in ['VIEW_REFERENCE','READ_ENTITY_VALUE'] && "
                    "role=='phlo_analyst' && path.matches('lake.*')"
                ),
                action="authz_rule",
                effect="ALLOW",
            )
        )

        assert backend.check_access(
            principal="phlo_analyst",
            table_name="lake.orders",
            action="dataset.read",
        )
        assert not backend.check_access(
            principal="phlo_analyst",
            table_name="other.table",
            action="dataset.read",
        )
        assert not backend.check_access(
            principal="phlo_analyst",
            table_name="lake.orders",
            action="dataset.write",
        )
        assert not backend.check_access(
            principal="phlo_other",
            table_name="lake.orders",
            action="dataset.read",
        )

    def test_probe_requires_live_nessie(self, tmp_path) -> None:
        from phlo_nessie.governance import NessieGovernanceBackend

        backend = NessieGovernanceBackend(
            rules_path=tmp_path / "missing.properties",
            live_check=lambda: False,
        )
        assert not backend.probe()
        assert backend.probe_reason() == "nessie_unreachable"

    def test_probe_missing_rules_file_ok_when_live(self, tmp_path) -> None:
        from phlo_nessie.governance import NessieGovernanceBackend

        backend = NessieGovernanceBackend(
            rules_path=tmp_path / "missing.properties",
            live_check=lambda: True,
        )
        assert backend.probe()

    def test_probe_staged_rules_pending_restart(self, tmp_path) -> None:
        from datetime import UTC, datetime

        from phlo_nessie.governance import NessieGovernanceBackend

        rules_path = tmp_path / "authz.properties"
        rules_path.write_text("nessie.server.authorization.rules.phlo_a=op in ['X']\n")
        backend = NessieGovernanceBackend(
            rules_path=rules_path,
            live_check=lambda: True,
            started_at=lambda: datetime(2000, 1, 1, tzinfo=UTC),
        )
        assert not backend.probe()
        assert backend.probe_reason() == "nessie_rules_pending_restart"

    def test_probe_loaded_rules(self, tmp_path) -> None:
        from datetime import UTC, datetime

        from phlo_nessie.governance import NessieGovernanceBackend

        rules_path = tmp_path / "authz.properties"
        rules_path.write_text("nessie.server.authorization.rules.phlo_a=op in ['X']\n")
        backend = NessieGovernanceBackend(
            rules_path=rules_path,
            live_check=lambda: True,
            started_at=lambda: datetime.now(UTC),
        )
        assert backend.probe()

    def test_probe_load_state_unobservable(self, tmp_path) -> None:
        from phlo_nessie.governance import NessieGovernanceBackend

        rules_path = tmp_path / "authz.properties"
        rules_path.write_text("nessie.server.authorization.rules.phlo_a=op in ['X']\n")
        backend = NessieGovernanceBackend(
            rules_path=rules_path,
            live_check=lambda: True,
            started_at=lambda: None,
        )
        assert not backend.probe()
        assert backend.probe_reason() == "nessie_load_state_unobservable"

    def test_list_policies_read_failure_propagates(self, tmp_path) -> None:
        from phlo_nessie.governance import NessieGovernanceBackend

        backend = NessieGovernanceBackend(
            rules_path=tmp_path,
            live_check=lambda: False,
        )
        with pytest.raises(OSError):
            backend.list_policies()
