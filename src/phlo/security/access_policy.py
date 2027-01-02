"""Engine-agnostic data access policies: column masks and row filters.

The project's settings declare them under the top-level ``access_policies`` key, per
table, for some users or roles. Nothing here names a query engine. Whichever installed
component declares the ``access_policy_enforcer`` capability turns the policies
into its own configuration; when none is installed, a configured policy is an
error derived from that capability lookup, never silently ignored.
"""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from functools import reduce
from typing import Any, Literal, Protocol, Self, get_args, runtime_checkable

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    PrivateAttr,
    ValidationError,
    field_validator,
    model_validator,
)

from phlo.security.reader import Reader

KEY = "access_policies"
CAPABILITY = "access_policy_enforcer"

_USER = re.compile(r"[A-Za-z0-9][A-Za-z0-9._@-]*")
_IDENTIFIER = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
# An engine that tells readers apart by rules of its own needs one for each
# combination of these, so there cannot be many for one table.
MAX_FOR_ROLES = 4


_LABEL = re.compile(r"[a-z][a-z0-9_-]{0,63}")
# An empty value of the column's own type, which every engine asks of what is shown instead.
_EMPTIED = re.compile(r'CASE WHEN FALSE THEN "(?:[^"]|"")+" END')


def label_name(value: str) -> str:
    """``value`` as the name of a label. Raises ``ValueError`` when it cannot be one."""
    if not isinstance(value, str) or not _LABEL.fullmatch(value):
        raise ValueError(
            f"{value!r} is not the name of a label; use small letters, digits, _ and -, "
            "and begin with a letter"
        )
    return value


def emptied(column: str) -> str:
    """SQL that shows nothing in place of ``column``, whatever its type is."""
    return f"CASE WHEN FALSE THEN {_quoted(column)} END"


def is_emptied(mask: str) -> bool:
    """Whether ``mask`` is one of :func:`emptied`, to say so in words."""
    return _EMPTIED.fullmatch(mask) is not None


def _quoted(name: str) -> str:
    return '"' + name.replace('"', '""') + '"'


def _identifier(value: str, what: str) -> str:
    if not _IDENTIFIER.fullmatch(value):
        raise ValueError(
            f"{value!r} is not a plain {what}; use letters, digits and underscores, "
            "starting with a letter or underscore"
        )
    return value


class _ForSome(BaseModel):
    """Whom a rule hides something from: some users and roles, or everyone but them."""

    model_config = ConfigDict(extra="forbid", strict=True)

    users: list[str] | None = Field(
        default=None, min_length=1, description="Users the masks and filter apply to."
    )
    except_users: list[str] | None = Field(
        default=None,
        min_length=1,
        description="Everyone except these users gets the masks and filter.",
    )
    roles: list[str] | None = Field(
        default=None,
        min_length=1,
        description="Roles from access/roles.yaml whose holders get the masks and filter.",
    )
    except_roles: list[str] | None = Field(
        default=None,
        min_length=1,
        description="Everyone except those who work in one of these roles gets them.",
    )

    @field_validator("users", "except_users")
    @classmethod
    def _plain_users(cls, value: list[str] | None) -> list[str] | None:
        for user in value or []:
            if not isinstance(user, str) or not _USER.fullmatch(user):
                raise ValueError(f"{user!r} is not a plain user name")
        return value

    @field_validator("roles", "except_roles")
    @classmethod
    def _plain_roles(cls, value: list[str] | None) -> list[str] | None:
        for role in value or []:
            if not role.strip() or not role.isprintable():
                raise ValueError(f"{role!r} is not the name of a role")
        return value

    @model_validator(mode="after")
    def _listed_or_excepted(self) -> Self:
        listed = self.users is not None or self.roles is not None
        excepted = self.except_users is not None or self.except_roles is not None
        if listed == excepted:
            raise ValueError(
                "set either users and roles (restrict these) or except_users and except_roles"
            )
        return self

    @property
    def by_role(self) -> bool:
        """Whether a role decides who is restricted, which only phlo knows."""
        return self.roles is not None or self.except_roles is not None

    def restricts(self, reader: Reader | None) -> bool:
        """Whether the masks and filter apply to ``reader``, as they do to nobody known.

        Having one of ``roles`` is enough, whichever role the reader works in now:
        choosing another cannot show more. ``except_roles`` counts only while the
        reader works in one of them.
        """
        if reader is None:
            return True
        if self.users is not None or self.roles is not None:
            return bool(
                reader.names.intersection(self.users or ())
                or (reader.roles | reader.working_as).intersection(self.roles or ())
            )
        return not (
            reader.names.intersection(self.except_users or ())
            or reader.working_as.intersection(self.except_roles or ())
        )


