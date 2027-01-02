"""Trino enforcement of the engine-agnostic ``access_policies`` (column masks, row filters).

Off unless ``phlo.yaml`` has the block; without it nothing is rendered and the
generated Trino configuration is byte-for-byte the bundled one. With it, the
block becomes Trino's built-in file-based access control: an
``access-control.properties`` plus a rules file whose ``tables`` entries carry
the per-column ``mask`` expressions and the row ``filter`` predicate.

The same rules are handed to the read-only ``trino-preview`` server behind
Observatory's Query page and notebook SQL cells. phlo knows who reads there, and
puts the entries that do not apply to them in the name of the user
(``phlo_api_preview_prod.<key>.<key>``). A user without a key gets that entry's
masks, so whatever phlo does not say stays hidden.
"""

from __future__ import annotations

import json
import re
from collections.abc import Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from itertools import combinations
from typing import Any

import sqlglot
from phlo.capabilities.sql_write import engine_user
from phlo.config.query_auth import project_query_auth_enabled
from phlo.infrastructure.sign_in import sign_in_names
from phlo.plugins.compose.query_auth import (
    project_identity_provider,
    project_query_users,
    service_identities,
)
from phlo.security.access_policy import (
    KEY,
    AccessPolicies,
    PolicyChange,
    TableAccessPolicy,
    combined,
    is_restricted,
)
from phlo.security.accounts import EVERY_TABLE, Account, Tables, account_of, people
from phlo.security.labelled import parse_access_policies
from sqlglot import exp
from sqlglot.errors import SqlglotError

ACCESS_CONTROL_PROPERTIES = "trino/access-control.properties"
ACCESS_CONTROL_JSON = "trino/access-control.json"
PREVIEW_TABLE_RULES = "trino-preview/table-rules.json"
# How soon Trino applies regenerated access rules (`phlo services init`).
REFRESH_PERIOD = "10s"

_PRIVILEGES = ["SELECT", "INSERT", "DELETE", "UPDATE", "OWNERSHIP", "GRANT_SELECT"]
# Without a view that would show others what is hidden from them.
_OWN = [privilege for privilege in _PRIVILEGES if privilege != "GRANT_SELECT"]


def _check_sql(text: str, what: str) -> None:
    try:
        parsed = sqlglot.parse(text, read="trino")
    except SqlglotError as exc:
        first = str(exc).splitlines()[0]
        raise ValueError(f"{what} {text!r} is not valid Trino SQL: {first}") from None
    if len(parsed) != 1 or parsed[0] is None:
        raise ValueError(f"{what} {text!r} must be a single SQL expression")
    # sqlglot reads left() and right(), but both are reserved words in Trino: the
    # rule would load and then fail every query on the table.
    if parsed[0].find(exp.Left, exp.Right) is not None:
        raise ValueError(
            f"{what} {text!r} is not valid Trino SQL: Trino has no left() or right(); "
            "use substr(), for example substr(name, 1, 1)"
        )


def check_trino_sql(policies: AccessPolicies) -> None:
    """Check each mask and filter parses as one Trino SQL expression."""
    for index, entry in enumerate(policies.tables):
        for column, expression in entry.column_masks.items():
            try:
                _check_sql(expression, f"the mask for {column}")
            except ValueError as exc:
                raise ValueError(f"{KEY}.{index}.column_masks.{column}: {exc}") from None
        if entry.row_filter is not None:
            try:
                _check_sql(entry.row_filter, "row_filter")
            except ValueError as exc:
                raise ValueError(f"{KEY}.{index}.row_filter: {exc}") from None


# The preview server looks for new rules every 5 seconds, and Trino reads its file every 10.
SETTLES_SECONDS = 12.0
_SOON = "It counts within 15 seconds, when Trino has read it."
OPEN = (
    "Anyone who connects straight to Trino, for example from a dashboard, still sees everything: "
    "it does not know who they are. To change that, run phlo services init --auth --force."
)


