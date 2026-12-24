"""Engine-agnostic data access policies: column masks and row filters.

``phlo.yaml`` declares them under the top-level ``access_policies`` key, per
table, scoped to users. Nothing here names a query engine. Whichever installed
component declares the ``access_policy_enforcer`` capability turns the policies
into its own configuration; when none is installed, a configured policy is an
error derived from that capability lookup, never silently ignored.
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Literal, Protocol

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator, model_validator

KEY = "access_policies"
CAPABILITY = "access_policy_enforcer"

_USER = re.compile(r"[A-Za-z0-9][A-Za-z0-9._@-]*")
_IDENTIFIER = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")


def _identifier(value: str, what: str) -> str:
    if not _IDENTIFIER.fullmatch(value):
        raise ValueError(
            f"{value!r} is not a plain {what}; use letters, digits and underscores, "
            "starting with a letter or underscore"
        )
    return value


class TableAccessPolicy(BaseModel):
    """Masks and a row filter for one table, and who they apply to."""

    model_config = ConfigDict(extra="forbid", strict=True)

    table: str = Field(description="schema.table the policy protects.")
    catalog: str | None = Field(
        default=None,
        description="Engine catalog; unset covers every catalog the table is reachable in.",
    )
    users: list[str] | None = Field(
        default=None, min_length=1, description="Users the masks and filter apply to."
    )
    except_users: list[str] | None = Field(
        default=None,
        min_length=1,
        description="Everyone except these users gets the masks and filter.",
    )
    column_masks: dict[str, str] = Field(
        default_factory=dict, description="Column name to the SQL expression shown instead."
    )
    row_filter: str | None = Field(
        default=None, description="SQL predicate; restricted users only see matching rows."
    )

    @field_validator("table")
    @classmethod
    def _table(cls, value: str) -> str:
        parts = value.split(".")
        if len(parts) != 2:
            raise ValueError(f"{value!r} must be schema.table (use catalog: for the catalog)")
        for part in parts:
            _identifier(part, "schema or table name")
        return value

    @field_validator("catalog")
    @classmethod
    def _catalog(cls, value: str | None) -> str | None:
        return None if value is None else _identifier(value, "catalog name")

    @field_validator("users", "except_users")
    @classmethod
    def _plain_users(cls, value: list[str] | None) -> list[str] | None:
        for user in value or []:
            if not isinstance(user, str) or not _USER.fullmatch(user):
                raise ValueError(f"{user!r} is not a plain user name")
        return value

    @field_validator("column_masks")
    @classmethod
    def _masks(cls, value: dict[str, str]) -> dict[str, str]:
        for column, expression in value.items():
            _identifier(column, "column name")
            if not expression.strip():
                raise ValueError(f"the mask for {column} must not be empty")
        return value

    @field_validator("row_filter")
    @classmethod
    def _filter(cls, value: str | None) -> str | None:
        if value is not None and not value.strip():
            raise ValueError("row_filter must not be empty")
        return value

    @model_validator(mode="after")
    def _complete(self) -> TableAccessPolicy:
        if (self.users is None) == (self.except_users is None):
            raise ValueError("set exactly one of users (restrict these) or except_users")
        if not self.column_masks and self.row_filter is None:
            raise ValueError("set column_masks and/or row_filter")
        return self

    @property
    def schema_name(self) -> str:
        return self.table.split(".")[0]

    @property
    def table_name(self) -> str:
        return self.table.split(".")[1]


class TableAllowList(BaseModel):
    """The only tables some users may read: everything else is denied to them.

    Without it a user reads every table no entry restricts, so a table added
    later is readable by default. A user an allow-list names reads only the
    tables the allow-lists naming them list (``schema.table`` or
    ``schema.*``); masks and row filters for those tables still apply. An
    empty ``tables`` list holds its users at no table access while keeping
    their identities, which is how to revoke a user's last table.
    """

    model_config = ConfigDict(extra="forbid", strict=True)

    users: list[str] = Field(min_length=1, description="Users limited to these tables.")
    tables: list[str] = Field(
        description=(
            "schema.table or schema.* entries those users may read; [] lets them read none."
        )
    )
    catalog: str | None = Field(
        default=None,
        description="Engine catalog; unset allows the tables in every catalog they are in.",
    )

    @field_validator("users")
    @classmethod
    def _plain_users(cls, value: list[str]) -> list[str]:
        for user in value:
            if not _USER.fullmatch(user):
                raise ValueError(f"{user!r} is not a plain user name")
        return value

    @field_validator("tables")
    @classmethod
    def _tables(cls, value: list[str]) -> list[str]:
        for table in value:
            parts = table.split(".")
            if len(parts) != 2:
                raise ValueError(f"{table!r} must be schema.table or schema.*")
            _identifier(parts[0], "schema name")
            if parts[1] != "*":
                _identifier(parts[1], "table name")
        return value

    @field_validator("catalog")
    @classmethod
    def _catalog(cls, value: str | None) -> str | None:
        return None if value is None else _identifier(value, "catalog name")


class AccessPolicies(BaseModel):
    """The validated ``access_policies`` list: per-table policies and allow-lists."""

    model_config = ConfigDict(extra="forbid", strict=True)

    tables: list[TableAccessPolicy] = Field(default_factory=list)
    allow_lists: list[TableAllowList] = Field(default_factory=list)

    def allowed_tables(self, user: str) -> list[tuple[str | None, str, str]] | None:
        """``(catalog, schema, table)`` entries ``user`` may read, ``None`` when unlimited.

        ``table`` is ``*`` for a whole schema.
        """
        named = [entry for entry in self.allow_lists if user in entry.users]
        if not named:
            return None
        allowed: list[tuple[str | None, str, str]] = []
        for entry in named:
            for table in entry.tables:
                schema, name = table.split(".")
                item = (entry.catalog, schema, name)
                if item not in allowed:
                    allowed.append(item)
        return allowed

    def select_for_everyone(self, table: str, columns: Sequence[str]) -> str:
        """SQL reading ``columns`` of ``table`` as a restricted user sees them.

        For data leaving the stack (an export, a delivery), whose readers are
        nobody phlo knows: every mask and the row filter of the table's policy
        apply, whichever users the policy names. Masks are SQL of the selected
        query engine, so run the statement there.
        """
        parts = _relation_parts(table)
        catalog = parts[0] if len(parts) == 3 else None
        return select_for_everyone(
            policy_for_table(self, parts[-2], parts[-1], catalog), table, columns
        )

    def may_read(self, user: str, schema: str, table: str, catalog: str | None = None) -> bool:
        """Whether the allow-lists let ``user`` read ``schema.table``; unlisted users may."""
        allowed = self.allowed_tables(user)
        if allowed is None:
            return True
        return any(
            entry_schema.lower() == schema.lower()
            and entry_table.lower() in ("*", table.lower())
            and (
                entry_catalog is None or catalog is None or entry_catalog.lower() == catalog.lower()
            )
            for entry_catalog, entry_schema, entry_table in allowed
        )

    @property
    def allow_listed_users(self) -> list[str]:
        """Users limited to allow-listed tables, in first-mention order."""
        return list(dict.fromkeys(user for entry in self.allow_lists for user in entry.users))

    def check_overlaps(self) -> None:
        """Reject entries for one table that could match the same user.

        Engines apply the first matching rule only, so a user matched by two
        entries would silently skip the second one's mask.
        """
        for index, entry in enumerate(self.tables):
            for earlier_index, earlier in enumerate(self.tables[:index]):
                if entry.table.lower() != earlier.table.lower():
                    continue
                if (
                    entry.catalog is not None
                    and earlier.catalog is not None
                    and entry.catalog.lower() != earlier.catalog.lower()
                ):
                    continue
                if entry.except_users is not None or earlier.except_users is not None:
                    raise ValueError(
                        f"{index}: {entry.table} is already covered by entry {earlier_index}; "
                        "an except_users entry cannot share a table with another entry"
                    )
                shared = sorted(set(entry.users or []) & set(earlier.users or []))
                if shared:
                    raise ValueError(
                        f"{index}: user {shared[0]!r} is already restricted on "
                        f"{entry.table} by entry {earlier_index}; combine the entries"
                    )


def unlisted_query_readers(
    project_config: Mapping[str, Any], policies: AccessPolicies | None
) -> list[str]:
    """Read users and people in ``query_auth`` that no allow-list names, while one exists.

    Such a user is limited only by the read group, so they read every table no
    table policy restricts. That is right for a user who was never limited, but
    it is also what removing a user's last allow-list entry leaves behind, so
    revoking that last table would widen their access instead of ending it.
    """
    if policies is None or not policies.allow_lists:
        return []
    block = project_config.get("query_auth")
    if not isinstance(block, Mapping) or block.get("enabled") is not True:
        return []
    provider = block.get("identity_provider")
    people = provider.get("people") if isinstance(provider, Mapping) else None
    entries = [*(block.get("users") or []), *(people or [])]
    listed = set(policies.allow_listed_users)
    names = [
        str(entry["user"])
        for entry in entries
        if isinstance(entry, Mapping) and entry.get("access") == "read" and "user" in entry
    ]
    return [name for name in dict.fromkeys(names) if name not in listed]


def _relation_parts(table: str) -> list[str]:
    parts = table.split(".")
    if len(parts) not in (2, 3):
        raise ValueError(f"{table!r} must be schema.table or catalog.schema.table")
    for part in parts:
        _identifier(part, "catalog, schema or table name")
    return parts


def select_for_everyone(
    policy: TableAccessPolicy | None, table: str, columns: Sequence[str]
) -> str:
    """``SELECT columns FROM table`` with ``policy``'s masks and row filter applied."""
    if isinstance(columns, str) or not columns:
        raise ValueError("name the columns to read, as a list")
    source = ".".join(f'"{part}"' for part in _relation_parts(table))
    masks = {} if policy is None else {k.lower(): v for k, v in policy.column_masks.items()}
    selected = []
    for column in columns:
        quoted = f'"{_identifier(column, "column name")}"'
        mask = masks.get(column.lower())
        selected.append(f"{mask} AS {quoted}" if mask is not None else quoted)
    where = "" if policy is None or policy.row_filter is None else f" WHERE {policy.row_filter}"
    return f"SELECT {', '.join(selected)} FROM {source}{where}"