class LabelAccessPolicy(_ForSome):
    """Hides every column that has one label, and the columns made from those.

    It names a role, since an engine can apply any number of those to one table.
    :mod:`phlo.security.labelled` makes a :class:`TableAccessPolicy` of it for each table.
    """

    label: str = Field(description="The label of the columns that are hidden.")

    @field_validator("label")
    @classmethod
    def _label(cls, value: str) -> str:
        return label_name(value)

    @model_validator(mode="after")
    def _names_a_role(self) -> Self:
        if not self.by_role:
            raise ValueError("a rule about a label names roles; people can be beside them")
        return self


@dataclass(frozen=True, slots=True)
class BecauseOfLabel:
    """Why a label hides a column."""

    label: str
    # The ``schema.table.column`` it was made from, or ``None`` where it has the label itself.
    made_from: str | None = None
    # False for a column that the table only still has from before its model changed.
    expected: bool = True


class TableAccessPolicy(_ForSome):
    """Masks and a row filter for one table, and who they apply to."""

    table: str = Field(description="schema.table the policy protects.")
    catalog: str | None = Field(
        default=None,
        description="Engine catalogue; unset covers every catalogue the table is reachable in.",
    )
    column_masks: dict[str, str] = Field(
        default_factory=dict, description="Column name to the SQL expression shown instead."
    )
    row_filter: str | None = Field(
        default=None, description="SQL predicate; restricted users only see matching rows."
    )
    # The columns that a label hides, by name. Nobody writes these in a file.
    _because: dict[str, BecauseOfLabel] = PrivateAttr(default_factory=dict)

    @classmethod
    def for_label(
        cls, who: LabelAccessPolicy, table: str, because: Mapping[str, BecauseOfLabel]
    ) -> TableAccessPolicy:
        """The entry that hides the columns in ``because`` of ``table`` from ``who``."""
        entry = cls(
            table=table,
            **who.model_dump(exclude={"label"}),
            column_masks={column: emptied(column) for column in because},
        )
        entry._because = dict(because)
        return entry

    @property
    def because(self) -> Mapping[str, BecauseOfLabel]:
        """The columns that a label hides, and not a rule about this table."""
        return self._because

    @field_validator("table")
    @classmethod
    def _table(cls, value: str) -> str:
        parts = value.split(".")
        if len(parts) != 2:
            raise ValueError(f"{value!r} must be schema.table (use catalog: for the catalogue)")
        for part in parts:
            _identifier(part, "schema or table name")
        return value

    @field_validator("catalog")
    @classmethod
    def _catalog(cls, value: str | None) -> str | None:
        return None if value is None else _identifier(value, "catalogue name")

    @field_validator("column_masks")
    @classmethod
    def _masks(cls, value: dict[str, str]) -> dict[str, str]:
        for column, expression in value.items():
            if not column.strip() or not column.isprintable():
                raise ValueError(f"{column!r} is not the name of a column")
            if not expression.strip():
                raise ValueError(f"the mask for {column} must not be empty")
        if len({column.lower() for column in value}) < len(value):
            raise ValueError("the same column has two masks, in capitals and without")
        return value

    @field_validator("row_filter")
    @classmethod
    def _filter(cls, value: str | None) -> str | None:
        if value is not None and not value.strip():
            raise ValueError("row_filter must not be empty")
        return value

    @model_validator(mode="after")
    def _hides_something(self) -> Self:
        if not self.column_masks and self.row_filter is None:
            raise ValueError("set column_masks and/or row_filter")
        return self

    @property
    def key(self) -> str:
        """A short name for this entry as it is now, which changes with it."""
        text = json.dumps(self.model_dump(mode="json"), sort_keys=True)
        return hashlib.sha256(text.encode()).hexdigest()[:12]

    def also(self, other: TableAccessPolicy) -> TableAccessPolicy:
        """Both entries at once: every mask of either, and only rows that both show."""
        filters = [one.row_filter for one in (self, other) if one.row_filter is not None]
        mine = {column.lower() for column in self.column_masks}
        both = self.model_copy(
            update={
                "catalog": self.catalog if self.catalog == other.catalog else None,
                "column_masks": {
                    **self.column_masks,
                    **{k: v for k, v in other.column_masks.items() if k.lower() not in mine},
                },
                "row_filter": " AND ".join(f"({one})" for one in filters)
                if len(filters) > 1
                else next(iter(filters), None),
            }
        )
        both._because = {
            **{k: v for k, v in other.because.items() if k.lower() not in mine},
            **self.because,
        }
        return both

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
        description="Engine catalogue; unset allows the tables in every catalogue they are in.",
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
        return None if value is None else _identifier(value, "catalogue name")


