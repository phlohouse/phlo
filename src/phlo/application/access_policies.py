"""Look up the installed enforcers of ``access_policies`` through the capability registry,
and describe what they mean for one table."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any, Literal

from pydantic import BaseModel, Field

from phlo.application.discovery import discover_capabilities
from phlo.capabilities.registry import get_capability_registry
from phlo.capabilities.resolver import FAMILY_DEFAULT_CAPABILITIES
from phlo.config.settings import get_settings
from phlo.security.access_policy import (
    CAPABILITY,
    KEY,
    AccessPolicies,
    AccessPolicySurface,
    AppliesTo,
    parse_access_policies,
    policy_for_table,
    with_tables,
)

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


TableAccessStatus = Literal["not_configured", "open", "protected", "invalid", "unenforced"]


class AccessSurfaceView(BaseModel):
    """One place an engine applies the policies, and to whom."""

    name: str
    description: str
    applies_to: AppliesTo
    in_observatory: bool = Field(description="Whether Observatory shows tables through it.")


class AccessEnforcerView(BaseModel):
    """An installed engine that enforces the policies."""

    engine: str
    selected: bool = Field(description="Whether this is the project's selected query engine.")
    surfaces: list[AccessSurfaceView]


class ColumnMaskView(BaseModel):
    column: str
    mask: str


class TablePolicyView(BaseModel):
    """The ``access_policies`` entry protecting the table."""

    table: str
    catalog: str | None
    users: list[str] | None = Field(description="Restricted users; None when except_users is set.")
    except_users: list[str] | None = Field(
        description="Users who see raw data; everyone else is restricted."
    )
    column_masks: list[ColumnMaskView]
    row_filter: str | None


class TableAccessView(BaseModel):
    """Who sees which columns of one table under ``access_policies``.

    Built from the policy model and the ``access_policy_enforcer`` and
    ``query_engine`` capabilities only, so it describes any engine that
    declares them.
    """

    status: TableAccessStatus
    message: str | None = None
    policy: TablePolicyView | None = None
    enforcers: list[AccessEnforcerView] = Field(default_factory=list)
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

    def view(
        status: TableAccessStatus,
        message: str | None = None,
        policy: TablePolicyView | None = None,
        policies: AccessPolicies | None = None,
    ) -> TableAccessView:
        listed = policies.allow_listed_users if policies else []
        readers = [
            user for user in listed if policies and policies.may_read(user, schema, table, catalog)
        ]
        return TableAccessView(
            status=status,
            message=message,
            policy=policy,
            enforcers=enforcers,
            unenforced_engines=unenforced,
            allow_listed_readers=readers,
            allow_listed_denied=[user for user in listed if user not in readers],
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
    entry = policy_for_table(policies, schema, table, catalog)
    if entry is None:
        return view("open", policies=policies)
    policy = TablePolicyView(
        table=entry.table,
        catalog=entry.catalog,
        users=entry.users,
        except_users=entry.except_users,
        column_masks=[
            ColumnMaskView(column=column, mask=mask) for column, mask in entry.column_masks.items()
        ],
        row_filter=entry.row_filter,
    )
    return view("protected", policy=policy, policies=policies)
