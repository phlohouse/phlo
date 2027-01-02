"""Governance compilers for the services that phlo runs.

Postgres, MinIO, and Nessie each get a ``GovernanceCompiler`` that writes rules;
Trino's says why it has none. Canonical
pairs a compiler does not own skip to the surface layer; unknown pairs
raise so a policy naming no enforcing backend fails loudly.
"""

from __future__ import annotations

import json
import re
from fnmatch import fnmatchcase
from typing import Any
from urllib.parse import urlsplit

from phlo.capabilities.interfaces import AccessPolicy
from phlo.rbac.compiler import (
    CompilerContext,
    GovernanceCompiler,
    _validate_sql_identifier,
    _validate_sql_privilege,
    _validate_sql_resource_pattern,
)
from phlo.rbac.models import (
    BackendArtifact,
    CanonicalRBAC,
    PolicyChange,
    PolicyRule,
    SyncPlan,
    VerifyResult,
)

_SAFE_SLUG_RE = re.compile(r"[^a-zA-Z0-9_-]+")


def _slug(value: str) -> str:
    """Reduce a resource or action name to a backend-safe artifact slug."""
    return _SAFE_SLUG_RE.sub("_", value).strip("_") or "all"


def _plan_content_aware(
    compiler: GovernanceCompiler,
    rbac: CanonicalRBAC,
    context: CompilerContext,
) -> SyncPlan:
    """Plan by name and content: a same-name artifact whose rendered
    content differs is replaced (delete + create), not skipped."""
    desired, notes = compiler.wanted(rbac, context)
    desired_by_name = {a.name: a for a in desired}
    current_by_name = {a.name: a for a in compiler.read_current_state(context)}
    changes: list[PolicyChange] = []
    for name, artifact in desired_by_name.items():
        observed = current_by_name.get(name)
        if observed is not None and not compiler._artifact_equivalent(artifact, observed):
            changes.append(
                PolicyChange(
                    change_type="delete",
                    backend=compiler.backend_name,
                    artifact=observed,
                )
            )
            observed = None
        if observed is None:
            changes.append(
                PolicyChange(
                    change_type="create",
                    backend=compiler.backend_name,
                    artifact=artifact,
                )
            )
    for name, artifact in current_by_name.items():
        if name not in desired_by_name:
            changes.append(
                PolicyChange(
                    change_type="delete",
                    backend=compiler.backend_name,
                    artifact=artifact,
                )
            )
    return SyncPlan(
        version_hash=rbac.version_hash or "",
        backend=compiler.backend_name,
        changes=tuple(changes),
        notes=notes,
    )


def _verify_content_aware(
    compiler: GovernanceCompiler,
    rbac: CanonicalRBAC,
    context: CompilerContext,
) -> VerifyResult:
    """Verify by name and content: same-name artifacts whose rendered
    content differs are reported as ``mismatched``."""
    desired, notes = compiler.wanted(rbac, context)
    desired_by_name = {a.name: a for a in desired}
    current_by_name = {a.name: a for a in compiler.read_current_state(context)}
    missing = [a for n, a in desired_by_name.items() if n not in current_by_name]
    extra = [a for n, a in current_by_name.items() if n not in desired_by_name]
    mismatched = [
        a
        for n, a in desired_by_name.items()
        if (o := current_by_name.get(n)) is not None and not compiler._artifact_equivalent(a, o)
    ]
    return VerifyResult(
        backend=compiler.backend_name,
        in_sync=not missing and not extra and not mismatched,
        missing=tuple(missing),
        extra=tuple(extra),
        mismatched=tuple(mismatched),
        notes=notes,
    )


def _database_role(role: str) -> str:
    """The Postgres role that carries a role's grants, told apart from other people's roles."""
    prefix = CompilerContext.managed_prefix
    return role if role.startswith(prefix) else f"{prefix}{role}"