class AccessPolicies(BaseModel):
    """The validated ``access_policies`` list: per-table policies and allow-lists."""

    model_config = ConfigDict(extra="forbid", strict=True)

    tables: list[TableAccessPolicy] = Field(default_factory=list)
    allow_lists: list[TableAllowList] = Field(default_factory=list)
    labels: list[LabelAccessPolicy] = Field(
        default_factory=list,
        description="Rules about labels. What they hide of each table is in ``tables`` too.",
    )

    def allowed_tables(self, user: str) -> list[tuple[str | None, str, str]] | None:
        """``(catalogue, schema, table)`` entries ``user`` may read, ``None`` when unlimited.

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

    def for_reader(self, reader: Reader | None) -> AccessPolicies | None:
        """The policies that apply to ``reader``, or ``None`` when nothing is hidden from them."""
        tables = [entry for entry in self.tables if entry.restricts(reader)]
        if not tables and not self.allow_lists:
            return None
        return self.model_copy(update={"tables": tables})

    def keys_sparing(self, reader: Reader | None) -> list[str]:
        """The entries that do not apply to ``reader``, by :attr:`TableAccessPolicy.key`.

        For an engine whose own rules go by the name of a user: phlo puts these in
        the name. A key that the engine does not know, as after a change that it
        has not read yet, spares nobody.
        """
        return [entry.key for entry in self.tables if not entry.restricts(reader)]

    def select_for_everyone(self, table: str, columns: Sequence[str]) -> str:
        """SQL reading ``columns`` of ``table`` as a restricted user sees them.

        For data leaving the stack (an export, a delivery), whose readers are
        nobody phlo knows: every mask and the row filter of the table's policy
        apply, whichever users the policy names. Masks are SQL of the selected
        query engine, so run the statement there.
        """
        return select_for_everyone(self.about(table), table, columns)

    def about(self, table: str) -> TableAccessPolicy | None:
        """Everything that is hidden of ``schema.table`` or ``catalog.schema.table``."""
        parts = _relation_parts(table)
        catalog = parts[0] if len(parts) == 3 else None
        return policy_for_table(self, parts[-2], parts[-1], catalog)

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

    def closed_to(
        self, reader: Reader | None, schema: str | None, table: str, catalog: str | None = None
    ) -> bool:
        """Whether the allow-lists keep all of ``table`` from ``reader``.

        A reader has to be allowed under each name that an allow-list gives them, and
        nobody known may read nothing. Without a ``schema``, only an entry with the
        name of the table counts: one for a whole schema may be about another schema.
        """
        if not self.allow_lists:
            return False
        if reader is None:
            return True
        if schema is not None:
            return not all(self.may_read(user, schema, table, catalog) for user in reader.names)
        return any(
            all(name.lower() != table.lower() for _, _, name in allowed)
            for user in reader.names
            if (allowed := self.allowed_tables(user)) is not None
        )

    @property
    def allow_listed_users(self) -> list[str]:
        """Users limited to allow-listed tables, in first-mention order."""
        return list(dict.fromkeys(user for entry in self.allow_lists for user in entry.users))

    def check_overlaps(self) -> None:
        """Reject entries for one table that name the same user, or too many by role.

        Two entries about the same users belong together. Entries about roles can
        meet in one person, and then both apply.
        """
        for index, entry in enumerate(self.tables):
            others = [
                (at, one) for at, one in enumerate(self.tables[:index]) if _same_table(entry, one)
            ]
            if entry.by_role:
                if sum(one.by_role for _, one in others) >= MAX_FOR_ROLES:
                    raise ValueError(
                        f"{index}: {entry.table} has more than {MAX_FOR_ROLES} entries about "
                        "roles; combine some"
                    )
                continue
            for earlier_index, earlier in others:
                if earlier.by_role:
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


def _same_table(one: TableAccessPolicy, other: TableAccessPolicy) -> bool:
    return one.table.lower() == other.table.lower() and (
        one.catalog is None or other.catalog is None or one.catalog.lower() == other.catalog.lower()
    )


def unlisted_query_readers(
    project_config: Mapping[str, Any], policies: AccessPolicies | None
) -> list[str]:
    """Read users in ``query_auth`` that no allow-list names, while one exists.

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
    listed = set(policies.allow_listed_users)
    names = [
        str(entry["user"])
        for entry in block.get("users") or []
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
        table = entry.get("table", entry.get("label")) if isinstance(entry, Mapping) else None
        return f"{match[0]} ({table})" if isinstance(table, str) else match[0]

    return re.sub(rf"{KEY}\.(\d+)(?:\.\w+)*", named, message)


def read_access_policies(project_config: Mapping[str, Any]) -> AccessPolicies | None:
    """Return the validated policies as they are written, ``None`` when there are none.

    What the rules about labels hide is not in ``tables`` yet, so nothing may enforce
    these: :func:`phlo.security.labelled.parse_access_policies` is for that.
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
    # An entry with a ``tables`` list is an allow-list, and one with a ``label`` is about
    # every column that has it; any other is a table policy.
    kinds = [_kind(item) for item in raw]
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
            raise ValueError(f"{KEY}.{positions['tables'][int(index)]}:{rest}") from None
        raise ValueError(f"{KEY}.{exc}") from None
    return policies


def _kind(item: object) -> str:
    if isinstance(item, Mapping):
        if "tables" in item:
            return "allow_lists"
        if "label" in item and "table" not in item:
            return "labels"
    return "tables"


def policies_for_table(
    policies: AccessPolicies | None, schema: str, table: str, catalog: str | None = None
) -> list[TableAccessPolicy]:
    """Return every entry about ``schema.table`` (case-insensitive).

    An entry scoped to a catalogue applies only when ``catalog`` is that catalogue
    or unknown (``None``), so an unknown catalogue errs toward the policy.
    """
    return [
        entry
        for entry in (policies.tables if policies is not None else ())
        if entry.schema_name.lower() == schema.lower()
        and entry.table_name.lower() == table.lower()
        and (entry.catalog is None or catalog is None or entry.catalog.lower() == catalog.lower())
    ]


def combined(entries: Iterable[TableAccessPolicy]) -> TableAccessPolicy | None:
    """All of ``entries`` at once, for a reader whom each of them restricts.

    A rule about the table itself says what is shown for a column before a label does.
    """
    found = sorted(entries, key=lambda entry: bool(entry.because))
    return reduce(TableAccessPolicy.also, found) if found else None


def policy_for_table(
    policies: AccessPolicies | None, schema: str, table: str, catalog: str | None = None
) -> TableAccessPolicy | None:
    """Return everything that ``policies`` hide of ``schema.table``, or ``None``.

    Take :meth:`AccessPolicies.for_reader` first for what one person cannot see.
    """
    return combined(policies_for_table(policies, schema, table, catalog))


AppliesTo = Literal["readers", "listed_users", "everyone", "nobody"]


@dataclass(frozen=True, slots=True)
class AccessPolicySurface:
    """Where one enforcer applies the policies, and to whom.

    ``readers``: phlo tells the engine who reads, with their names and roles, so
    each entry applies to whom it is for. ``listed_users``: the masks and filter apply to the users an entry names
    (``users``, or everyone but ``except_users``), because the engine knows who
    is querying. ``everyone``: every reader gets them, because the surface runs
    as a service identity rather than as the person (a preview server, an
    in-process engine with no users). ``nobody``: the engine serves raw data
    there (pipelines, an operator's own CLI), declared so the gap is visible.

    ``in_observatory`` marks the surface that people read tables through in
    Observatory, so that it can say what is hidden from whoever is looking.
    ``gap`` is for where an entry about roles hides nothing, as in an engine that
    cannot tell people from the stack's own services: who still sees everything, and
    what ends that, in words for whoever looks at the table.
    """

    name: str
    description: str
    applies_to: AppliesTo
    in_observatory: bool = False
    gap: str | None = None

    def __post_init__(self) -> None:
        if self.applies_to not in get_args(AppliesTo):
            raise ValueError(
                f"access policy surface {self.name!r}: applies_to must be "
                f"one of {', '.join(get_args(AppliesTo))}, not {self.applies_to!r}"
            )


def is_restricted(entry: TableAccessPolicy, user: str, applies_to: AppliesTo) -> bool:
    """Whether ``user`` gets ``entry``'s masks and filter on a surface.

    User names compare exactly, as the engines match them. An engine does not
    know phlo's roles, so an entry about roles holds for every user it does not spare.
    """
    if applies_to == "everyone":
        return True
    if applies_to == "nobody":
        return False
    if entry.users is not None and not entry.by_role:
        return user in entry.users
    return user not in (entry.except_users or [])


class AccessPolicyEnforcer(Protocol):
    """Provider-owned enforcement of access policies by one engine.

    ``validate`` checks what only the engine can (such as its SQL dialect) and
    raises ``ValueError`` naming the ``access_policies`` key. The engine renders
    the policies into its own configuration through its service-file hook.
    """

    def validate(self, policies: AccessPolicies) -> None: ...


@dataclass(frozen=True, slots=True)
class PolicyChange:
    """What applies a change of policies to services that run."""

    # Files under .phlo that they read again by themselves; None takes one away.
    files: Mapping[str, str | None]
    # Services that begin only when they start again.
    restart: Sequence[str] = ()
    # What someone may not expect of the engine.
    notes: Sequence[str] = ()
    # Seconds after which a service has surely read a file that was written again.
    settles: float = 0.0


@runtime_checkable
class PoliciesWhileRunning(Protocol):
    """An enforcer whose services read the policies from files of their own.

    One without it asks phlo for the policies each time.
    """

    def change_while_running(
        self, before: Mapping[str, Any], after: Mapping[str, Any]
    ) -> PolicyChange:
        """How to go from the project's settings ``before`` to those ``after``."""
        ...