class TrinoAccessPolicyEnforcer:
    """Declares Trino's enforcement of ``access_policies`` (file-based access control)."""

    def validate(self, policies: AccessPolicies) -> None:
        check_trino_sql(policies)

    def change_while_running(
        self, before: Mapping[str, Any], after: Mapping[str, Any]
    ) -> PolicyChange:
        """Both servers read the rules again; whether there are any, the main one at its start."""
        files = {**generate_service_files(after), **generate_preview_files(after)}
        has = generate_service_files(before)[ACCESS_CONTROL_PROPERTIES] is not None
        if files[ACCESS_CONTROL_PROPERTIES] is None and has:
            # It goes on reading the rules until it starts again, so they become open ones.
            files[ACCESS_CONTROL_JSON] = render_access_control(None)[ACCESS_CONTROL_JSON]
        signed_in = project_query_auth_enabled(after)
        old, new = (
            {entry.key: entry for entry in (access.tables if access is not None else ())}
            for access in (parse_trino_policies(before), parse_trino_policies(after))
        )
        added = [entry for key, entry in new.items() if key not in old]
        begins = files[ACCESS_CONTROL_PROPERTIES] is not None and not has
        notes = [_SOON] if old != new else []
        if not signed_in and any(entry.by_role for entry in added):
            notes.append(OPEN)
        return PolicyChange(
            files,
            # Without sign-in, an entry about roles gives the main one nothing to hide.
            restart=("trino",)
            if begins and any(not entry.by_role for entry in new.values())
            else (),
            notes=notes,
            settles=SETTLES_SECONDS,
        )


def parse_trino_policies(project_config: Mapping[str, Any]) -> AccessPolicies | None:
    """The validated policies, ``None`` when ``phlo.yaml`` has none."""
    policies = parse_access_policies(project_config)
    if policies is not None:
        check_trino_sql(policies)
    return policies


# The users that people's own changes run as (``phlo_trino.writes``), and the
# ones that phlo-api reads as for people. Both can hold keys of entries.
KEYS = r"(\.[0-9a-f]{12})*"
PEOPLE = re.escape(engine_user("").removesuffix(":")) + KEYS + ":.*"
_CHANGES = re.escape(engine_user("").removesuffix(":"))
_READS = "phlo_api_preview_"


def _users_regex(entry: TableAccessPolicy) -> str:
    if entry.users is not None:
        return "|".join(re.escape(user) for user in entry.users)
    return _all_but(entry.except_users or [])


def _all_but(users: Iterable[str]) -> str:
    names = "|".join(re.escape(user) for user in users)
    return f"(?!(?:{names})$).+" if names else ".*"


def _by_table(access: AccessPolicies) -> list[list[TableAccessPolicy]]:
    tables: dict[str, list[TableAccessPolicy]] = {}
    for entry in access.tables:
        tables.setdefault(entry.table.lower(), []).append(entry)
    return list(tables.values())


def in_catalog(entry: TableAccessPolicy, catalog: str) -> bool:
    """Whether ``entry`` holds in ``catalog``, which can be the one of a branch."""
    if entry.catalog is None:
        return True
    return re.fullmatch(_with_branches(entry.catalog), catalog, re.IGNORECASE) is not None


def _named(name: str) -> str:
    """The pattern for one catalogue, schema or table. Trino's own names have no capitals."""
    return re.escape(name.lower())


def _with_branches(catalog: str) -> str:
    return _named(catalog) + "(_.*)?"


def _by_catalog(
    entries: Sequence[TableAccessPolicy], *, branches: bool = False
) -> list[tuple[str, list[TableAccessPolicy]]]:
    """The entries of one table that hold in each catalogue, with what matches the catalogue.

    Trino takes the first rule that matches, so catalogues with entries of their
    own come before all others, and a longer name before one that it begins with.
    """
    names = {entry.catalog.lower(): entry.catalog for entry in entries if entry.catalog}
    found = []
    for name in sorted(names, key=lambda name: (-len(name), name)):
        here = [
            entry
            for entry in entries
            if entry.catalog is None
            or (in_catalog(entry, name) if branches else entry.catalog.lower() == name)
        ]
        pattern = _with_branches(names[name]) if branches else _named(names[name])
        found.append((pattern, here))
    if everywhere := [entry for entry in entries if entry.catalog is None]:
        found.append((".*", everywhere))
    return found