class PostgresCompiler(GovernanceCompiler):
    """Compiler for PostgreSQL role grants.

    The role ``analyst`` becomes the Postgres role ``phlo_analyst``, which has
    no sign-in of its own: a database administrator grants it to people.

    Maps canonical table actions onto table, schema, and predefined-role
    grants: ``schema.table`` grants on one table, ``schema.*`` grants USAGE
    plus ALL TABLES plus default privileges, and ``*`` grants the PG14+
    predefined ``pg_read_all_data``/``pg_write_all_data`` roles.
    """

    POSTGRES_POLICY_PAIRS = frozenset(
        {
            ("table.read", "table"),
            ("table.query", "table"),
            ("table.write", "table"),
        }
    )

    ACTION_MAPPING: dict[str, tuple[str, ...]] = {
        "table.read": ("SELECT",),
        "table.query": ("SELECT",),
        "table.write": ("INSERT", "UPDATE", "DELETE"),
    }

    _READ_ALL_ROLE = "pg_read_all_data"
    _WRITE_ALL_ROLE = "pg_write_all_data"

    @property
    def backend_name(self) -> str:
        """Return the postgres backend identifier."""
        return "postgres"

    def supports_action(self, action: str) -> bool:
        """Return True when the action has a postgres grant mapping."""
        return action in self.ACTION_MAPPING

    def policy_applicability(self, action: str, resource_type: str) -> str:
        """Return whether a policy is postgres-backed, surface-only, or invalid."""
        pair = (action, resource_type)
        if pair in self.POSTGRES_POLICY_PAIRS:
            return "postgres"
        if pair in KNOWN_POLICY_PAIRS:
            return "surface"
        return "unsupported"

    def compile(
        self,
        rbac: CanonicalRBAC,
        context: CompilerContext,
    ) -> list[BackendArtifact]:
        """Compile canonical RBAC into postgres grant artifacts."""
        artifacts: list[BackendArtifact] = []
        for policy in rbac.policies.policies:
            artifacts.extend(self._compile_policy(policy))
        return artifacts

    def _compile_policy(self, policy: PolicyRule) -> list[BackendArtifact]:
        applicability = self.applicability_of(policy)
        if applicability == "surface":
            return []
        if applicability == "unsupported":
            raise ValueError(
                f"postgres cannot compile policy {policy.policy_id!r} for "
                f"{policy.action}/{policy.resource_type}"
            )
        self._ensure_supported_policy_effect(policy)

        privileges = self.ACTION_MAPPING[policy.action]
        resource = policy.resource_id_pattern
        artifacts: list[BackendArtifact] = []
        for role in policy.principal_roles:
            _validate_sql_identifier(role, "role_name")
            role_name = _database_role(role)
            if resource == "*":
                artifacts.append(self._all_data_artifact(role_name, policy))
                continue
            _validate_sql_resource_pattern(resource, "resource_id")
            if resource.endswith(".*"):
                artifacts.extend(
                    self._schema_artifacts(role_name, resource[:-2], privileges, policy)
                )
            else:
                for privilege in privileges:
                    _validate_sql_privilege(privilege)
                    artifacts.append(
                        self._artifact(
                            name=f"{role_name}__{resource}__{privilege}",
                            statement=(f"GRANT {privilege} ON TABLE {resource} TO {role_name}"),
                            role=role_name,
                            privilege=privilege,
                            resource=resource,
                            policy_id=policy.policy_id,
                            scope="table",
                        )
                    )
        return artifacts

    def _all_data_artifact(self, role_name: str, policy: PolicyRule) -> BackendArtifact:
        predefined = self._WRITE_ALL_ROLE if policy.action == "table.write" else self._READ_ALL_ROLE
        return self._artifact(
            name=f"{role_name}__*__{predefined}",
            statement=f"GRANT {predefined} TO {role_name}",
            role=role_name,
            privilege=predefined,
            resource="*",
            policy_id=policy.policy_id,
            scope="role_membership",
        )

    def _schema_artifacts(
        self,
        role_name: str,
        schema: str,
        privileges: tuple[str, ...],
        policy: PolicyRule,
    ) -> list[BackendArtifact]:
        _validate_sql_identifier(schema, "schema")
        artifacts = [
            self._artifact(
                name=f"{role_name}__{schema}.*__USAGE",
                statement=f"GRANT USAGE ON SCHEMA {schema} TO {role_name}",
                role=role_name,
                privilege="USAGE",
                resource=f"{schema}.*",
                policy_id=policy.policy_id,
                scope="schema_usage",
            )
        ]
        for privilege in privileges:
            _validate_sql_privilege(privilege)
            artifacts.append(
                self._artifact(
                    name=f"{role_name}__{schema}.*__{privilege}",
                    statement=(
                        f"GRANT {privilege} ON ALL TABLES IN SCHEMA {schema} TO {role_name}"
                    ),
                    role=role_name,
                    privilege=privilege,
                    resource=f"{schema}.*",
                    policy_id=policy.policy_id,
                    scope="all_tables",
                )
            )
            artifacts.append(
                self._artifact(
                    name=f"{role_name}__{schema}.*__{privilege}__DEFAULT",
                    statement=(
                        f"ALTER DEFAULT PRIVILEGES IN SCHEMA {schema} "
                        f"GRANT {privilege} ON TABLES TO {role_name}"
                    ),
                    role=role_name,
                    privilege=privilege,
                    resource=f"{schema}.*",
                    policy_id=policy.policy_id,
                    scope="default_privileges",
                )
            )
        return artifacts

    def _artifact(
        self,
        *,
        name: str,
        statement: str,
        role: str,
        privilege: str,
        resource: str,
        policy_id: str,
        scope: str,
    ) -> BackendArtifact:
        return BackendArtifact(
            backend=self.backend_name,
            artifact_type="grant",
            name=name,
            statement=statement,
            managed=True,
            metadata={
                "role": role,
                "privilege": privilege,
                "resource": resource,
                "policy_id": policy_id,
                "scope": scope,
            },
        )

    def read_current_state(
        self,
        context: CompilerContext,
    ) -> list[BackendArtifact]:
        """Read managed grants, schema usage, default privileges, and
        predefined-role memberships from postgres via the backend's
        ``list_policies`` rows. A failed listing propagates so readiness
        reports an observation failure instead of an empty state."""
        if self._backend is None:
            return []

        artifacts: list[BackendArtifact] = []
        for row in self._backend.list_policies():
            grantee = str(row.get("grantee", ""))
            if not grantee or not self._matches_managed(grantee, context):
                continue
            artifacts.append(self._row_artifact(row, grantee))
        return artifacts

    _ROW_SCOPE = {
        "table_grant": "table",
        "schema_usage": "schema_usage",
        "all_tables": "all_tables",
        "default_privileges": "default_privileges",
        "role_membership": "role_membership",
    }

    def _row_artifact(self, row: Any, grantee: str) -> BackendArtifact:
        kind = str(row.get("kind", "table_grant"))
        schema = str(row.get("schema", ""))
        table = str(row.get("table", ""))
        privilege = str(row.get("privilege", ""))
        if kind == "role_membership":
            name = f"{grantee}__*__{privilege}"
            resource = "*"
        elif kind in {"schema_usage", "all_tables", "default_privileges"}:
            suffix = "__DEFAULT" if kind == "default_privileges" else ""
            name = f"{grantee}__{schema}.*__{privilege}{suffix}"
            resource = f"{schema}.*"
        else:
            name = f"{grantee}__{schema}.{table}__{privilege}"
            resource = f"{schema}.{table}" if schema else table
        return BackendArtifact(
            backend=self.backend_name,
            artifact_type="grant",
            name=name,
            statement="",
            managed=True,
            metadata={
                "role": grantee,
                "privilege": privilege,
                "resource": resource,
                "scope": self._ROW_SCOPE.get(kind, "table"),
                "complete": row.get("complete", True),
                "inferred": kind == "all_tables",
            },
        )

    _PREDEFINED_ROLE_PRIVILEGES: dict[str, frozenset[str]] = {
        "pg_read_all_data": frozenset({"SELECT", "USAGE"}),
        "pg_write_all_data": frozenset({"INSERT", "UPDATE", "DELETE", "TRUNCATE"}),
    }

    def verify(
        self,
        rbac: CanonicalRBAC,
        context: CompilerContext,
    ) -> VerifyResult:
        """Verify with coverage semantics: a concrete desired grant is
        satisfied by a broader observed grant (``schema.*`` complete
        coverage, or a predefined ``pg_*_all_data`` membership), and an
        observed grant not covered by any desired one is drift."""
        desired, notes = self.wanted(rbac, context)
        current = [
            artifact
            for artifact in self.read_current_state(context)
            if artifact.metadata.get("complete", True) is not False
        ]

        def covers(have: BackendArtifact, want: BackendArtifact) -> bool:
            meta_h, meta_w = have.metadata, want.metadata
            if meta_h.get("role") != meta_w.get("role"):
                return False
            priv_h, priv_w = str(meta_h.get("privilege")), str(meta_w.get("privilege"))
            covering = self._PREDEFINED_ROLE_PRIVILEGES.get(priv_h, frozenset())
            if priv_h != priv_w and priv_w not in covering:
                return False
            res_h, res_w = str(meta_h.get("resource")), str(meta_w.get("resource"))
            if res_h == res_w and meta_h.get("scope") != meta_w.get("scope"):
                return False
            if res_h == "*":
                return True
            if res_h == res_w:
                return True
            return bool(res_h.endswith(".*") and res_w.startswith(res_h[:-1]))

        missing = [want for want in desired if not any(covers(have, want) for have in current)]
        extra = [
            have
            for have in current
            if not have.metadata.get("inferred") and not any(covers(want, have) for want in desired)
        ]
        return VerifyResult(
            backend=self.backend_name,
            in_sync=not missing and not extra,
            missing=tuple(missing),
            extra=tuple(extra),
            mismatched=(),
            notes=notes,
        )

    def _apply_generic_policy_change(self, change: Any) -> None:
        """Apply a grant through the backend's AccessPolicy channel."""
        if self._backend is None:
            raise RuntimeError("No postgres governance backend registered")
        artifact = change.artifact
        meta = artifact.metadata
        if change.change_type == "create":
            self._backend.apply_policy(
                policy=AccessPolicy(
                    policy_id=artifact.name,
                    principal=str(meta.get("role", "")),
                    table_pattern=str(meta.get("resource", "")),
                    action=str(meta.get("privilege", "SELECT")),
                    effect="ALLOW",
                    columns=None,
                    row_filter=None,
                    data_masking=None,
                )
            )
        elif change.change_type == "delete":
            privilege = str(meta.get("privilege", ""))
            resource = str(meta.get("resource", ""))
            role = str(meta.get("role", ""))
            scope = str(meta.get("scope", "table"))
            self._backend.revoke_policy(policy_id=f"{scope}:{privilege}:{resource}:{role}")


