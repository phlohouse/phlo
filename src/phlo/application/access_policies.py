"""Look up the installed enforcers of ``access_policies`` through the capability registry,
and describe what they mean for one table."""

from __future__ import annotations

from collections.abc import Collection, Iterable, Mapping, Sequence
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, Field

from phlo.application.discovery import discover_capabilities
from phlo.capabilities.registry import get_capability_registry
from phlo.capabilities.resolver import FAMILY_DEFAULT_CAPABILITIES
from phlo.config.project import (
    _default_project_root,
    as_current_format,
    runs_without_containers,
)
from phlo.config.settings import get_settings
from phlo.infrastructure.sign_in import is_no_auth, sign_in_names
from phlo.rbac.files import AccessPlan, AccessRefused, plan_access
from phlo.rbac.statements import AccessChange
from phlo.security.access_policy import (
    CAPABILITY,
    KEY,
    AccessPolicies,
    AccessPolicySurface,
    AppliesTo,
    PoliciesWhileRunning,
    PolicyChange,
    TableAccessPolicy,
    combined,
    is_emptied,
    policies_for_table,
    with_tables,
)
from phlo.security.accounts import Account, people
from phlo.security.copies import copies, overtaken
from phlo.security.labelled import followed_labels, parse_access_policies
from phlo.security.labels import Followed, parse_labels
from phlo.security.policies_now import settings_now
from phlo.security.reader import current_reader

QUERY_ENGINE = "query_engine"


def selected_query_engine(project_config: Mapping[str, Any]) -> str | None:
    """Name the query engine ``project_config`` selects, as capability resolution would.

    ``None`` when the choice is ambiguous or nothing is installed.
    """
    override = get_settings().phlo_default_capabilities.get(QUERY_ENGINE)
    if override:
        return override
    capabilities = project_config.get("capabilities")
    defaults = capabilities.get("defaults") if isinstance(capabilities, Mapping) else None
    configured = defaults.get(QUERY_ENGINE) if isinstance(defaults, Mapping) else None
    if isinstance(configured, str) and configured:
        return configured
    names = sorted(spec.name for spec in get_capability_registry().list(QUERY_ENGINE))
    if len(names) == 1:
        return names[0]
    default = FAMILY_DEFAULT_CAPABILITIES.get(QUERY_ENGINE)
    return default if default in names else None


def check_access_policies(project_config: Mapping[str, Any]) -> AccessPolicies | None:
    """Validate the policies and require the selected query engine to enforce them.

    Returns ``None`` when none are configured (the default: nothing else runs).
    Raises ``ValueError`` when they are invalid, when an enforcer rejects them,
    when no installed component declares the ``access_policy_enforcer``
    capability, or when the selected query engine is not among those that do
    (another engine enforcing them would leave the one people query open).
    """
    policies = parse_access_policies(project_config)
    if policies is None:
        return None
    discover_capabilities()
    enforcers = get_capability_registry().list(CAPABILITY)
    if not enforcers:
        raise ValueError(
            f"{KEY} is configured but no installed component declares the {CAPABILITY!r} "
            "capability, so nothing would enforce it. Install a query engine package that "
            "does, or remove the key."
        )
    names = sorted(spec.name for spec in enforcers)
    engine = selected_query_engine(project_config)
    if engine is not None and engine not in names:
        raise ValueError(
            f"{KEY} is configured but the selected query engine {engine!r} does not declare "
            f"the {CAPABILITY!r} capability (declared by: {', '.join(names)}), so queries on "
            "it would read the tables unmasked. Select one of those engines, or remove the key."
        )
    for spec in sorted(enforcers, key=lambda item: item.name):
        # Masks are written in the selected engine's dialect; another installed
        # engine nobody queries need not parse them.
        if engine is None or spec.name == engine:
            try:
                spec.provider.validate(policies)
            except ValueError as exc:
                raise ValueError(with_tables(str(exc), project_config)) from None
    return policies


def hides_columns(project_config: Mapping[str, Any]) -> bool:
    """Whether the selected query engine can apply ``access_policies``."""
    discover_capabilities()
    enforcers = {spec.name for spec in get_capability_registry().list(CAPABILITY)}
    return selected_query_engine(project_config) in enforcers


def plan_access_change(root: Path, changes: Sequence[AccessChange]) -> AccessPlan:
    """Work out a change of access, and have the query engine agree to what it hides.

    Raises ``AccessRefused`` when it cannot be made. Nothing is written.
    """
    plan = plan_access(root, changes)
    if plan.settings is not None:
        try:
            check_access_policies(as_current_format(plan.settings))
        except ValueError as exc:
            raise AccessRefused(str(exc)) from exc
        plan.notes.extend(_newly_overtaken(root, as_current_format(plan.settings)))
    return plan


def overtaken_copies(root: Path, settings: Mapping[str, Any]) -> list[str]:
    """What to say of every copy outside the lakehouse that ``settings`` have overtaken.

    Says so too when that cannot be told.
    """
    try:
        return _overtaken(root, settings)
    except ValueError as exc:
        return [str(exc)]