def _reader_rules(access: AccessPolicies, *, changes: bool) -> list[dict[str, Any]]:
    """The rules of every table for people, whom only phlo knows, those that hide least first.

    There is one for each combination of entries that can apply to somebody: any
    of those about roles, with one of those about users, since two of these never
    name the same user. Each asks for the keys of all other entries. The last one
    applies them all, to everybody else.
    """
    rules: list[dict[str, Any]] = []
    for table in _by_table(access):
        # The preview server has the same tables in catalogs with names of its own.
        for catalog, entries in _by_catalog(table, branches=True) if changes else [(".*", table)]:
            by_role = [entry for entry in entries if entry.by_role]
            by_user = [entry for entry in entries if not entry.by_role]
            chosen = [
                [*some, *one]
                for count in range(len(by_role) + 1)
                for some in combinations(by_role, count)
                for one in ([], *([entry] for entry in by_user))
            ]
            for applying in sorted(chosen, key=len):
                spared = [entry for entry in entries if entry not in applying]
                if not spared:
                    continue
                match = _reader_match(entries[0], catalog, spared, changes=changes)
                if restriction := combined(applying):
                    rules.extend(_masked_rule(restriction, match, in_views=not changes))
                else:
                    name = _named(entries[0].table_name)
                    rules.append({**match, "table": rf"{name}(\$.*)?", "privileges": _OWN})
            everything = combined(entries)
            assert everything is not None
            match = _reader_match(entries[0], catalog, (), changes=changes)
            rules.extend(_masked_rule(everything, match, in_views=not changes))
    return rules


def _reader_match(
    table: TableAccessPolicy, catalog: str, spared: Collection[TableAccessPolicy], *, changes: bool
) -> dict[str, str]:
    """Who reads which table: somebody with the keys of ``spared``."""
    if spared:
        asks = "".join(rf"(?=[^:]*\.{entry.key})" for entry in spared)
        user = f"{_CHANGES}{asks}{KEYS}:.*" if changes else f"{_READS}{asks}.*"
    else:
        # A view reads its tables as whoever made it, so on the server that
        # people read from, this last rule is for every other user as well.
        user = PEOPLE if changes else ".*"
    return {"user": user, "catalog": catalog, "schema": _named(table.schema_name)}


def _masked_rule(
    entry: TableAccessPolicy, match: dict[str, str], *, in_views: bool = False
) -> list[dict[str, Any]]:
    """The hidden-metadata deny and the masked SELECT rule for one table policy.

    ``in_views`` lets a view show the table to others, which is safe only where
    the policy applies to whoever made the view as well.
    """
    # Hidden metadata tables (``t$files``, ``t$partitions``) carry column
    # statistics of the raw data, so restricted users get none of them.
    rules: list[dict[str, Any]] = [
        {**match, "table": _named(entry.table_name) + r"\$.*", "privileges": []}
    ]
    privileges = ["SELECT", "GRANT_SELECT"] if in_views else ["SELECT"]
    rule: dict[str, Any] = {**match, "table": _named(entry.table_name), "privileges": privileges}
    if entry.column_masks:
        rule["columns"] = [
            {"name": column.lower(), "mask": mask} for column, mask in entry.column_masks.items()
        ]
    if entry.row_filter is not None:
        rule["filter"] = entry.row_filter
    rules.append(rule)
    return rules


def render_allow_list_rules(access: AccessPolicies) -> list[dict[str, Any]]:
    """Rules for users an allow-list names: their tables, then nothing else.

    They come first, so the deny closing each user's rules wins over every
    later rule. A table policy that restricts the user on an allowed table is
    repeated here for that user, so its masks and filter still apply.
    """
    rules: list[dict[str, Any]] = []
    for user in access.allow_listed_users:
        user_match = re.escape(user)
        for catalog, schema, table in access.allowed_tables(user) or []:
            match = {
                "user": user_match,
                "catalog": _named(catalog) if catalog else ".*",
                "schema": _named(schema),
            }
            for entries in _by_table(access):
                about = [
                    entry
                    for entry in entries
                    if entry.schema_name.lower() == schema.lower()
                    and table.lower() in ("*", entry.table_name.lower())
                    and (
                        entry.catalog is None
                        or catalog is None
                        or entry.catalog.lower() == catalog.lower()
                    )
                    and is_restricted(entry, user, "listed_users")
                ]
                for where, here in (
                    [(match["catalog"], about)] if catalog and about else _by_catalog(about)
                ):
                    restriction = combined(here)
                    assert restriction is not None
                    rules.extend(_masked_rule(restriction, {**match, "catalog": where}))
            pattern = ".*" if table == "*" else _named(table) + r"(\$.*)?"
            rules.append({**match, "table": pattern, "privileges": ["SELECT"]})
        rules.append({"user": user_match, "privileges": []})
    return rules


