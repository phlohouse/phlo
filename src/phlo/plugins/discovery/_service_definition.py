"""Service definition data model and parsing helpers.

ServiceDefinition loads from service.yaml files, dictionaries, or inline
phlo.yaml config. A declared source_path resolves relative to the phlo package
tree; an undeclared one defaults to the definition's own directory.

Imported by service loading and discovery modules and by the CLI services
command utilities.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from functools import cache
from pathlib import Path
from typing import Any, Literal

from phlo.plugins._service_yaml import load_service_yaml
from phlo.plugins._service_yaml import refresh as refresh_yaml
from phlo.plugins.discovery.regulated_support import RegulatedSupport
from phlo.plugins.discovery.setting_card import SettingCard
from phlo.plugins.discovery.tool_card import ToolCard
from phlo.plugins.discovery.web_page import WebPage


def service_manifest_paths(root: Path) -> tuple[Path, ...]:
    """Scan a manifest root once; explicit discovery refresh finds new files."""
    return _scan_manifest_root(root.resolve())


@cache
def _scan_manifest_root(root: Path) -> tuple[Path, ...]:
    return tuple(sorted(root.rglob("*.yaml")))


def refresh() -> None:
    """Forget manifest scans and parsed YAML."""
    _scan_manifest_root.cache_clear()
    refresh_yaml()


class ServicePortRangeError(ValueError):
    """Identify a Compose range that cannot describe a single topology port."""


@dataclass(frozen=True, slots=True)
class ServicePort:
    """Describe a published port before deployment environment overrides."""

    container_port: int
    host_port: int | None = None
    env_var: str | None = None
    host_ip: str | None = None
    protocol: Literal["tcp", "udp"] = "tcp"

    @classmethod
    def parse(cls, value: str | int | dict[str, Any]) -> ServicePort:
        """Parse Compose short or long syntax without reading process environment.

        Port ranges are retained by Compose but are not single-port topology
        declarations. Providers must declare each published port separately.
        """
        if isinstance(value, dict):
            target = str(value["target"])
            published = str(value["published"]) if "published" in value else None
            host_ip = value.get("host_ip")
            protocol = value.get("protocol", "tcp")
        else:
            normalized = str(value).strip().strip("\"'")
            mapping, _, protocol = normalized.partition("/")
            protocol = protocol or "tcp"
            # Colons inside ${VAR:-default} and bracketed IPv6 are not separators.
            parts = re.split(r":(?![^${}]*})(?![^\[\]]*\])", mapping)
            target = parts[-1]
            # ``127.0.0.1::4566`` leaves the host port to the engine (ephemeral).
            published = (parts[-2] or None) if len(parts) > 1 else None
            host_ip = ":".join(parts[:-2]) or None
        if protocol != "tcp" and protocol != "udp":
            raise ValueError("Service port protocol must be tcp or udp")
        env_var = None
        if published is not None and published.startswith("${"):
            match = re.fullmatch(r"\$\{([A-Za-z_][A-Za-z0-9_]*)(?::-([0-9]+))?\}", published)
            if match is None:
                raise ValueError("Service port must use ${VAR} or ${VAR:-port}")
            env_var, published = match.groups()
        if any(re.fullmatch(r"[0-9]+-[0-9]+", part or "") for part in (target, published)):
            for part in (target, published):
                if part is None:
                    continue
                bounds = [int(bound) for bound in part.split("-")]
                if not 1 <= bounds[0] <= bounds[-1] <= 65535:
                    raise ValueError("Service port range must be ascending within 1..65535")
            raise ServicePortRangeError("Declare topology ports individually, not as ranges")
        container_port = int(target)
        host_port = int(published) if published is not None else None
        if not 1 <= container_port <= 65535 or (
            host_port is not None and not 0 <= host_port <= 65535
        ):
            raise ValueError("Container ports must be 1..65535 and host ports 0..65535")
        return cls(
            container_port, host_port, env_var, host_ip, "udp" if protocol == "udp" else "tcp"
        )


_IMAGE_CHANGE = re.compile(r"blocked|same-major|in-place-from:\d+(\.\d+){1,2}")


@dataclass(frozen=True, slots=True)
class RowCheck:
    """How ``phlo upgrade`` counts a service's tables before and after an upgrade.

    ``command`` runs in the service's container with the SQL appended.
    ``tables`` prints one ``schema.table`` per line and ``count`` prints one
    number for a table, ``{table}`` standing for its quoted ``"schema"."table"``.
    """

    command: tuple[str, ...]
    tables: str
    count: str

    @classmethod
    def parse(cls, owner: str, value: Any) -> RowCheck:
        if not isinstance(value, dict) or set(value) != {"command", "tables", "count"}:
            raise ValueError(f"{owner}: upgrade.row_check takes command, tables and count")
        command = value["command"]
        if (
            not isinstance(command, list)
            or not command
            or not all(isinstance(part, str) for part in command)
        ):
            raise ValueError(f"{owner}: upgrade.row_check.command must be a list of text")
        if not all(isinstance(value[key], str) and value[key] for key in ("tables", "count")):
            raise ValueError(f"{owner}: upgrade.row_check.tables and count must be SQL text")
        if "{table}" not in value["count"]:
            raise ValueError(f"{owner}: upgrade.row_check.count must contain {{table}}")
        return cls(tuple(command), value["tables"], value["count"])


_MAJOR_CHANGES = ("reload-from-backup",)


_CALLABLE = re.compile(r"[A-Za-z_][\w.]*:[A-Za-z_]\w*")


@dataclass(frozen=True, slots=True)
class SecretRotation:
    """How ``phlo secrets rotate`` gives a service a new value of one of its secrets.

    Declared as ``rotate:`` under a secret in the manifest's ``env_vars``:

    - ``rotate: restart``: the service reads the value when it starts, so
      recreating the services that receive it is enough.
    - ``rotate: {apply: module:function}``: the service keeps the credential in
      its own state (a database role, a stored admin user). ``apply`` changes
      it in the running service before anything restarts; called again with the
      values swapped, it puts the old one back.
    - ``verify: module:function`` (optional, with or without ``apply``) checks
      the new value works once the services have restarted.
    - ``rotate: {refuse: reason}``: a new value would break something phlo
      cannot repair (data hashed or signed with it), so rotation is refused.

    ``impact`` (optional) tells people what rotation does to users, such as
    signing everyone out. A generated secret without ``rotate`` is refused.
    """

    apply: str | None = None
    verify: str | None = None
    impact: str | None = None
    refuse: str | None = None

    @classmethod
    def parse(cls, owner: str, value: Any) -> SecretRotation:
        """Validate one secret's ``rotate`` declaration."""
        if value == "restart":
            return cls()
        if (
            not isinstance(value, dict)
            or not value
            or set(value)
            - {
                "apply",
                "verify",
                "impact",
                "refuse",
            }
        ):
            raise ValueError(
                f"{owner}: rotate is restart or a mapping of apply, verify, impact or refuse"
            )
        for key, text in value.items():
            if not isinstance(text, str) or not text.strip():
                raise ValueError(f"{owner}: rotate.{key} must be text")
        for key in ("apply", "verify"):
            if key in value and not _CALLABLE.fullmatch(value[key]):
                raise ValueError(f"{owner}: rotate.{key} must be module:function")
        if "refuse" in value and set(value) - {"refuse"}:
            raise ValueError(f"{owner}: rotate.refuse takes no other keys")
        return cls(**value)


