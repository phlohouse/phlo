"""Trino enforcement of the engine-agnostic ``access_policies`` (column masks, row filters).

Off unless ``phlo.yaml`` has the block; without it nothing is rendered and the
generated Trino configuration is byte-for-byte the bundled one. With it, the
block becomes Trino's built-in file-based access control: an
``access-control.properties`` plus a rules file whose ``tables`` entries carry
the per-column ``mask`` expressions and the row ``filter`` predicate.

The same rules are handed to the read-only ``trino-preview`` server behind
Observatory's Query page and notebook SQL cells, where they apply to every
identity, so the Query page cannot read what a masked user may not.
"""

from __future__ import annotations

import json
import re
from collections.abc import Collection, Mapping
from typing import Any

import sqlglot
from phlo.capabilities.sql_write import engine_user
from phlo.config.query_auth import project_query_auth_enabled
from phlo.plugins.compose.query_auth import identities_for_people
from phlo.security.access_policy import (
    KEY,
    AccessPolicies,
    TableAccessPolicy,
    parse_access_policies,
)
from sqlglot import exp
from sqlglot.errors import SqlglotError

ACCESS_CONTROL_PROPERTIES = "trino/access-control.properties"
ACCESS_CONTROL_JSON = "trino/access-control.json"
PREVIEW_TABLE_RULES = "trino-preview/table-rules.json"
# How soon Trino applies regenerated access rules (`phlo services init`).
REFRESH_PERIOD = "10s"

_PRIVILEGES = ["SELECT", "INSERT", "DELETE", "UPDATE", "OWNERSHIP", "GRANT_SELECT"]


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


class TrinoAccessPolicyEnforcer:
    """Declares Trino's enforcement of ``access_policies`` (file-based access control)."""

    def validate(self, policies: AccessPolicies) -> None:
        check_trino_sql(policies)


def parse_trino_policies(project_config: Mapping[str, Any]) -> AccessPolicies | None:
    """The validated policies, ``None`` when ``phlo.yaml`` has none."""
    policies = parse_access_policies(project_config)
    if policies is not None:
        check_trino_sql(policies)
    return policies


# The users that people's own changes run as (``phlo_trino.writes``).
PEOPLE = re.escape(engine_user("")) + ".*"


def _users_regex(entry: TableAccessPolicy, *, everyone: bool) -> str:
    if everyone:
        return ".*"
    if entry.users is not None:
        return "|".join(re.escape(user) for user in entry.users)
    names = "|".join(re.escape(user) for user in entry.except_users or [])
    return f"(?!(?:{names})$).+"


def _people_rules(access: AccessPolicies) -> list[dict[str, Any]]:
    """Every table policy for a person who changes data with SQL, as where they read it.

    Phlo reads for people as one identity that every policy applies to, so a copy
    that somebody makes with SQL holds no more than the Query page shows them.
    A policy of one catalog also holds in the catalogs of its branches.
    """
    rules: list[dict[str, Any]] = []
    for entry in access.tables:
        match = {
            "user": PEOPLE,
            "catalog": re.escape(entry.catalog) + "(_.*)?" if entry.catalog else ".*",
            "schema": re.escape(entry.schema_name),
        }
        rules.extend(_masked_rule(entry, match))
    return rules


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
        {**match, "table": re.escape(entry.table_name) + r"\$.*", "privileges": []}
    ]
    privileges = ["SELECT", "GRANT_SELECT"] if in_views else ["SELECT"]
    rule: dict[str, Any] = {**match, "table": re.escape(entry.table_name), "privileges": privileges}
    if entry.column_masks:
        rule["columns"] = [
            {"name": column, "mask": mask} for column, mask in entry.column_masks.items()
        ]
    if entry.row_filter is not None:
        rule["filter"] = entry.row_filter
    rules.append(rule)
    return rules