def render_table_rules(access: AccessPolicies) -> list[dict[str, Any]]:
    """The main server's ``tables`` rules: for whoever signs in to it, then for people's changes.

    Trino does not know phlo's roles. Entries about roles hold there for everyone
    who may only read, but for the users that they spare by name.
    """
    rules = render_allow_list_rules(access)
    for table in _by_table(access):
        for catalog, entries in _by_catalog(table):
            where = {"catalog": catalog, "schema": _named(entries[0].schema_name)}
            by_role = [entry for entry in entries if entry.by_role]
            by_user = [entry for entry in entries if not entry.by_role]
            # Whom an entry about roles spares by name, the others can still limit.
            named = sorted({user for entry in by_role for user in entry.except_users or ()})
            for user in named:
                applying = [entry for entry in by_role if user not in (entry.except_users or ())]
                applying += [
                    entry for entry in by_user if is_restricted(entry, user, "listed_users")
                ]
                if restriction := combined(applying):
                    match = {"user": re.escape(user), "group": READ_GROUP, **where}
                    rules.extend(_masked_rule(restriction, match))
            for_all = combined(by_role)
            for entry in by_user:
                match = {"user": _users_regex(entry), **where}
                if for_all is not None:
                    # Those whom an entry about roles spares are not told apart here.
                    rules.extend(_masked_rule(entry.also(for_all), {**match, "group": READ_GROUP}))
                rules.extend(_masked_rule(entry, match))
            if for_all is not None:
                readers = {"group": READ_GROUP, "user": _all_but(named)}
                rules.extend(_masked_rule(for_all, {**readers, **where}))
    return [*rules, *_reader_rules(access, changes=True)]


@dataclass(frozen=True, slots=True)
class PeopleRules:
    """The rules for everyone whom phlo knows by name, section by section."""

    catalogs: list[dict[str, Any]] = field(default_factory=list)
    schemas: list[dict[str, Any]] = field(default_factory=list)
    tables: list[dict[str, Any]] = field(default_factory=list)
    queries: list[dict[str, Any]] = field(default_factory=list)


def people_rules(accounts: Iterable[Account], access: AccessPolicies | None) -> PeopleRules:
    """What each account may see and change: what Observatory shows the same person.

    Those who get the same share their rules. They come before the rules for the stack's
    services and end with one that refuses the rest, so that no later one adds to them.
    """
    alike: dict[Any, list[Account]] = {}
    for account in accounts:
        allowed = _allow_listed(account, access)
        hidden = account.hidden(access)
        key = (
            account.reads,
            account.writes,
            tuple(entry.key for entry in hidden),
            None if allowed is None else tuple(allowed),
        )
        alike.setdefault(key, []).append(account)
    rules = PeopleRules()
    for (reads, writes, _, allowed), same in alike.items():
        who = {"user": "(?i:" + "|".join(re.escape(one.name) for one in same) + ")"}
        # An allow-list names tables to read, and nothing to change.
        if allowed is not None:
            reads, writes = (*reads, *(one for one in writes if one not in reads)), ()
        rules.catalogs.append({**who, "allow": "all" if writes else "read-only"})
        rules.schemas.append({**who, "owner": EVERY_TABLE in writes})
        rules.queries.append({**who, "allow": ["execute"]})
        # How SQL programs list the tables, of which Trino leaves out what the rules refuse. The
        # rest of ``system`` has the queries of others, with the values that they look for.
        system = {**who, "catalog": "system"}
        rules.tables.append({**system, "schema": "jdbc", "privileges": ["SELECT"]})
        rules.tables.append({**system, "privileges": []})
        rules.tables.extend(_hidden_from(same[0], who, same[0].hidden(access), access, allowed))
        for tables, privileges in [
            *((one, _OWN) for one in writes),
            *((one, ["SELECT"]) for one in reads if one not in writes),
        ]:
            rules.tables.extend(
                {**who, **match, "privileges": privileges} for match in _matches(tables, allowed)
            )
        rules.tables.append({**who, "privileges": []})
    return rules


def _allow_listed(
    account: Account, access: AccessPolicies | None
) -> list[tuple[str | None, str, str]] | None:
    """The tables on every allow-list that names them in any way, ``None`` without one."""
    if access is None:
        return None
    lists = [
        tables
        for name in sorted(account.reader.names)
        if (tables := access.allowed_tables(name)) is not None
    ]
    return [one for one in lists[0] if all(one in other for other in lists)] if lists else None