@dataclass(frozen=True, slots=True)
class ServiceUpgradePolicy:
    """How ``phlo services upgrade`` treats a service that keeps state.

    ``retain_storage`` keeps the running service's volumes, command, entrypoint
    and user across a template upgrade. ``image_change`` says when its image may
    change in place: ``blocked`` (never), ``same-major`` (same major version
    tag, never downward; a major change needs the data dumped and restored) or
    ``in-place-from:X.Y.Z`` (any version from X.Y.Z upward, never downward).
    ``label`` names the software in messages; ``instructions`` replaces the
    generic message for a blocked change. ``major_change: reload-from-backup``
    says ``phlo upgrade`` moves the service across a major version by reloading
    its data from the upgrade's backup, through the provider's
    ``phlo.upgrade_reloads`` entry point. ``row_check`` says how to count the
    service's tables so the upgrade can verify no rows changed.
    """

    retain_storage: bool = False
    image_change: str = "blocked"
    label: str | None = None
    instructions: str | None = None
    major_change: str | None = None
    row_check: RowCheck | None = None

    @classmethod
    def parse(cls, owner: str, value: Any) -> ServiceUpgradePolicy | None:
        """Validate a manifest's ``upgrade`` mapping."""
        if value is None:
            return None
        if not isinstance(value, dict) or set(value) - {
            "retain_storage",
            "image_change",
            "label",
            "instructions",
            "major_change",
            "row_check",
        }:
            raise ValueError(
                f"{owner}: upgrade takes retain_storage, image_change, label, instructions, "
                "major_change and row_check"
            )
        value = dict(value)
        if value.get("row_check") is not None:
            value["row_check"] = RowCheck.parse(owner, value["row_check"])
        policy = cls(**value)
        if policy.major_change is not None and policy.major_change not in _MAJOR_CHANGES:
            raise ValueError(f"{owner}: upgrade.major_change must be reload-from-backup")
        if not isinstance(policy.retain_storage, bool):
            raise ValueError(f"{owner}: upgrade.retain_storage must be true or false")
        if not isinstance(policy.image_change, str) or not _IMAGE_CHANGE.fullmatch(
            policy.image_change
        ):
            raise ValueError(
                f"{owner}: upgrade.image_change must be blocked, same-major or "
                "in-place-from:<version>"
            )
        for key in ("label", "instructions"):
            if getattr(policy, key) is not None and not isinstance(getattr(policy, key), str):
                raise ValueError(f"{owner}: upgrade.{key} must be text")
        return policy