def _normalize_policy_value(value: Any) -> Any:
    """Recursively sort JSON arrays so semantically unordered policy lists
    (Action, Resource, Statement, condition values) compare equal
    regardless of the order a server persists or returns them in."""
    if isinstance(value, dict):
        return {key: _normalize_policy_value(item) for key, item in value.items()}
    if isinstance(value, list):
        return sorted(
            (_normalize_policy_value(item) for item in value),
            key=lambda item: json.dumps(item, sort_keys=True),
        )
    return value


def _documents_equivalent(desired: str, current: str) -> bool:
    """Compare two policy-document strings semantically, falling back to a
    literal compare when either side is not JSON."""
    try:
        desired_doc = json.loads(desired)
        current_doc = json.loads(current)
    except (json.JSONDecodeError, TypeError):
        return desired == current
    return _normalize_policy_value(desired_doc) == _normalize_policy_value(current_doc)


# A table's own folder: its name, which Nessie or Trino may follow with an id. A plain
# `orders*` would open the folder of `orders_archive` too.
_TABLE_FOLDERS = (
    "/*",
    f"_{'-'.join('?' * length for length in (8, 4, 4, 4, 12))}/*",
    f"-{'?' * 32}/*",
)
_BUCKET_RE = re.compile(r"^[a-zA-Z0-9][a-zA-Z0-9._-]*$")