def _hidden_from(
    account: Account,
    who: dict[str, str],
    hidden: list[TableAccessPolicy],
    access: AccessPolicies | None,
    allowed: Sequence[tuple[str | None, str, str]] | None,
) -> list[dict[str, Any]]:
    """The rules for the tables of which ``account`` may see a part."""
    rules: list[dict[str, Any]] = []
    for table in _by_table(AccessPolicies(tables=hidden)) if access is not None else ():
        schema, name = table[0].schema_name, table[0].table_name
        if not account.may_read(schema, name):
            continue
        within = [
            one
            for one in (allowed if allowed is not None else [(None, schema, name)])
            if one[1].lower() == schema.lower() and one[2].lower() in ("*", name.lower())
        ]
        for catalog, entries in _by_catalog(table):
            restriction = combined(entries)
            assert restriction is not None
            for only, _, _ in within:
                where = _both(catalog, _named(only)) if only is not None else catalog
                rules += _masked_rule(
                    restriction, {**who, "catalog": where, "schema": _named(schema)}
                )
    return rules


def _matches(
    tables: Tables, allowed: Sequence[tuple[str | None, str, str]] | None
) -> list[dict[str, str]]:
    """What matches ``tables``, and only those of them that an allow-list has."""
    schema, table = _glob(tables.schema), _glob(tables.table)
    if allowed is None:
        return [{"schema": schema, "table": rf"(?:{table})(\$.*)?"}]
    return [
        {
            **({"catalog": _named(catalog)} if catalog else {}),
            "schema": _both(schema, _named(only_schema)),
            "table": table if only_table == "*" else _both(table, _named(only_table)),
        }
        for catalog, only_schema, only_table in allowed
    ]


def _glob(pattern: str) -> str:
    """A pattern in which ``*`` is anything. Trino's own names have no capitals."""
    return ".*".join(re.escape(part) for part in pattern.lower().split("*"))


def _both(one: str, other: str) -> str:
    return f"(?=(?:{one})$)(?:{other})"


# Groups Trino's file group provider reads from the identities the stack's services
# declare (query_auth); QueryIdentities.java writes them when Trino starts.
READ_GROUP = "phlo_read"
WRITE_GROUP = "phlo_write"
# Trino's own identity for people and the phlo CLI (service.yaml query_identity).
ADMIN_USER = "admin"


def signed_in_rules(
    table_rules: list[dict[str, Any]],
    *,
    for_people: Collection[str] = (),
    known: PeopleRules | None = None,
) -> dict[str, Any]:
    """Rules for a Trino that accepts only the stack's identities.

    Write identities may do everything; read identities may only read; any other
    name, even one that signed in, may do nothing. A client may act only as the
    identity it signed in with. Those in ``for_people`` may also act as a person
    whose change they checked, who can change tables and nothing else. Those in ``known``
    sign in themselves.
    """
    known = known or PeopleRules()
    people = {"user": PEOPLE}
    return {
        "catalogs": [
            *known.catalogs,
            # owner: also create and drop catalogs (WAP and candidate catalogs).
            {"group": WRITE_GROUP, "allow": "owner"},
            {"group": READ_GROUP, "allow": "read-only"},
            {**people, "allow": "all"},
            {"allow": "none"},
        ],
        "schemas": [
            *known.schemas,
            {"group": WRITE_GROUP, "owner": True},
            {**people, "owner": True},
            {"owner": False},
        ],
        "tables": [
            *known.tables,
            *table_rules,
            {"group": WRITE_GROUP, "privileges": _PRIVILEGES},
            {"group": READ_GROUP, "privileges": ["SELECT"]},
            {**people, "privileges": _PRIVILEGES},
        ],
        "procedures": [{"group": WRITE_GROUP, "privileges": ["EXECUTE"]}],
        "queries": [
            *known.queries,
            {"group": WRITE_GROUP, "allow": ["execute", "kill", "view"]},
            {"group": READ_GROUP, "allow": ["execute"]},
            {**people, "allow": ["execute"]},
        ],
        # Trino matches these rules by user or role only, not group.
        "system_information": [{"user": ADMIN_USER, "allow": ["read", "write"]}],
        "impersonation": [
            *(
                {"original_user": re.escape(user), "new_user": PEOPLE, "allow": True}
                for user in sorted(for_people)
            ),
            # Nobody else may take a person's name, whatever they signed in as.
            {"original_user": ".*", "new_user": PEOPLE, "allow": False},
            {"original_user": "(.*)", "new_user": "$1", "allow": True},
        ],
    }