def _overtaken(root: Path, settings: Mapping[str, Any]) -> list[str]:
    return overtaken(parse_access_policies(settings, root), copies(root))


def _newly_overtaken(root: Path, after: Mapping[str, Any]) -> list[str]:
    """The copies that followed the rules until this change."""
    try:
        before = _overtaken(root, settings_now(root))
        return [said for said in _overtaken(root, after) if said not in before]
    except ValueError as exc:
        return [str(exc)]


def change_while_running(before: Mapping[str, Any], after: Mapping[str, Any]) -> PolicyChange:
    """What the services that run need, to go from the policies in ``before`` to ``after``."""
    discover_capabilities()
    changes = [
        spec.provider.change_while_running(before, after)
        for spec in get_capability_registry().list(CAPABILITY)
        if isinstance(spec.provider, PoliciesWhileRunning)
    ]
    return PolicyChange(
        files={name: text for change in changes for name, text in change.files.items()},
        restart=sorted({name for change in changes for name in change.restart}),
        notes=[note for change in changes for note in change.notes],
        settles=max((change.settles for change in changes), default=0.0),
    )


TableAccessStatus = Literal["not_configured", "open", "protected", "invalid", "unenforced"]


class AccessSurfaceView(BaseModel):
    """One place an engine applies the policies, and to whom."""

    name: str
    description: str
    applies_to: AppliesTo
    in_observatory: bool = Field(description="Whether Observatory shows tables through it.")
    gap: str | None = Field(
        default=None,
        description="Who still sees what a policy about roles hides, and what ends that.",
    )


class AccessEnforcerView(BaseModel):
    """An installed engine that enforces the policies."""

    engine: str
    selected: bool = Field(description="Whether this is the project's selected query engine.")
    surfaces: list[AccessSurfaceView]


class ColumnMaskView(BaseModel):
    column: str
    mask: str | None = Field(description="SQL for what is shown instead; None for nothing at all.")
    label: str | None = Field(default=None, description="The label that hides it, if one does.")
    earlier: bool = Field(
        default=False,
        description="Whether the models make no such column now. The table can still have it.",
    )


class ColumnLabelView(BaseModel):
    """A label that a column has, such as ``personal``."""

    column: str
    label: str
    made_from: str | None = Field(
        description="The column that it has the label from, as schema.table.column."
    )


class TablePolicyView(BaseModel):
    """One ``access_policies`` entry about the table."""

    table: str
    catalog: str | None
    users: list[str] | None = Field(description="Restricted users; None when except_users is set.")
    except_users: list[str] | None = Field(
        description="Users who see raw data; everyone else is restricted."
    )
    roles: list[str] | None = Field(description="Roles whose holders are restricted.")
    except_roles: list[str] | None = Field(
        description="Roles that see raw data; everyone else is restricted."
    )
    column_masks: list[ColumnMaskView]
    row_filter: str | None


Sees = Literal["everything", "part", "nothing"]


class PersonAndTable(BaseModel):
    """Someone with a role in the project, and how much of one table they see."""

    name: str
    roles: list[str]
    sees: Sees


class TableAccessView(BaseModel):
    """Who sees which columns of one table under ``access_policies``.

    Built from the policy model and the ``access_policy_enforcer`` and
    ``query_engine`` capabilities only, so it describes any engine that
    declares them.
    """

    status: TableAccessStatus
    message: str | None = None
    policies: list[TablePolicyView] = Field(default_factory=list)
    hidden_from_you: TablePolicyView | None = Field(
        default=None, description="All that is hidden from whoever asks."
    )
    enforcers: list[AccessEnforcerView] = Field(default_factory=list)
    still_open: list[str] = Field(
        default_factory=list,
        description="Where what the policies hide can still be seen, and what ends that.",
    )
    unenforced_engines: list[str] = Field(
        default_factory=list,
        description="Installed query engines that do not apply access_policies.",
    )
    allow_listed_readers: list[str] = Field(
        default_factory=list,
        description="Users limited to allow-listed tables whose allow-lists include this table.",
    )
    allow_listed_denied: list[str] = Field(
        default_factory=list,
        description="Users limited to allow-listed tables who cannot read this table.",
    )
    labels: list[ColumnLabelView] = Field(default_factory=list)
    not_followed: str | None = Field(
        default=None, description="What is in the way of following labels into this table."
    )


def _surfaces(spec: Any) -> list[AccessSurfaceView]:
    declared = getattr(spec, "surfaces", ()) or (
        AccessPolicySurface(
            name=spec.name, description=f"Queries on {spec.name}", applies_to="listed_users"
        ),
    )
    return [
        AccessSurfaceView(
            name=surface.name,
            description=surface.description,
            applies_to=surface.applies_to,
            in_observatory=surface.in_observatory,
            gap=surface.gap,
        )
        for surface in declared
    ]