def with_tables(message: str, project_config: Mapping[str, Any]) -> str:
    """Name the table behind each entry's number, since entries can be in several files."""
    entries = project_config.get(KEY)

    def named(match: re.Match[str]) -> str:
        index = int(match[1])
        entry = entries[index] if isinstance(entries, list) and index < len(entries) else None
        table = entry.get("table") if isinstance(entry, Mapping) else None
        return f"{match[0]} ({table})" if isinstance(table, str) else match[0]

    return re.sub(rf"{KEY}\.(\d+)(?:\.\w+)*", named, message)


def parse_access_policies(project_config: Mapping[str, Any]) -> AccessPolicies | None:
    """Return the validated policies, ``None`` when ``phlo.yaml`` has none.

    Raises ``ValueError`` naming the offending ``access_policies`` key.
    """
    raw = project_config.get(KEY)
    if raw is None:
        return None
    if not isinstance(raw, list) or not raw:
        raise ValueError(
            f"{KEY}: must be a list of tables, for example "
            "[{table: sales.customers, users: [analyst], column_masks: {email: \"'***'\"}}]"
        )
    # An entry with a ``tables`` list is an allow-list; any other is a table policy.
    kinds = [
        "allow_lists" if isinstance(item, Mapping) and "tables" in item else "tables"
        for item in raw
    ]
    positions = {kind: [i for i, k in enumerate(kinds) if k == kind] for kind in set(kinds)}
    split = {kind: [raw[i] for i in indexes] for kind, indexes in positions.items()}

    def where(loc: tuple[Any, ...]) -> str:
        # Name the entry by its position among all, not in the split lists.
        if len(loc) >= 2 and loc[0] in positions and isinstance(loc[1], int):
            return ".".join(str(part) for part in (positions[loc[0]][loc[1]], *loc[2:]))
        return ".".join(str(part) for part in loc[1:])

    try:
        policies = AccessPolicies.model_validate(split)
        policies.check_overlaps()
    except ValidationError as exc:
        details = "; ".join(
            f"{KEY}.{where(tuple(error['loc']))}: {error['msg'].removeprefix('Value error, ')}"
            for error in exc.errors()
        )
        raise ValueError(with_tables(details, project_config)) from None
    except ValueError as exc:
        index, _, rest = str(exc).partition(":")
        if index.isdigit():
            message = f"{KEY}.{positions['tables'][int(index)]}:{rest}"
            raise ValueError(with_tables(message, project_config)) from None
        raise ValueError(f"{KEY}.{exc}") from None
    return policies