def _table_folders(resource: str, roots: tuple[str, ...]) -> dict[str, list[str]]:
    """The objects of the tables that ``resource`` names, as patterns for each bucket.

    Raises ValueError when the pattern would also open another store's tables: Delta's are
    in ``warehouse/delta``, which is where Iceberg would put a schema called ``delta``.
    """
    schema = resource.split(".")[0]
    name = resource.replace(".", "/")
    ends = ("*",) if "*" in resource else _TABLE_FOLDERS
    found: dict[str, list[str]] = {}
    for root in roots:
        for other in roots:
            if resource == "*" or not other.startswith(f"{root}/"):
                continue
            inside = other.removeprefix(f"{root}/").split("/")[0]
            if fnmatchcase(inside, schema):
                raise ValueError(
                    f"A rule for {resource} would also open the tables in {other}, because "
                    f"{root} keeps a schema called {inside} in the same folder. Name the "
                    f"schemas of the rule in full, and call none of them {inside}."
                )
        url = urlsplit(root)
        under = f"{url.path.strip('/')}/{name.replace('*', '')}".lstrip("/")
        found.setdefault(url.netloc, []).extend(f"{under}{end}" for end in ends)
    return found


class MinioCompiler(GovernanceCompiler):
    """Compiler for MinIO managed IAM policy documents.

    Each (role, action, resource-pattern) triple compiles to one named
    policy document listing S3 actions on the mapped object prefixes; the
    backend attaches the document to the MinIO group named for the role.
    The action is part of the artifact name so read and write grants on
    the same resource do not collide.
    """

    MINIO_POLICY_PAIRS = frozenset(
        {
            ("object.read", "object"),
            ("object.write", "object"),
            ("table.read", "table"),
            ("table.query", "table"),
            ("table.write", "table"),
        }
    )

    READ_ACTIONS = ("s3:GetObject", "s3:GetObjectVersion", "s3:ListBucket")
    WRITE_ACTIONS = READ_ACTIONS + (
        "s3:PutObject",
        "s3:DeleteObject",
        "s3:AbortMultipartUpload",
    )

    ACTION_MAPPING: dict[str, tuple[str, ...]] = {
        "object.read": READ_ACTIONS,
        "table.read": READ_ACTIONS,
        "table.query": READ_ACTIONS,
        "object.write": WRITE_ACTIONS,
        "table.write": WRITE_ACTIONS,
    }

    @property
    def backend_name(self) -> str:
        """Return the minio backend identifier."""
        return "minio"

    def supports_action(self, action: str) -> bool:
        """Return True when the action has a MinIO policy mapping."""
        return action in self.ACTION_MAPPING

    def policy_applicability(self, action: str, resource_type: str) -> str:
        """Return whether a policy is minio-backed, surface-only, or invalid."""
        pair = (action, resource_type)
        if pair in self.MINIO_POLICY_PAIRS:
            return "minio"
        if pair in KNOWN_POLICY_PAIRS:
            return "surface"
        return "unsupported"

    def _objects(self, policy: PolicyRule, context: CompilerContext) -> dict[str, list[str]]:
        """The objects that a rule is about, as patterns for each bucket."""
        if policy.resource_type == "table":
            found = _table_folders(policy.resource_id_pattern, context.table_roots)
        else:
            bucket, _, prefix = policy.resource_id_pattern.partition("/")
            found = {bucket: [f"{prefix.rstrip('*')}*"]}
        for bucket in found:
            if not _BUCKET_RE.match(bucket):
                raise ValueError(f"Unsafe bucket: {bucket!r}")
        return found

    def compile(
        self,
        rbac: CanonicalRBAC,
        context: CompilerContext,
    ) -> list[BackendArtifact]:
        """Compile canonical RBAC into MinIO policy documents."""
        artifacts: list[BackendArtifact] = []
        for policy in rbac.policies.policies:
            applicability = self.applicability_of(policy)
            if applicability == "surface":
                continue
            if applicability == "unsupported":
                raise ValueError(
                    f"minio cannot compile policy {policy.policy_id!r} for "
                    f"{policy.action}/{policy.resource_type}"
                )
            self._ensure_supported_policy_effect(policy)

            actions = self.ACTION_MAPPING[policy.action]
            document = self._policy_document(self._objects(policy, context), actions)
            for role_name in policy.principal_roles:
                _validate_sql_identifier(role_name, "role_name")
                name = (
                    f"phlo_{role_name}__{_slug(policy.resource_id_pattern)}__{_slug(policy.action)}"
                )
                artifacts.append(
                    BackendArtifact(
                        backend=self.backend_name,
                        artifact_type="policy_doc",
                        name=name,
                        statement=json.dumps(document, sort_keys=True),
                        managed=True,
                        metadata={
                            "role": role_name,
                            "policy_name": name,
                            "resource": policy.resource_id_pattern,
                            "actions": list(actions),
                            "policy_id": policy.policy_id,
                        },
                    )
                )
        return artifacts

    def _policy_document(
        self, objects: dict[str, list[str]], actions: tuple[str, ...]
    ) -> dict[str, Any]:
        """The document that allows ``actions`` on the objects that the patterns match."""
        statements: list[dict[str, Any]] = []
        for bucket, patterns in objects.items():
            listing: dict[str, Any] = {
                "Effect": "Allow",
                "Action": ["s3:ListBucket"],
                "Resource": [f"arn:aws:s3:::{bucket}"],
            }
            if patterns != ["*"]:
                listing["Condition"] = {"StringLike": {"s3:prefix": patterns}}
            statements.append(listing)
        statements.append(
            {
                "Effect": "Allow",
                "Action": sorted(action for action in actions if action != "s3:ListBucket"),
                "Resource": [
                    f"arn:aws:s3:::{bucket}/{pattern}"
                    for bucket, patterns in objects.items()
                    for pattern in patterns
                ],
            }
        )
        return {"Version": "2012-10-17", "Statement": statements}

    def read_current_state(
        self,
        context: CompilerContext,
    ) -> list[BackendArtifact]:
        """Read managed MinIO policy documents via the backend's
        ``list_policies`` rows. A failed listing propagates so readiness
        reports an observation failure instead of an empty state."""
        if self._backend is None:
            return []
        artifacts: list[BackendArtifact] = []
        for row in self._backend.list_policies():
            name = str(row.get("policy_name", ""))
            if not name or not self._matches_managed(name, context):
                continue
            artifacts.append(
                BackendArtifact(
                    backend=self.backend_name,
                    artifact_type="policy_doc",
                    name=name,
                    statement=str(row.get("document", "")),
                    managed=True,
                    metadata={
                        "policy_name": name,
                        "role": str(row.get("role", "")),
                    },
                )
            )
        return artifacts

    def _artifact_equivalent(
        self,
        desired: BackendArtifact,
        current: BackendArtifact,
    ) -> bool:
        """A MinIO document is equivalent only when its content matches
        and it is attached to the group named for the canonical role —
        a detached or wrong-group document is drift, not state. MinIO
        does not preserve Action list order, so both documents are
        normalized before comparing."""
        return _documents_equivalent(desired.statement, current.statement) and str(
            desired.metadata.get("role", "")
        ) == str(current.metadata.get("role", ""))

    def plan(
        self,
        rbac: CanonicalRBAC,
        context: CompilerContext,
    ) -> SyncPlan:
        return _plan_content_aware(self, rbac, context)

    def verify(
        self,
        rbac: CanonicalRBAC,
        context: CompilerContext,
    ) -> VerifyResult:
        return _verify_content_aware(self, rbac, context)

    def _apply_generic_policy_change(self, change: Any) -> None:
        """Apply or detach a managed policy document via the backend."""
        if self._backend is None:
            raise RuntimeError("No minio governance backend registered")
        artifact = change.artifact
        if change.change_type == "create":
            self._backend.apply_policy(
                policy=AccessPolicy(
                    policy_id=artifact.name,
                    principal=str(artifact.metadata.get("role", "")),
                    table_pattern=artifact.statement,
                    action="policy_doc",
                    effect="ALLOW",
                    columns=None,
                    row_filter=None,
                    data_masking=None,
                )
            )
        elif change.change_type == "delete":
            self._backend.revoke_policy(policy_id=artifact.name)