def _runs_by_default(data: Mapping[str, Any]) -> bool:
    """``default``, and for an orchestrator's service, only while that orchestrator is active."""
    if not data.get("default", False):
        return False
    orchestrator = data.get("orchestrator")
    if not orchestrator:
        return True
    from phlo.config.project_secrets import ProjectSecretsError
    from phlo.orchestrators.selection import active_orchestrator_name

    try:
        return active_orchestrator_name() == orchestrator
    except (ProjectSecretsError, OSError, ValueError):
        # An unreadable phlo.yaml is reported by whatever reads it next; the
        # service list alone must not replace that report with its own.
        return True


@dataclass(slots=True)
class ServiceDefinition:
    """Represents a parsed service.yaml definition."""

    name: str
    description: str
    # What people call it in a list of steps, such as "Database". Without one, its tool's title.
    title: str | None = None
    category: str = "core"
    version: str = "latest"
    default: bool = False
    profile: str | None = None
    depends_on: list[str] = field(default_factory=list)
    image: str | None = None
    build: dict[str, Any] | None = None
    compose: dict[str, Any] = field(default_factory=dict)
    env_vars: dict[str, dict[str, Any]] = field(default_factory=dict)
    # Settings this service does not apply, each with what to use instead.
    # Setting one is an error, so it never looks like it changed something.
    unsupported_env: dict[str, str] = field(default_factory=dict)
    files: list[dict[str, str]] = field(default_factory=list)
    gitignore: list[str] = field(default_factory=list)
    hooks: dict[str, list[dict[str, Any]]] = field(default_factory=dict)
    dev: dict[str, Any] = field(default_factory=dict)
    source_path: Path | None = None
    phlo_dev: bool = False
    core: bool = False
    # Pulled in automatically once every service named here is selected, like
    # a "-setup" job, but kept running as an ordinary service. Independent of
    # depends_on, so a companion can start alongside the services it serves.
    companion_of: list[str] = field(default_factory=list)
    # Dotted phlo.yaml key (such as "trino.audit_log") that must be set for a
    # companion to be pulled in; without it the companion stays out of the stack.
    enabled_by: str | None = None
    # Networks of this service (declared under ``networks``) that every service
    # running project code (``phlo_dev``) also joins, so code there can reach it
    # while the network stays internal to them.
    project_code_networks: list[str] = field(default_factory=list)
    # A backend that only the stack's other services talk to. The production profile
    # publishes none of its ports and gives it no route, and the checks insist on it.
    internal: bool = False
    # Whether the service fits in regulated mode, and why; None when nobody looked.
    regulated: RegulatedSupport | None = None
    # Observatory's pages reach people through this service, so a page does not stop it, or
    # what it needs: nobody could start it again from there.
    carries_pages: bool = False
    file_validator: Callable[[str, str], None] | None = field(
        default=None, repr=False, compare=False
    )
    # Files a provider generates from phlo.yaml: maps destination to content, or
    # to None to remove a stale generated file. Absent configuration must map
    # to the bundled files, so a plain project is unchanged.
    file_generator: Callable[[Mapping[str, Any]], Mapping[str, str | None]] | None = field(
        default=None, repr=False, compare=False
    )
    networks: dict[str, dict[str, Any]] = field(default_factory=dict)
    # Top-level Compose secrets and configs this service's compose block uses.
    # Generated credentials are injected as files (`environment:` sources or
    # interpolated `content:`), so they never appear in `docker inspect`.
    secrets: dict[str, dict[str, Any]] = field(default_factory=dict)
    configs: dict[str, dict[str, Any]] = field(default_factory=dict)
    # Variables an image reads only from its environment; see
    # phlo.plugins.compose.secret_env.
    secret_env: dict[str, Any] = field(default_factory=dict)
    # Container ports of web UIs and APIs that the sign-in gateway publishes
    # instead of the service itself; see phlo.plugins.compose.gateway.
    sign_in: list[int] = field(default_factory=list)
    # How a template upgrade treats this service's state; see ServiceUpgradePolicy.
    upgrade: ServiceUpgradePolicy | None = None
    # Roles this service fills, each with the values consumers read through
    # ``{{role.key}}`` placeholders (see phlo.plugins.discovery.service_roles).
    provides: dict[str, dict[str, str]] = field(default_factory=dict)
    # Roles this service needs. Selection binds each to the enabled provider,
    # adds it to depends_on and fills the service's placeholders from it.
    requires: list[str] = field(default_factory=list)
    # Roles this service can use but runs without. Bound like ``requires`` when a
    # provider is enabled or installed; otherwise every setting that reads one
    # of the role's placeholders is left out of the rendered service.
    uses: list[str] = field(default_factory=list)
    # Settings this service hands to its clients, by kind of client: under each
    # kind, ``environment`` and ``secret_env`` variables. Every enabled service
    # that lists the kind under ``client_of`` receives them; unlike a role, any
    # number of services can serve one kind (for example each installed query
    # engine gives the API what it needs to reach it).
    client_settings: dict[str, dict[str, dict[str, str]]] = field(default_factory=dict)
    # Kinds of client this service is (see ``client_settings``).
    client_of: list[str] = field(default_factory=list)
    # Overlay applied only when the project turns on internal TLS
    # (phlo.plugins.compose.tls); absent means the service has nothing to change.
    tls: dict[str, Any] = field(default_factory=dict)
    # The identity (or identities) this service signs in to the stack's query
    # engines with when the project turns on query sign-in
    # (phlo.plugins.compose.query_auth).
    query_identity: dict[str, Any] | list[dict[str, Any]] = field(default_factory=dict)
    # Set by a service that starts as root only to install the mounted project
    # and then runs as the host user on Linux, so files it writes there stay the
    # host's (``home``: the HOME it runs with). Execs into it run as that user too.
    host_identity: dict[str, Any] = field(default_factory=dict)
    # The orchestrator this service runs for. Such a service is a default only
    # while that orchestrator is the project's active one, so installing a
    # second orchestrator's package does not add its services to the stack.
    orchestrator: str | None = None
    # Declared by a query engine that checks passwords: where it reads the
    # stack's identities when query sign-in is on.
    query_auth: dict[str, Any] = field(default_factory=dict)
    # Generated file -> {setting in that file: phlo.yaml setting that controls it},
    # so a regeneration that discards a local edit can name the supported way.
    file_settings: dict[str, dict[str, str]] = field(default_factory=dict)
    # phlo.yaml settings this service suggests for a hardened stack, merged into
    # phlo.yaml by `phlo services init --secure` where the project has not set
    # them (for example an encryption-at-rest switch under ``env``).
    hardening: dict[str, Any] = field(default_factory=dict)
    # Overlays applied only when the project turns on a backup feature in
    # phlo.yaml (phlo.plugins.compose.backup), keyed by feature (``pitr``).
    backup: dict[str, Any] = field(default_factory=dict)
    # A service that runs outside the stack, such as a cloud bucket: it fills
    # roles (``provides``) and declares settings, but renders no container and
    # never becomes a dependency of the services that bind to it.
    external: bool = False
    # How people meet this service as a tool they can add or remove; None for the
    # parts a lakehouse needs and for helpers.
    tool: ToolCard | None = None
    # The web page it has of its own; None for one that only programs talk to.
    web_page: WebPage | None = None
    # What people can choose about this service in phlo.yaml.
    settings: tuple[SettingCard, ...] = ()
    # Computes ``provides`` from phlo.yaml for a provider whose role values are
    # project settings (an external bucket's location); see
    # phlo.plugins.discovery.service_roles.
    provides_generator: Callable[[Mapping[str, Any]], Mapping[str, Mapping[str, str]]] | None = (
        field(default=None, repr=False, compare=False)
    )

    def _check_reach(self) -> None:
        """Reject a definition that is unclear about who may reach the service."""
        if not isinstance(self.project_code_networks, list) or any(
            not isinstance(name, str) or name not in self.networks
            for name in self.project_code_networks
        ):
            raise ValueError(
                f"{self.name}: project_code_networks must name networks this service declares"
            )
        if not isinstance(self.internal, bool):
            raise ValueError(f"{self.name}: internal must be true or false")
        if not isinstance(self.carries_pages, bool):
            raise ValueError(f"{self.name}: carries_pages must be true or false")

    def _check_external(self) -> None:
        """An external service runs outside the stack: nothing to render or wait for."""
        if not isinstance(self.external, bool):
            raise ValueError(f"{self.name}: external must be true or false")
        if self.external and (self.image or self.build or self.compose or self.depends_on):
            raise ValueError(
                f"{self.name}: an external service runs outside the stack, so it declares "
                "no image, build, compose block or depends_on"
            )

    def __post_init__(self) -> None:
        """Reject conflicting topology declarations at the shared parsing boundary."""
        if not isinstance(self.name, str) or not re.fullmatch(
            r"[a-zA-Z0-9][a-zA-Z0-9_.-]*", self.name
        ):
            raise ValueError("Service identity must be a non-empty Compose service name")
        if not isinstance(self.depends_on, list) or any(
            not isinstance(name, str) or not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_.-]*", name)
            for name in self.depends_on
        ):
            raise ValueError(f"{self.name}: depends_on must be a list of service identities")
        if not isinstance(self.companion_of, list) or any(
            not isinstance(name, str) or not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_.-]*", name)
            for name in self.companion_of
        ):
            raise ValueError(f"{self.name}: companion_of must be a list of service identities")
        if self.enabled_by is not None and (
            not isinstance(self.enabled_by, str)
            or not re.fullmatch(r"[a-z][a-z0-9_]*(\.[a-z][a-z0-9_]*)*", self.enabled_by)
        ):
            raise ValueError(f"{self.name}: enabled_by must be a dotted phlo.yaml key")
        self._check_reach()
        self._check_external()
        if "depends_on" in self.compose:
            raise ValueError(f"{self.name}: declare dependencies only in top-level depends_on")
        if not isinstance(self.sign_in, list) or any(
            isinstance(port, bool) or not isinstance(port, int) or not 1 <= port <= 65535
            for port in self.sign_in
        ):
            raise ValueError(f"{self.name}: sign_in must be a list of container ports")
        if not isinstance(self.requires, list) or any(
            not isinstance(role, str) or not re.fullmatch(r"[a-z][a-z0-9_]*", role)
            for role in self.requires
        ):
            raise ValueError(f"{self.name}: requires must be a list of role names")
        if not isinstance(self.uses, list) or any(
            not isinstance(role, str) or not re.fullmatch(r"[a-z][a-z0-9_]*", role)
            for role in self.uses
        ):
            raise ValueError(f"{self.name}: uses must be a list of role names")
        if set(self.uses) & set(self.requires):
            raise ValueError(f"{self.name}: a role is either required or used, not both")
        if not isinstance(self.provides, dict) or any(
            not isinstance(role, str)
            or not re.fullmatch(r"[a-z][a-z0-9_]*", role)
            or not isinstance(values, dict)
            or any(not isinstance(key, str) or not isinstance(v, str) for key, v in values.items())
            for role, values in self.provides.items()
        ):
            raise ValueError(f"{self.name}: provides must map role names to string values")
        if not isinstance(self.client_of, list) or any(
            not isinstance(kind, str) or not re.fullmatch(r"[a-z][a-z0-9_]*", kind)
            for kind in self.client_of
        ):
            raise ValueError(f"{self.name}: client_of must be a list of client kinds")
        if not isinstance(self.client_settings, dict) or any(
            not isinstance(kind, str)
            or not re.fullmatch(r"[a-z][a-z0-9_]*", kind)
            or not isinstance(blocks, dict)
            or any(
                block not in ("environment", "secret_env")
                or not isinstance(values, dict)
                or any(
                    not isinstance(key, str) or not isinstance(value, str)
                    for key, value in values.items()
                )
                for block, values in blocks.items()
            )
            for kind, blocks in self.client_settings.items()
        ):
            raise ValueError(
                f"{self.name}: client_settings must map client kinds to environment "
                "and secret_env string values"
            )
        if isinstance(self.env_vars, dict):
            # Parsing every rotate declaration validates it.
            _ = self.rotations

    @property
    def ports(self) -> tuple[ServicePort, ...]:
        """Typed published ports from the package-owned Compose declaration."""
        return tuple(ServicePort.parse(value) for value in self.compose.get("ports", []))

    @property
    def rotations(self) -> dict[str, SecretRotation | None]:
        """Each generated secret this service declares, with how it is rotated.

        None means the service declares no way to rotate it. Secrets issued
        elsewhere (``generate: false``) are not phlo's to rotate and are left out.
        """
        result: dict[str, SecretRotation | None] = {}
        for name, config in self.env_vars.items():
            if not isinstance(config, dict) or not config.get("secret"):
                continue
            if config.get("generate", True) is False:
                continue
            value = config.get("rotate")
            result[name] = (
                None if value is None else SecretRotation.parse(f"{self.name}.{name}", value)
            )
        return result

    def validate_port_defaults(self) -> None:
        """Require published environment defaults to agree with the Compose projection."""
        for port in self.ports:
            if port.env_var is None:
                continue
            metadata = self.env_vars.get(port.env_var)
            if metadata is None or str(metadata.get("default")) != str(port.host_port):
                raise ValueError(
                    f"{self.name}: {port.env_var} default disagrees with compose.ports"
                )

    @property
    def label(self) -> str:
        """What the service is called in a list of steps."""
        return self.title or (self.tool.title if self.tool else self.name)

    @property
    def known_as(self) -> str:
        """What the service is called where it is named by itself."""
        titled = self.tool or self.web_page
        return (titled.title if titled else self.title) or self.name

    @classmethod
    def from_yaml(cls, path: Path) -> ServiceDefinition:
        """Load a service definition from a YAML file."""
        data = load_service_yaml(path)

        # A declared source_path is relative to the phlo package tree, not to
        # the YAML file itself; only an undeclared one defaults to sitting
        # beside the definition.
        if data.get("source_path"):
            phlo_root = Path(__file__).parent.parent.parent.parent
            source_path = phlo_root / data["source_path"]
        else:
            source_path = path.parent

        return cls(
            name=data["name"],
            description=data["description"],
            title=data.get("title"),
            category=data.get("category", "core"),
            version=data.get("version", "latest"),
            default=_runs_by_default(data),
            profile=data.get("profile"),
            depends_on=data.get("depends_on", []),
            image=data.get("image"),
            build=data.get("build"),
            compose=data.get("compose", {}),
            networks=data.get("networks", {}),
            secrets=data.get("secrets", {}),
            configs=data.get("configs", {}),
            secret_env=data.get("secret_env", {}),
            tls=data.get("tls", {}),
            query_identity=data.get("query_identity") or {},
            host_identity=data.get("host_identity") or {},
            orchestrator=data.get("orchestrator"),
            query_auth=data.get("query_auth") or {},
            backup=data.get("backup", {}),
            env_vars=data.get("env_vars", {}),
            unsupported_env=data.get("unsupported_env") or {},
            file_settings=data.get("file_settings") or {},
            hardening=data.get("hardening") or {},
            files=data.get("files", []),
            gitignore=data.get("gitignore", []),
            hooks=data.get("hooks", {}),
            dev=data.get("dev", {}),
            source_path=source_path,
            phlo_dev=data.get("phlo_dev", False),
            core=data.get("core", False),
            companion_of=data.get("companion_of", []),
            sign_in=data.get("sign_in", []),
            upgrade=ServiceUpgradePolicy.parse(data["name"], data.get("upgrade")),
            provides=data.get("provides") or {},
            requires=data.get("requires") or [],
            uses=data.get("uses") or [],
            client_settings=data.get("client_settings") or {},
            client_of=data.get("client_of") or [],
            enabled_by=data.get("enabled_by"),
            project_code_networks=data.get("project_code_networks") or [],
            internal=data.get("internal", False),
            regulated=RegulatedSupport.parse(data["name"], data.get("regulated")),
            carries_pages=data.get("carries_pages", False),
            external=data.get("external", False),
            tool=(tool := ToolCard.parse(data["name"], data.get("tool"))),
            web_page=WebPage.parse(data["name"], data.get("web_page"), tool),
            settings=SettingCard.parse_all(data["name"], data.get("settings")),
        )

    @classmethod
    def from_dict(cls, data: dict[str, Any], source_path: Path | None) -> ServiceDefinition:
        """Load a service definition from a dictionary."""
        if not isinstance(data, dict):
            raise ValueError("Service definition must be a mapping.")
        return cls(
            name=data["name"],
            description=data.get("description", ""),
            title=data.get("title"),
            category=data.get("category", "core"),
            version=data.get("version", "latest"),
            default=_runs_by_default(data),
            profile=data.get("profile"),
            depends_on=data.get("depends_on", []),
            image=data.get("image"),
            build=data.get("build"),
            compose=data.get("compose", {}),
            networks=data.get("networks", {}),
            secrets=data.get("secrets", {}),
            configs=data.get("configs", {}),
            secret_env=data.get("secret_env", {}),
            tls=data.get("tls", {}),
            query_identity=data.get("query_identity") or {},
            host_identity=data.get("host_identity") or {},
            orchestrator=data.get("orchestrator"),
            query_auth=data.get("query_auth") or {},
            backup=data.get("backup", {}),
            env_vars=data.get("env_vars", {}),
            unsupported_env=data.get("unsupported_env") or {},
            file_settings=data.get("file_settings") or {},
            hardening=data.get("hardening") or {},
            files=data.get("files", []),
            gitignore=data.get("gitignore", []),
            hooks=data.get("hooks", {}),
            dev=data.get("dev", {}),
            source_path=source_path,
            phlo_dev=data.get("phlo_dev", False),
            core=data.get("core", False),
            companion_of=data.get("companion_of", []),
            sign_in=data.get("sign_in", []),
            upgrade=ServiceUpgradePolicy.parse(data["name"], data.get("upgrade")),
            provides=data.get("provides") or {},
            requires=data.get("requires") or [],
            uses=data.get("uses") or [],
            client_settings=data.get("client_settings") or {},
            client_of=data.get("client_of") or [],
            enabled_by=data.get("enabled_by"),
            project_code_networks=data.get("project_code_networks") or [],
            internal=data.get("internal", False),
            regulated=RegulatedSupport.parse(data["name"], data.get("regulated")),
            carries_pages=data.get("carries_pages", False),
            external=data.get("external", False),
            tool=(tool := ToolCard.parse(data["name"], data.get("tool"))),
            web_page=WebPage.parse(data["name"], data.get("web_page"), tool),
            settings=SettingCard.parse_all(data["name"], data.get("settings")),
        )

    @classmethod
    def from_inline(cls, name: str, config: dict[str, Any]) -> ServiceDefinition:
        """Create a ServiceDefinition from inline config in phlo.yaml."""
        compose_keys = (
            "user",
            "container_name",
            "labels",
            "environment",
            "ports",
            "volumes",
            "command",
            "entrypoint",
            "healthcheck",
            "restart",
            "mem_limit",
            "mem_reservation",
            "cpus",
            "shm_size",
        )
        compose = {key: config[key] for key in compose_keys if key in config}

        return cls(
            name=name,
            description=config.get("description", f"Custom service: {name}"),
            title=config.get("title"),
            category="custom",
            default=True,
            depends_on=config.get("depends_on", []),
            image=config.get("image"),
            build=config.get("build"),
            compose=compose,
        )