def _restricts(entry: TableAccessPolicy, user: str) -> bool:
    if entry.users is not None:
        return user in entry.users
    return user not in (entry.except_users or [])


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
                "catalog": re.escape(catalog) if catalog else ".*",
                "schema": re.escape(schema),
            }
            for entry in access.tables:
                if (
                    entry.schema_name.lower() == schema.lower()
                    and table.lower() in ("*", entry.table_name.lower())
                    and (
                        entry.catalog is None
                        or catalog is None
                        or entry.catalog.lower() == catalog.lower()
                    )
                    and _restricts(entry, user)
                ):
                    entry_match = {
                        **match,
                        "catalog": re.escape(entry.catalog) if entry.catalog else match["catalog"],
                    }
                    rules.extend(_masked_rule(entry, entry_match))
            pattern = ".*" if table == "*" else re.escape(table) + r"(\$.*)?"
            rules.append({**match, "table": pattern, "privileges": ["SELECT"]})
        rules.append({"user": user_match, "privileges": []})
    return rules


def render_table_rules(access: AccessPolicies, *, everyone: bool = False) -> list[dict[str, Any]]:
    """Trino ``tables`` rules that restrict the configured users, most specific first.

    ``everyone`` applies each entry to every user (the preview server). Allow-list
    rules come first on the main server; the preview server runs as a service
    identity, so per-user allow-lists do not apply there.
    """
    rules: list[dict[str, Any]] = [] if everyone else render_allow_list_rules(access)
    for entry in access.tables:
        match = {
            "user": _users_regex(entry, everyone=everyone),
            # The preview server has the same tables in catalogs with names of its own.
            "catalog": re.escape(entry.catalog) if entry.catalog and not everyone else ".*",
            "schema": re.escape(entry.schema_name),
        }
        rules.extend(_masked_rule(entry, match, in_views=everyone))
    return rules if everyone else [*rules, *_people_rules(access)]


# Groups Trino's file group provider reads from the identities the stack's services
# declare (query_auth); QueryIdentities.java writes them when Trino starts.
READ_GROUP = "phlo_read"
WRITE_GROUP = "phlo_write"
# Trino's own identity for people and the phlo CLI (service.yaml query_identity).
ADMIN_USER = "admin"


def signed_in_rules(
    table_rules: list[dict[str, Any]], *, for_people: Collection[str] = ()
) -> dict[str, Any]:
    """Rules for a Trino that accepts only the stack's identities.

    Write identities may do everything; read identities may only read; any other
    name, even one that signed in, may do nothing. A client may act only as the
    identity it signed in with. Those in ``for_people`` may also act as a person
    whose change they checked, who can change tables and nothing else.
    """
    people = {"user": PEOPLE}
    return {
        "catalogs": [
            # owner: also create and drop catalogs (WAP and candidate catalogs).
            {"group": WRITE_GROUP, "allow": "owner"},
            {"group": READ_GROUP, "allow": "read-only"},
            {**people, "allow": "all"},
            {"allow": "none"},
        ],
        "schemas": [
            {"group": WRITE_GROUP, "owner": True},
            {**people, "owner": True},
            {"owner": False},
        ],
        "tables": [
            *table_rules,
            {"group": WRITE_GROUP, "privileges": _PRIVILEGES},
            {"group": READ_GROUP, "privileges": ["SELECT"]},
            {**people, "privileges": _PRIVILEGES},
        ],
        "procedures": [{"group": WRITE_GROUP, "privileges": ["EXECUTE"]}],
        "queries": [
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
    access: AccessPolicies | None, *, signed_in: bool = False, for_people: Collection[str] = ()
) -> dict[str, str]:
    """The file-based access control files for the main Trino.

    ``signed_in`` (query_auth) limits every identity to its declared access as well.
    ``for_people`` are the identities that may then act as a person.
    """
    table_rules = render_table_rules(access) if access is not None else []
    if signed_in:
        document = signed_in_rules(table_rules, for_people=for_people)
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
    for_people = identities_for_people(project_config) if signed_in else ()
    return dict(render_access_control(access, signed_in=signed_in, for_people=for_people))


def preview_table_rules(project_config: Mapping[str, Any]) -> list[dict[str, Any]]:
    """Table rules for the preview server, where every identity is restricted."""
    access = parse_trino_policies(project_config)
    return [] if access is None else render_table_rules(access, everyone=True)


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