class NessieCompiler(GovernanceCompiler):
    """Compiler for Nessie authorization rules.

    Nessie authorization is static Quarkus configuration, so artifacts are
    ``nessie.server.authorization.rules.<name>=<expression>`` lines; the
    governance backend owns rendering them into the project's managed rules
    file that the generated stack mounts for Nessie to read at startup.
    """

    NESSIE_POLICY_PAIRS = frozenset(
        {
            ("catalog.read", "catalog"),
            ("catalog.manage", "catalog"),
            ("table.read", "table"),
            ("table.query", "table"),
            ("table.write", "table"),
            ("table.publish", "table"),
        }
    )

    ACTION_OPS: dict[str, tuple[str, ...]] = {
        "catalog.read": ("VIEW_REFERENCE", "READ_ENTITY_VALUE", "READ_LOG"),
        "catalog.manage": (
            "VIEW_REFERENCE",
            "CREATE_REFERENCE",
            "UPDATE_REFERENCE",
            "DELETE_REFERENCE",
            "ASSIGN_REFERENCE",
            "READ_ENTITY_VALUE",
            "READ_LOG",
        ),
        "table.read": ("VIEW_REFERENCE", "READ_ENTITY_VALUE"),
        "table.query": ("VIEW_REFERENCE", "READ_ENTITY_VALUE"),
        "table.write": ("UPDATE_ENTITY_VALUE",),
        "table.publish": ("UPDATE_REFERENCE",),
    }

    @property
    def backend_name(self) -> str:
        """Return the nessie backend identifier."""
        return "nessie"

    def supports_action(self, action: str) -> bool:
        """Return True when the action has a Nessie rule mapping."""
        return action in self.ACTION_OPS

    def policy_applicability(self, action: str, resource_type: str) -> str:
        """Return whether a policy is nessie-backed, surface-only, or invalid."""
        pair = (action, resource_type)
        if pair in self.NESSIE_POLICY_PAIRS:
            return "nessie"
        if pair in KNOWN_POLICY_PAIRS:
            return "surface"
        return "unsupported"

    def compile(
        self,
        rbac: CanonicalRBAC,
        context: CompilerContext,
    ) -> list[BackendArtifact]:
        """Compile canonical RBAC into Nessie rule artifacts."""
        artifacts: list[BackendArtifact] = []
        for policy in rbac.policies.policies:
            applicability = self.applicability_of(policy)
            if applicability == "surface":
                continue
            if applicability == "unsupported":
                raise ValueError(
                    f"nessie cannot compile policy {policy.policy_id!r} for "
                    f"{policy.action}/{policy.resource_type}"
                )
            self._ensure_supported_policy_effect(policy)

            ops = self.ACTION_OPS[policy.action]
            for role_name in policy.principal_roles:
                _validate_sql_identifier(role_name, "role_name")
                expression = self._rule_expression(role_name, ops, policy)
                name = (
                    f"phlo_{role_name}__{_slug(policy.action)}__{_slug(policy.resource_id_pattern)}"
                )
                artifacts.append(
                    BackendArtifact(
                        backend=self.backend_name,
                        artifact_type="authz_rule",
                        name=name,
                        statement=f"nessie.server.authorization.rules.{name}={expression}",
                        managed=True,
                        metadata={
                            "role": role_name,
                            "rule_name": name,
                            "expression": expression,
                            "ops": list(ops),
                            "resource": policy.resource_id_pattern,
                            "policy_id": policy.policy_id,
                        },
                    )
                )
        return artifacts

    def _rule_expression(
        self,
        role_name: str,
        ops: tuple[str, ...],
        policy: PolicyRule,
    ) -> str:
        ops_clause = "op in [" + ",".join(f"'{op}'" for op in ops) + "]"
        clauses = [ops_clause, f"role=='{role_name}'"]
        if policy.resource_type == "table":
            resource = policy.resource_id_pattern
            _validate_sql_resource_pattern(resource, "resource_id")
            # CEL matches() is a partial (unanchored) match; anchor so a scoped
            # pattern cannot authorize paths that merely contain it.
            path = "^" + re.escape(resource).replace(r"\*", ".*") + "$"
            clauses.append(f"path.matches('{path}')")
        return " && ".join(clauses)

    def read_current_state(
        self,
        context: CompilerContext,
    ) -> list[BackendArtifact]:
        """Read managed Nessie rules via the backend's ``list_policies``
        rows. A failed listing propagates so readiness reports an
        observation failure instead of an empty state."""
        if self._backend is None:
            return []
        artifacts: list[BackendArtifact] = []
        for row in self._backend.list_policies():
            name = str(row.get("policy_id", ""))
            if not name or not self._matches_managed(name, context):
                continue
            expression = str(row.get("rule", ""))
            artifacts.append(
                BackendArtifact(
                    backend=self.backend_name,
                    artifact_type="authz_rule",
                    name=name,
                    statement=f"nessie.server.authorization.rules.{name}={expression}",
                    managed=True,
                    metadata={"rule_name": name, "expression": expression},
                )
            )
        return artifacts

    def plan(
        self,
        rbac: CanonicalRBAC,
        context: CompilerContext,
    ) -> SyncPlan:
        return _plan_content_aware(self, rbac, context)

    def verify(
        self,
        rbac: CanonicalRBAC,
        context: CompilerContext,
    ) -> VerifyResult:
        return _verify_content_aware(self, rbac, context)

    def _apply_generic_policy_change(self, change: Any) -> None:
        """Write or remove one managed rule via the backend."""
        if self._backend is None:
            raise RuntimeError("No nessie governance backend registered")
        artifact = change.artifact
        if change.change_type == "create":
            self._backend.apply_policy(
                policy=AccessPolicy(
                    policy_id=artifact.name,
                    principal=str(artifact.metadata.get("role", "")),
                    table_pattern=str(artifact.metadata.get("expression", "")),
                    action="authz_rule",
                    effect="ALLOW",
                    columns=None,
                    row_filter=None,
                    data_masking=None,
                )
            )
        elif change.change_type == "delete":
            self._backend.revoke_policy(policy_id=artifact.name)