def policy_for_table(
    policies: AccessPolicies | None, schema: str, table: str, catalog: str | None = None
) -> TableAccessPolicy | None:
    """Return the entry protecting ``schema.table`` (case-insensitive), if any.

    An entry scoped to a catalog applies only when ``catalog`` is that catalog
    or unknown (``None``), so an unknown catalog errs toward the policy.
    """
    for entry in policies.tables if policies is not None else ():
        if (
            entry.catalog is not None
            and catalog is not None
            and entry.catalog.lower() != catalog.lower()
        ):
            continue
        if (
            entry.schema_name.lower() == schema.lower()
            and entry.table_name.lower() == table.lower()
        ):
            return entry
    return None


AppliesTo = Literal["listed_users", "everyone", "nobody"]


@dataclass(frozen=True, slots=True)
class AccessPolicySurface:
    """Where one enforcer applies the policies, and to whom.

    ``listed_users``: the masks and filter apply to the users an entry names
    (``users``, or everyone but ``except_users``), because the engine knows who
    is querying. ``everyone``: every reader gets them, because the surface runs
    as a service identity rather than as the person (a preview server, an
    in-process engine with no users). ``nobody``: the engine serves raw data
    there (pipelines, an operator's own CLI), declared so the gap is visible.

    ``in_observatory`` marks the surface that people read tables through in
    Observatory, so that it can say what is hidden from whoever is looking.
    """

    name: str
    description: str
    applies_to: AppliesTo
    in_observatory: bool = False

    def __post_init__(self) -> None:
        if self.applies_to not in ("listed_users", "everyone", "nobody"):
            raise ValueError(
                f"access policy surface {self.name!r}: applies_to must be "
                f"'listed_users', 'everyone' or 'nobody', not {self.applies_to!r}"
            )


def is_restricted(entry: TableAccessPolicy, user: str, applies_to: AppliesTo) -> bool:
    """Whether ``user`` gets ``entry``'s masks and filter on a surface.

    User names compare exactly, as the engines match them.
    """
    if applies_to == "everyone":
        return True
    if applies_to == "nobody":
        return False
    if entry.users is not None:
        return user in entry.users
    return user not in (entry.except_users or [])


class AccessPolicyEnforcer(Protocol):
    """Provider-owned enforcement of access policies by one engine.

    ``validate`` checks what only the engine can (such as its SQL dialect) and
    raises ``ValueError`` naming the ``access_policies`` key. The engine renders
    the policies into its own configuration through its service-file hook.
    """

    def validate(self, policies: AccessPolicies) -> None: ...