def render_access_control(
    access: AccessPolicies | None,
    *,
    signed_in: bool = False,
    for_people: Collection[str] = (),
    accounts: Iterable[Account] = (),
) -> dict[str, str]:
    """The file-based access control files for the main Trino.

    ``signed_in`` (query_auth) limits every identity to its declared access as well.
    ``for_people`` are the identities that may then act as a person, and ``accounts``
    everyone else who signs in by a name of their own.
    """
    table_rules = render_table_rules(access) if access is not None else []
    if signed_in:
        document = signed_in_rules(
            table_rules, for_people=for_people, known=people_rules(accounts, access)
        )
        source = "query_auth and access_policies"
    else:
        # Without catalog rules Trino's file access control refuses CREATE and
        # DROP CATALOG, which WAP and candidate catalogs need. Without sign-in
        # anyone may act as any user, so catalogs stay as open as the default.
        document = {
            "catalogs": [{"allow": "owner"}],
            "tables": [*table_rules, {"privileges": _PRIVILEGES}],
        }
        source = "access_policies"
    properties = (
        f"# Generated from {source}.\n"
        "access-control.name=file\n"
        "security.config-file=/etc/trino/access-control.json\n"
        # Re-read the rules so a regenerated file revokes access without a restart.
        f"security.refresh-period={REFRESH_PERIOD}\n"
    )
    return {
        ACCESS_CONTROL_PROPERTIES: properties,
        ACCESS_CONTROL_JSON: json.dumps(document, indent=2) + "\n",
    }


def generate_service_files(project_config: Mapping[str, Any]) -> dict[str, str | None]:
    """Main Trino files from ``access_policies`` and ``query_auth``; ``None`` removes a stale one.

    Without either block only the stale files are removed, so a plain project keeps
    the bundled files exactly.
    """
    access = parse_trino_policies(project_config)
    signed_in = project_query_auth_enabled(project_config)
    if access is None and not signed_in:
        return {ACCESS_CONTROL_PROPERTIES: None, ACCESS_CONTROL_JSON: None}
    if not signed_in:
        return dict(render_access_control(access))
    services = service_identities(project_config)
    return dict(
        render_access_control(
            access,
            signed_in=True,
            for_people=[one.user for one in services if one.for_people],
            accounts=known_accounts(project_config, {one.user for one in services}),
        )
    )


def known_accounts(project_config: Mapping[str, Any], taken: Collection[str]) -> list[Account]:
    """Everyone who signs in to Trino by a name of their own, without the stack's services.

    Nobody gets the name of a service, which ``taken`` has, by being listed in a file.
    """
    made = [
        account_of(project_config, one.user, writes=one.access == "write")
        for one in project_query_users(project_config)
    ]
    names = {name.lower() for name in taken}
    found = {account.name.lower(): account for account in made}
    provider = project_identity_provider(project_config)
    if provider is not None:
        by_address = provider.get("principal") in (None, "email")
        called = sign_in_names(project_config) if by_address else None
        for account in people(project_config, also_called=called):
            found.setdefault(account.name.lower(), account)
    return [account for name, account in sorted(found.items()) if name not in names]


def preview_table_rules(project_config: Mapping[str, Any]) -> list[dict[str, Any]]:
    """Table rules for the server that phlo-api reads from for people."""
    access = parse_trino_policies(project_config)
    return [] if access is None else _reader_rules(access, changes=False)


def merge_table_rules(
    rules: Mapping[str, Any], table_rules: list[dict[str, Any]]
) -> dict[str, Any]:
    """Return ``rules`` with ``table_rules`` ahead of any ``tables`` it already has.

    Trino applies the first matching table rule, so ours go first. When the rules
    had no ``tables`` section, an allow rule closes the list, as Trino otherwise
    denies every table no rule matches.
    """
    if not table_rules:
        return dict(rules)
    existing = rules.get("tables")
    tail = list(existing) if existing else [{"privileges": _PRIVILEGES}]
    return {**rules, "tables": [*table_rules, *tail]}


def generate_preview_files(project_config: Mapping[str, Any]) -> dict[str, str | None]:
    """The table rules the preview server merges into its own access control."""
    rules = preview_table_rules(project_config)
    if not rules:
        return {PREVIEW_TABLE_RULES: None}
    closed = merge_table_rules({}, rules)["tables"]
    return {PREVIEW_TABLE_RULES: json.dumps(closed, indent=2) + "\n"}