class TrinoCompiler(GovernanceCompiler):
    """Says why Trino gets no rules: it takes no grants on the tables that phlo makes.

    Of its connectors only Hive takes them, and phlo keeps its tables in Iceberg and Delta.
    """

    @property
    def backend_name(self) -> str:
        """Return the Trino backend identifier."""
        return "trino"

    def supports_action(self, action: str) -> bool:
        """Return False: no action becomes a grant."""
        return False

    def takes_no_rules(self) -> str:
        """Name what limits people in Trino instead."""
        return (
            "Trino takes no grants for Iceberg and Delta tables. Where people sign in to it, phlo "
            "gives it these rules in a file of its own. Without that, only Observatory and the "
            "API apply them."
        )

    def compile(self, rbac: CanonicalRBAC, context: CompilerContext) -> list[BackendArtifact]:
        """Return nothing to write."""
        return []

    def read_current_state(self, context: CompilerContext) -> list[BackendArtifact]:
        """Return nothing: phlo keeps no rules there."""
        return []


# What Observatory, the API and the command line check themselves.
SURFACE_ONLY_POLICY_PAIRS = frozenset(
    {
        ("table.query", "project"),
        ("table.write", "table"),
        ("table.publish", "table"),
        ("asset.read", "asset"),
        ("asset.execute", "asset"),
        ("asset.manage", "asset"),
        ("service.read", "service"),
        ("service.manage", "service"),
        ("admin.read", "admin"),
        ("admin.manage", "admin"),
        ("admin.manage", "package"),
        ("admin.manage", "host"),
        ("admin.manage", "member"),
        ("admin.manage", "service_account"),
        ("secrets.write", "secrets"),
        ("source_code.change", "source_code"),
        ("settings.read", "settings"),
        ("settings.manage", "settings"),
        ("object.write", "object"),
        ("object.write", "project"),
        ("catalog.read", "catalog"),
        ("catalog.manage", "catalog"),
        ("data_catalog.read", "data_catalog"),
        ("data_catalog.edit", "data_catalog"),
        ("platform_metadata.read", "platform_metadata"),
        ("observability.read", "observability"),
        ("maintenance.read", "maintenance"),
        ("run.read", "run"),
        ("run.execute", "run"),
        ("run.manage", "run"),
        ("run.manage", "service"),
        ("audit.read", "audit"),
    }
)

KNOWN_POLICY_PAIRS = (
    SURFACE_ONLY_POLICY_PAIRS
    | set(PostgresCompiler.POSTGRES_POLICY_PAIRS)
    | set(MinioCompiler.MINIO_POLICY_PAIRS)
    | set(NessieCompiler.NESSIE_POLICY_PAIRS)
)
