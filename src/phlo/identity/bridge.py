"""Identity bridge for canonical principal resolution.

Shared authn-to-authz canonicalization bridge converting AuthPrincipal (from
authentication) to Principal (for authorization), so all regulated surfaces
derive principals consistently from the same upstream IdP or trusted proxy
chain using canonical RBAC subject assignments. Inputs are the AuthPrincipal
and canonical RBAC subject assignments; the output is a Principal with
canonical roles and attributes.

Regulated mode: all regulated surfaces must use this bridge for principal
resolution; per-surface bespoke group-to-role mapping is forbidden and local
role mapping behavior is unsupported.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from phlo.logging import get_logger
from phlo.rbac.models import BUILT_IN_ROLES

if TYPE_CHECKING:
    from collections.abc import Iterable

    from phlo.capabilities.interfaces import AuthPrincipal, Principal
    from phlo.rbac.models import CanonicalRBAC

logger = get_logger(__name__)

# Default group-to-role mapping for canonical RBAC
# Only known group names are mapped to canonical roles.
# Unknown groups are discarded to prevent privilege escalation.
DEFAULT_GROUP_ROLE_MAPPING: dict[str, str] = {
    "admin": "admin",
    "operators": "operator",
    "developers": "developer",
    "analysts": "analyst",
    "viewers": "viewer",
}

# Where an authenticated caller says which of their roles they work in.
ROLE_IN_USE = "phlo_role_in_use"


class RoleNotHeldError(ValueError):
    """The caller asked to work in a role that they do not have."""


# Principal types approved for regulated mode
APPROVED_PRINCIPAL_TYPES: frozenset[str] = frozenset(
    {
        "user",  # Human user
        "service",  # Service principal
        "platform",  # Automated platform principal
    }
)


@dataclass(frozen=True)
class IdentityBridgeConfig:
    """Configuration for the identity bridge.

    Fields mirror identity policy knobs: ``group_role_mapping`` maps IdP group
    names to canonical role names (defaults to DEFAULT_GROUP_ROLE_MAPPING);
    ``enforce_approved_principal_types`` rejects principals with non-approved
    types when True (required in regulated mode); ``propagate_idp_groups``
    copies original IdP groups into principal attributes for audit (default
    True); ``authentication_source_claim`` names the AuthPrincipal attribute
    holding the authentication source (default "authentication_source").
    """

    group_role_mapping: dict[str, str] = field(
        default_factory=lambda: DEFAULT_GROUP_ROLE_MAPPING.copy()
    )
    enforce_approved_principal_types: bool = False
    propagate_idp_groups: bool = True
    authentication_source_claim: str = "authentication_source"
    canonical_rbac: CanonicalRBAC | None = None


class IdentityBridge:
    """Shared authn-to-authz canonicalization bridge.

    This bridge converts AuthPrincipal (authenticated caller identity) to
    Principal (authorization subject) using canonical RBAC subject assignments.

    In regulated mode, all approved surfaces must use this bridge to ensure
    consistent principal resolution across the platform.

    """

    def __init__(self, config: IdentityBridgeConfig | None = None) -> None:
        """Initialize the identity bridge with the given (or default) config."""
        self.config = config or IdentityBridgeConfig()

    def canonicalize(
        self,
        auth_principal: AuthPrincipal,
    ) -> Principal:
        """Convert AuthPrincipal to canonical Principal.

        Core bridge function: validates the principal type is approved (if
        enforcement is enabled), maps IdP groups to canonical roles, applies
        principal-type default roles, propagates relevant attributes, and
        returns the canonical Principal for authorization decisions. Raises
        ValueError when the principal type is not approved and enforcement is
        enabled.
        """
        from phlo.capabilities.interfaces import Principal

        # Validate principal type if enforcement is enabled
        if (
            self.config.enforce_approved_principal_types
            and auth_principal.principal_type not in APPROVED_PRINCIPAL_TYPES
        ):
            logger.warning(
                "unapproved_principal_type_rejected",
                subject=auth_principal.subject,
                principal_type=auth_principal.principal_type,
                approved_types=list(APPROVED_PRINCIPAL_TYPES),
            )
            raise ValueError(
                f"Principal type '{auth_principal.principal_type}' is not approved "
                f"for regulated mode. Approved types: {APPROVED_PRINCIPAL_TYPES}"
            )

        rbac = self.config.canonical_rbac
        assigned = None
        if rbac is not None:
            assigned = rbac.assigned_roles(
                auth_principal.subject,
                auth_principal.principal_type,
                checked_email(auth_principal),
            )
        if assigned is None:
            roles = set(self._map_groups_to_roles(auth_principal.groups))
            if rbac is not None:
                for role in tuple(roles):
                    roles |= rbac.roles.get_effective_roles(role)
        else:
            # Whoever roles.yaml names has the roles it says and no others, so
            # that taking a role away there also ends what a group gave them.
            roles = set(assigned)

        # Apply principal-type default roles
        roles = self._apply_principal_type_roles(
            auth_principal.principal_type, tuple(sorted(roles))
        )
        in_use = getattr(auth_principal, "attributes", {}).get(ROLE_IN_USE)
        if in_use:
            roles = self.only(in_use, roles)

        # Build attributes (use getattr for duck-typed principals)
        principal_attributes: dict[str, str] = dict(getattr(auth_principal, "attributes", {}))
        if self.config.propagate_idp_groups:
            # Store original groups for audit
            principal_attributes["idp_groups"] = ",".join(auth_principal.groups)

        # Extract authentication source (use getattr for duck-typed principals)
        issuer = getattr(auth_principal, "issuer", None)
        authentication_source = (
            principal_attributes.get(self.config.authentication_source_claim) or issuer or "unknown"
        )
        principal_attributes["authentication_source"] = authentication_source

        principal = Principal(
            subject=auth_principal.subject,
            principal_type=auth_principal.principal_type,
            roles=roles,
            attributes=principal_attributes,
        )

        logger.debug(
            "principal_canonicalized",
            subject=principal.subject,
            principal_type=principal.principal_type,
            roles=list(principal.roles),
            authentication_source=authentication_source,
        )

        return principal

    def _map_groups_to_roles(self, groups: tuple[str, ...]) -> tuple[str, ...]:
        """Map authentication groups to canonical roles.

        Only known group names are mapped to canonical roles; unknown groups are
        discarded to prevent privilege escalation based on IdP-native group
        names. Returns the tuple of mapped canonical role names.
        """
        roles: list[str] = []
        for group in groups:
            if group in self.config.group_role_mapping:
                canonical_role = self.config.group_role_mapping[group]
                if canonical_role not in roles:
                    roles.append(canonical_role)
        return tuple(roles)

    def usable_roles(self, held: Iterable[str]) -> tuple[str, ...]:
        """Return the roles that someone with ``held`` may work in, included ones too.

        An administrator may take on any role, to see what others see.
        """
        defined = self.config.canonical_rbac.roles if self.config.canonical_rbac else None
        held = set(held)
        if "admin" in held:
            # The role of service accounts is nobody's to work in.
            people = {role for role in BUILT_IN_ROLES if role != "service"}
            return tuple(sorted({*people, *(defined.roles if defined else ()), *held}))
        usable = set(held)
        for role in held:
            if defined is not None and role in defined.roles:
                usable.update(defined.get_effective_roles(role))
        return tuple(sorted(usable))

    def only(self, role: str, held: tuple[str, ...]) -> tuple[str, ...]:
        """Narrow ``held`` to one role and the roles that it includes."""
        if role not in self.usable_roles(held):
            raise RoleNotHeldError(f"You do not have the role {role!r}.")
        defined = self.config.canonical_rbac.roles if self.config.canonical_rbac else None
        if defined is None or role not in defined.roles:
            return (role,)
        return tuple(sorted(defined.get_effective_roles(role)))

    def _apply_principal_type_roles(
        self,
        principal_type: str,
        existing_roles: tuple[str, ...],
    ) -> tuple[str, ...]:
        """Apply default roles based on principal type.

        Service principals automatically get the 'service' role when absent;
        otherwise existing roles are returned unchanged.
        """
        if principal_type == "service" and "service" not in existing_roles:
            return (*existing_roles, "service") if existing_roles else ("service",)
        return existing_roles


def create_regulated_bridge(
    *,
    canonical_rbac: CanonicalRBAC | None = None,
) -> IdentityBridge:
    """Create an identity bridge configured for regulated mode.

    Convenience factory returning a bridge with regulated-mode enforcement
    enabled (empty group mapping, approved-principal-type enforcement on).
    Regulated bridges never translate identity-provider groups into
    authorization roles.
    """
    config = IdentityBridgeConfig(
        group_role_mapping={},
        enforce_approved_principal_types=True,
        propagate_idp_groups=True,
        canonical_rbac=canonical_rbac,
    )
    return IdentityBridge(config)


def canonicalize_principal(
    auth_principal: AuthPrincipal,
    regulated: bool = False,
) -> Principal:
    """Canonicalize an AuthPrincipal to a Principal.

    Convenience wrapper for simple use cases; enables regulated-mode enforcement
    when ``regulated`` is True. For more control, use the IdentityBridge class
    directly.
    """
    bridge = create_regulated_bridge() if regulated else IdentityBridge()
    return bridge.canonicalize(auth_principal)


def checked_email(auth_principal: AuthPrincipal) -> str | None:
    """The email address of a person, unless their sign-in service did not check it.

    A service that says nothing about it is taken to have checked, as sign-in proxies do.
    """
    if auth_principal.principal_type != "user":
        return None
    verified = (getattr(auth_principal, "claims", None) or {}).get("email_verified", True)
    if verified is not True and str(verified).lower() != "true":
        return None
    return getattr(auth_principal, "email", None)