def describe_table_access(
    project_config: Mapping[str, Any], schema: str, table: str, catalog: str | None = None
) -> TableAccessView:
    """Describe who sees ``schema.table`` masked, filtered or raw, and on which engines.

    Never raises for a bad configuration: an invalid or unenforceable
    ``access_policies`` block is reported as such, with the check's own message.
    """
    discover_capabilities()
    registry = get_capability_registry()
    engine = selected_query_engine(project_config)
    enforcer_specs = sorted(registry.list(CAPABILITY), key=lambda spec: spec.name)
    enforcers = [
        AccessEnforcerView(engine=spec.name, selected=spec.name == engine, surfaces=_surfaces(spec))
        for spec in enforcer_specs
    ]
    enforcing = {spec.name for spec in enforcer_specs}
    unenforced = sorted(
        spec.name for spec in registry.list(QUERY_ENGINE) if spec.name not in enforcing
    )

    try:
        followed = followed_labels(parse_labels(project_config))
    except ValueError:
        # The rules are read with the labels, and say below what is wrong.
        followed = Followed({})
    name = f"{schema}.{table}".lower()
    labels = [
        ColumnLabelView(
            column=column,
            label=label,
            made_from=f"{origin.table}.{origin.column}" if origin else None,
        )
        for column, found in followed.tables.get(name, {}).items()
        for label, origin in found.items()
    ]
    unsure = next((one.said for one in followed.unsure if one.table == name), None)

    def view(
        status: TableAccessStatus,
        message: str | None = None,
        policies: AccessPolicies | None = None,
        entries: list[TableAccessPolicy] | None = None,
    ) -> TableAccessView:
        listed = policies.allow_listed_users if policies else []
        readers = [
            user for user in listed if policies and policies.may_read(user, schema, table, catalog)
        ]
        reader = current_reader()
        mine = combined(entry for entry in entries or () if entry.restricts(reader))
        return TableAccessView(
            status=status,
            message=message,
            policies=[_policy_view(entry) for entry in entries or ()],
            hidden_from_you=None if mine is None else _policy_view(mine),
            enforcers=enforcers,
            still_open=[
                *_still_open(project_config, enforcers, entries or ()),
                *(_copies_of(f"{schema}.{table}", policies) if entries else ()),
            ],
            unenforced_engines=unenforced,
            allow_listed_readers=readers,
            allow_listed_denied=[user for user in listed if user not in readers],
            labels=labels,
            not_followed=unsure,
        )

    try:
        policies = parse_access_policies(project_config)
    except ValueError as exc:
        return view("invalid", str(exc))
    if policies is None:
        return view("not_configured")
    try:
        check_access_policies(project_config)
    except ValueError as exc:
        enforced = bool(enforcer_specs) and (engine is None or engine in enforcing)
        return view("invalid" if enforced else "unenforced", str(exc))
    entries = policies_for_table(policies, schema, table, catalog)
    return view("protected" if entries else "open", policies=policies, entries=entries)


def people_and_table(
    project_config: Mapping[str, Any], schema: str, table: str, environment: str | None = None
) -> list[PersonAndTable]:
    """What everyone with a role in the project sees of ``schema.table``."""
    try:
        policies = parse_access_policies(project_config)
        accounts = people(
            project_config, also_called=sign_in_names(project_config), environment=environment
        )
    except ValueError:
        return []  # The view says what is wrong.

    def seen(account: Account) -> Sees:
        if not account.may_read(schema, table) or (
            policies is not None and policies.closed_to(account.reader, schema, table)
        ):
            return "nothing"
        hidden = account.hidden(policies)
        about = policies_for_table(AccessPolicies(tables=hidden), schema, table, None)
        return "part" if about else "everything"

    return [
        PersonAndTable(name=one.name, roles=sorted(one.reader.roles), sees=seen(one))
        for one in accounts
    ]


def _copies_of(table: str, policies: AccessPolicies | None) -> list[str]:
    try:
        return overtaken(policies, copies(_default_project_root()), table)
    except ValueError as exc:
        return [str(exc)]


def _still_open(
    project_config: Mapping[str, Any],
    enforcers: Iterable[AccessEnforcerView],
    entries: Collection[TableAccessPolicy],
) -> list[str]:
    if not entries:
        return []
    if is_no_auth(project_config) and not runs_without_containers():
        return [
            "Nobody signs in to this lakehouse, so everyone is an administrator and sees "
            "everything. To change that, run phlo services init --auth --force."
        ]
    if not all(entry.by_role for entry in entries):
        return []
    return [surface.gap for one in enforcers for surface in one.surfaces if surface.gap]


def _policy_view(entry: TableAccessPolicy) -> TablePolicyView:
    return TablePolicyView(
        table=entry.table,
        catalog=entry.catalog,
        users=entry.users,
        except_users=entry.except_users,
        roles=entry.roles,
        except_roles=entry.except_roles,
        column_masks=[
            ColumnMaskView(
                column=column,
                mask=None if is_emptied(mask) else mask,
                label=because.label if (because := entry.because.get(column)) else None,
                earlier=because is not None and not because.expected,
            )
            for column, mask in entry.column_masks.items()
        ],
        row_filter=entry.row_filter,
    )
