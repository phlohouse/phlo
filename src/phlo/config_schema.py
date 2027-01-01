"""
Infrastructure Configuration Schema

Pydantic models for phlo.yaml infrastructure section.
"""

from __future__ import annotations

import re
from typing import Annotated, Any, Literal
from urllib.parse import urlparse

from pydantic import (
    AnyHttpUrl,
    BaseModel,
    ConfigDict,
    Field,
    StrictBool,
    StringConstraints,
    TypeAdapter,
    field_validator,
    model_validator,
)

EnvironmentId = Annotated[str, StringConstraints(strict=True, pattern=r"^[a-z][a-z0-9_-]{0,62}$")]


class EnvironmentPreview(BaseModel):
    """Opt-in provider inputs; secrets stay in private files, never YAML values."""

    model_config = ConfigDict(extra="forbid", strict=True)
    catalog: str = Field(pattern=r"^[A-Za-z_][A-Za-z0-9_-]*$")
    catalog_file: str = Field(min_length=1)
    password_file: str = Field(min_length=1)


class EnvironmentTarget(BaseModel):
    """A deployed target, explicitly bound by the project operator."""

    model_config = ConfigDict(extra="forbid", strict=True)
    dagster_location: str = Field(min_length=1)
    nessie_ref: str = Field(min_length=1, pattern=r"^[A-Za-z0-9_.-]+$")
    compose_project: str | None = Field(default=None, pattern=r"^[a-z0-9][a-z0-9_-]*$")
    service_health_urls: dict[str, AnyHttpUrl] = Field(default_factory=dict, max_length=500)
    preview: EnvironmentPreview | None = None

    @model_validator(mode="after")
    def require_server_owned_health_urls(self) -> EnvironmentTarget:
        """Keep credentials and caller-controlled selectors out of probe URLs."""
        for url in self.service_health_urls.values():
            if url.username or url.password or url.query or url.fragment:
                raise ValueError(
                    "service health URLs cannot contain credentials, queries, or fragments"
                )
        return self


def validate_environment_targets(targets: dict[str, EnvironmentTarget]) -> None:
    """Reject aliases that could collapse isolation between deployed targets."""
    for field in ("dagster_location", "nessie_ref", "compose_project"):
        values = [getattr(target, field) for target in targets.values()]
        values = [value for value in values if value is not None]
        if len(values) != len(set(values)):
            raise ValueError(f"environment {field} values must be distinct")


class ApiAuthorizationConfig(BaseModel):
    """Authorization configuration for phlo-api."""

    model_config = ConfigDict(extra="forbid")

    backend: str | None = Field(
        default=None,
        description="Authorization backend capability name.",
    )
    mode: str | None = Field(
        default=None,
        description="Guard behavior when no authorization backend exists.",
    )

    @field_validator("backend")
    @classmethod
    def validate_backend(cls, value: str | None) -> str | None:
        """Validate backend names when provided."""
        if value is None:
            return value
        normalized = value.strip()
        if not normalized:
            raise ValueError("backend cannot be empty")
        return normalized

    @field_validator("mode")
    @classmethod
    def validate_mode(cls, value: str | None) -> str | None:
        """Validate supported authorization modes."""
        if value is None:
            return value
        normalized = value.strip().lower()
        if normalized not in {"optional", "required"}:
            raise ValueError("mode must be 'optional' or 'required'")
        return normalized


class ApiConfig(BaseModel):
    """Top-level phlo-api configuration."""

    model_config = ConfigDict(extra="forbid")

    authorization: ApiAuthorizationConfig | None = Field(
        default=None,
        description="Authorization settings for phlo-api.",
    )
    audit: bool = Field(
        default=False,
        description=(
            "Opt in to durable, tamper-evident audit of the API's access decisions "
            "(every denial and every permitted change) in any mode. Off by default; "
            "regulated mode turns it on too."
        ),
    )
    second_factor: bool = Field(
        default=False,
        description=(
            "Accept a signature, a rollback or a full refresh only from someone who signed in "
            "with a second factor, such as a code from their phone, in the last five minutes. "
            "Off by default; regulated mode turns it on too. It needs `jwt` sign-in through a "
            "provider that reports the second factor."
        ),
    )


class WapConfig(BaseModel):
    """Project-level write-audit-publish launch configuration.

    WAP is deliberately a project policy rather than a per-invocation switch:
    enabling it makes every phlo run or backfill branch-first.
    """

    model_config = ConfigDict(extra="forbid")

    enabled: bool = Field(
        default=False,
        description="Launch runs and backfills through the WAP GraphQL lifecycle.",
    )
    require_candidate_bound_checks: bool = Field(
        default=False,
        description="Require checks bound to the unchanged candidate hash before branch publication.",
    )
    require_approval: bool = Field(
        default=False,
        description=(
            "Hold every WAP publication until a person approves its candidate. "
            "Assets can also ask for this one at a time with approve=True."
        ),
    )
    strategy: Literal["branch", "snapshot"] = Field(
        default="branch",
        description=(
            "Staging strategy: 'branch' merges versioned-catalog branches (Nessie); "
            "'snapshot' promotes audited Iceberg snapshots through a release pointer "
            "(snapshot-promotion catalogues such as Polaris)."
        ),
    )
    job_name: str = Field(
        default="__ASSET_JOB",
        description="Dagster asset job used for WAP launches.",
    )
    repository_location_name: str | None = Field(
        default="phlo_dagster.framework.definitions",
        description=(
            "Code location WAP launches bind to. Left unset, the active orchestrator's "
            "own code location (this default on Dagster, airflow on Airflow)."
        ),
    )
    repository_name: str | None = Field(
        default="__repository__",
        description="Dagster repository selector for generated WAP launches.",
    )
    dagster_url: str | None = Field(
        default=None,
        description="Optional remote Dagster GraphQL endpoint used for WAP launches.",
    )

    @model_validator(mode="after")
    def validate_candidate_bound_checks(self) -> WapConfig:
        """Do not apply branch-hash evidence to snapshot-promotion catalogues."""
        if self.require_candidate_bound_checks and self.strategy != "branch":
            raise ValueError("Candidate-bound checks require branch WAP, not snapshot WAP")
        return self

    @model_validator(mode="after")
    def validate_require_approval(self) -> WapConfig:
        """Approval gates WAP publication, so it means nothing without WAP."""
        if self.require_approval and not self.enabled:
            raise ValueError(
                "wap.require_approval needs wap.enabled: true, because approval holds "
                "a WAP candidate before it is published"
            )
        return self

    @field_validator("job_name", "repository_location_name", "repository_name")
    @classmethod
    def validate_nonblank(cls, value: str | None) -> str | None:
        """Normalize optional selectors and reject empty required settings."""
        if value is None:
            return None
        normalized = value.strip()
        if not normalized:
            raise ValueError("WAP string settings cannot be empty")
        return normalized

    @field_validator("dagster_url")
    @classmethod
    def validate_dagster_url(cls, value: str | None) -> str | None:
        """Allow plaintext GraphQL only for local development endpoints."""
        if value is None:
            return None
        normalized = value.strip()
        parsed = urlparse(normalized)
        if (
            parsed.scheme not in {"http", "https"}
            or not parsed.hostname
            or parsed.username
            or parsed.password
            or parsed.query
            or parsed.fragment
            or parsed.path.rstrip("/") != "/graphql"
        ):
            raise ValueError("dagster_url must be an absolute HTTP(S) GraphQL endpoint")
        if parsed.scheme == "http" and parsed.hostname not in {"localhost", "127.0.0.1", "::1"}:
            raise ValueError("dagster_url must use HTTPS unless it targets localhost")
        return normalized

    @property
    def requires_access_token(self) -> bool:
        """Whether this endpoint is remote and must use explicit bearer authentication."""
        return self.dagster_url is not None and urlparse(self.dagster_url).hostname not in {
            "localhost",
            "127.0.0.1",
            "::1",
        }


# A Compose byte size such as 512m, 2g or 1.5GB.
ByteSize = Annotated[
    str,
    StringConstraints(strip_whitespace=True, pattern=r"(?i)^[0-9]+(\.[0-9]+)?\s?[kmgtp]?i?b?$"),
]


class LogRotationConfig(BaseModel):
    """Keep at most ``max_files`` container log files of ``max_size`` each."""

    model_config = ConfigDict(extra="forbid")

    max_size: ByteSize = Field(default="10m", description="Size at which a log file rotates.")
    max_files: int = Field(default=3, ge=1, strict=True, description="Log files kept.")


class ServiceLogRotationConfig(BaseModel):
    """Log rotation of one service; what it leaves out follows the whole stack."""

    model_config = ConfigDict(extra="forbid")

    max_size: ByteSize | None = Field(default=None, description="Size at which a log file rotates.")
    max_files: int | None = Field(default=None, ge=1, strict=True, description="Log files kept.")


class ServiceFileOverride(BaseModel):
    """Read a project-owned overlay or whole-file replacement."""

    model_config = ConfigDict(extra="forbid")

    source: str = Field(min_length=1, description="File path relative to the project root.")
    mode: Literal["merge", "replace"] = Field(
        default="merge", description="Merge YAML/JSON dictionaries or explicitly replace a file."
    )


class ServiceOverride(BaseModel):
    """User overrides for a service in phlo.yaml.

    Allows customizing installed service configurations without
    modifying the package's bundled service.yaml.

    Example in phlo.yaml:
        services:
          observatory:
            enabled: true
            ports:
              - "8080:3000"
            environment:
              DEBUG: "true"
          superset:
            enabled: false
    """

    model_config = ConfigDict(extra="forbid")

    enabled: bool = Field(
        default=True,
        description="Whether to include this service. Set to false to disable.",
    )
    ports: list[str] | None = Field(
        default=None,
        description="Port mappings to override (replaces package defaults).",
    )
    environment: dict[str, str] | None = Field(
        default=None,
        description="Environment variables to add/override (merged with package defaults).",
    )
    volumes: list[str] | None = Field(
        default=None,
        description="Volume mounts to add (appended to package defaults).",
    )
    extra_hosts: list[str] | None = Field(
        default=None,
        description="Compose host mappings to add or replace for this service.",
    )
    depends_on: list[str] | None = Field(
        default=None,
        description="Service dependencies to override (replaces package defaults).",
    )
    command: str | list[str] | None = Field(
        default=None,
        description="Container command override.",
    )
    files: dict[str, ServiceFileOverride] = Field(
        default_factory=dict,
        description="Project overrides keyed by provider-declared generated file destination.",
    )
    memory: ByteSize | Literal["unlimited"] | None = Field(
        default=None,
        description=(
            "Memory limit (e.g. 4g) replacing the package default; 'unlimited' removes it."
        ),
    )
    logging: ServiceLogRotationConfig | None = Field(
        default=None,
        description="Log rotation for this service; what it leaves out follows `infrastructure.logging`.",
    )
    authorization: ApiAuthorizationConfig | None = Field(
        default=None,
        description="Service-scoped authorization settings for phlo-api.",
    )

    @field_validator("extra_hosts")
    @classmethod
    def validate_extra_hosts(cls, value: list[str] | None) -> list[str] | None:
        """Require non-empty Docker Compose host-to-address mappings."""
        if value is None:
            return value
        for mapping in value:
            if not isinstance(mapping, str) or not mapping.strip():
                raise ValueError("extra_hosts mappings must be non-empty")
            host, separator, address = mapping.strip().partition("=")
            if not separator:
                host, separator, address = mapping.strip().partition(":")
            if not separator or not host.strip() or not address.strip():
                raise ValueError("extra_hosts entries must be Compose host mappings")
        return [mapping.strip() for mapping in value]


class InstalledServiceOverride(ServiceOverride):
    """An installed-package override cannot carry inline-only fields."""

    type: Literal["installed"] = "installed"


class InlineServiceOverride(ServiceOverride):
    """A project-defined container, never an installed-package override."""

    type: Literal["inline"] = "inline"
    image: str | None = Field(default=None, min_length=1)
    build: dict[str, Any] | None = None
    healthcheck: dict[str, Any] | None = None

    @model_validator(mode="after")
    def require_container_source(self) -> InlineServiceOverride:
        if self.image is None and not self.build:
            raise ValueError("inline service requires image or build")
        return self


type ServiceOverrideValue = Annotated[
    InstalledServiceOverride | InlineServiceOverride, Field(discriminator="type")
]


def parse_service_override(payload: dict[str, Any]) -> ServiceOverrideValue:
    """Adapt legacy installed overrides with an omitted type discriminator."""
    return TypeAdapter(ServiceOverrideValue).validate_python({"type": "installed", **payload})


class InfrastructureConfig(BaseModel):
    """Infrastructure configuration section from phlo.yaml."""

    model_config = ConfigDict(extra="forbid")

    container_backend: Literal["docker", "podman", "auto", "none"] = Field(
        default="docker",
        description=(
            "What `phlo services` runs services with. 'none': without containers, each "
            "service as a process on this machine (only services that support it)."
        ),
    )

    services: dict[str, ServiceOverride] = Field(
        default_factory=dict,
        description="Overrides for services, with the same keys as `services`; these win",
    )

    logging: LogRotationConfig | StrictBool = Field(
        default=True,
        description=(
            "Container log rotation for every service; false leaves the container "
            "engine's own logging configuration untouched."
        ),
    )

    memory_limits: StrictBool = Field(
        default=True,
        description=(
            "Apply the memory limit each service package declares; false removes them "
            "(services.<name>.memory still applies)."
        ),
    )

    record_service_events: StrictBool = Field(
        default=True,
        description=(
            "Keep a record of container exits, kills, memory kills and restarts while "
            "services are up, and learn what each service normally writes, so `phlo logs`, "
            "`phlo logs --run` and `phlo why` can show what is unusual; false turns the "
            "background recorder off."
        ),
    )


class CapabilityDefaultsConfig(BaseModel):
    """Provider selections are non-empty strings, not silently dropped values."""

    model_config = ConfigDict(extra="allow")
    defaults: dict[str, str] = Field(default_factory=dict)

    @field_validator("defaults")
    @classmethod
    def require_nonblank(cls, value: dict[str, str]) -> dict[str, str]:
        if any(not key.strip() or not name.strip() for key, name in value.items()):
            raise ValueError("capability defaults require non-empty names")
        return value


class AuthenticationConfig(BaseModel):
    """Selection plus opaque provider-owned authentication configuration."""

    model_config = ConfigDict(extra="allow")
    provider: str | None = Field(default=None, min_length=1)

    @field_validator("provider")
    @classmethod
    def normalize_provider(cls, value: str | None) -> str | None:
        if value is not None and not value.strip():
            raise ValueError("authentication.provider cannot be empty")
        return value.strip() if value is not None else None


class ProjectServices(BaseModel):
    """Installed/inline overrides and legacy service-selection lists."""

    enabled: list[str] | None = None
    disabled: list[str] | None = None
    overrides: dict[str, ServiceOverrideValue] = Field(default_factory=dict)

    @model_validator(mode="before")
    @classmethod
    def legacy_service_mapping(cls, value: Any) -> Any:
        if not isinstance(value, dict):
            return value
        if "overrides" in value:
            return value
        result = {key: value[key] for key in ("enabled", "disabled") if key in value}
        result["overrides"] = {
            name: {"type": "installed", **config} if isinstance(config, dict) else config
            for name, config in value.items()
            if name not in {"enabled", "disabled"}
        }
        return result


KernelNetwork = Literal["sealed", "lakehouse", "open"]
KERNEL_NETWORK_MODES: tuple[str, ...] = ("sealed", "lakehouse", "open")


class NotebooksConfig(BaseModel):
    """Notebook settings that belong to the project rather than one service."""

    model_config = ConfigDict(extra="forbid")

    kernel_network: KernelNetwork = Field(
        default="sealed",
        description=(
            "Network access for notebook kernel code. 'sealed': none. 'lakehouse': the "
            "stack's own services on the Compose network, not the internet. 'open': normal "
            "container network access."
        ),
    )


class BackupEncryptionConfig(BaseModel):
    """Server-side encryption requested for every uploaded backup object."""

    model_config = ConfigDict(extra="forbid")

    mode: Literal["sse-s3", "sse-kms"] = Field(
        description="'sse-s3': keys managed by the object store. 'sse-kms': a named KMS key."
    )
    key_id: str | None = Field(default=None, min_length=1, description="KMS key id for sse-kms.")

    @model_validator(mode="before")
    @classmethod
    def accept_bare_mode(cls, value: Any) -> Any:
        """Allow ``encryption: sse-s3`` as shorthand for ``encryption: {mode: sse-s3}``."""
        return {"mode": value} if isinstance(value, str) else value

    @model_validator(mode="after")
    def require_key_for_kms(self) -> BackupEncryptionConfig:
        if self.mode == "sse-kms" and not self.key_id:
            raise ValueError("backup.remote.encryption sse-kms needs a key_id")
        if self.mode == "sse-s3" and self.key_id:
            raise ValueError("backup.remote.encryption key_id applies only to sse-kms")
        return self


class BackupObjectLockConfig(BaseModel):
    """Object-lock retention applied to every uploaded backup object."""

    model_config = ConfigDict(extra="forbid")

    mode: Literal["governance", "compliance"] = "governance"
    days: int = Field(ge=1, le=36500, description="Retention in days from upload.")


class BackupRemoteConfig(BaseModel):
    """An S3-compatible destination for backup sets. Credentials never live here."""

    model_config = ConfigDict(extra="forbid")

    endpoint: str = Field(
        min_length=1,
        description="S3 endpoint URL or host:port. There is no default.",
    )
    bucket: str = Field(min_length=1)
    region: str | None = Field(default=None, min_length=1)
    prefix: str = Field(default="phlo-backups", description="Key prefix inside the bucket.")
    encryption: BackupEncryptionConfig | None = None
    object_lock: BackupObjectLockConfig | None = None


class BackupRetentionConfig(BaseModel):
    """Which backup sets pruning keeps. A set is kept when any rule keeps it."""

    model_config = ConfigDict(extra="forbid")

    keep_last: int | None = Field(
        default=None, ge=1, strict=True, description="Keep the newest N sets."
    )
    keep_days: int | None = Field(
        default=None, ge=1, strict=True, description="Keep every set younger than N days."
    )
    remote: bool = Field(
        default=False,
        strict=True,
        description="Also prune sets in backup.remote (object-locked sets stay until unlocked).",
    )

    @model_validator(mode="after")
    def require_a_rule(self) -> BackupRetentionConfig:
        if self.keep_last is None and self.keep_days is None:
            raise ValueError("backup.retention needs keep_last, keep_days or both")
        return self


class BackupPitrConfig(BaseModel):
    """Point-in-time recovery for databases whose service declares WAL archiving."""

    model_config = ConfigDict(extra="forbid")

    enabled: bool = Field(default=False, strict=True)

    @model_validator(mode="before")
    @classmethod
    def accept_bare_bool(cls, value: Any) -> Any:
        """Allow ``pitr: true`` as shorthand for ``pitr: {enabled: true}``."""
        return {"enabled": value} if isinstance(value, bool) else value


class BackupConfig(BaseModel):
    """Backup settings. Absent means backups stay in ``.phlo/backups``."""

    model_config = ConfigDict(extra="forbid")

    remote: BackupRemoteConfig | None = None
    schedule: str | None = Field(
        default=None,
        description="When phlo makes a backup, as a cron schedule on the project's clock. "
        "`phlo backup schedule enable` sets it.",
    )
    online: bool = Field(
        default=False,
        strict=True,
        description="Keep services running when they declare their state can be copied live.",
    )
    retention: BackupRetentionConfig | None = None
    pitr: BackupPitrConfig = Field(default_factory=BackupPitrConfig)

    @field_validator("schedule")
    @classmethod
    def validate_schedule(cls, value: str | None) -> str | None:
        return _cron_expression(value)


def _cron_expression(value: str | None) -> str | None:
    if value is None:
        return None
    from phlo.cron import CronError, parse

    try:
        return parse(value).expression
    except CronError as exc:
        raise ValueError(str(exc)) from exc


class TidyConfig(BaseModel):
    """Tidying every table on a schedule."""

    model_config = ConfigDict(extra="forbid")

    cron: str = Field(description="When to tidy, as five fields such as `0 4 * * 0`.")
    keep_days: int = Field(
        default=7,
        ge=1,
        strict=True,
        description=(
            "Old versions of a table younger than this stay, so you can still go back to them."
        ),
    )

    @field_validator("cron")
    @classmethod
    def valid_cron(cls, value: str) -> str:
        """Refuse a schedule that no orchestrator would run."""
        return _cron_expression(value) or value


#: In place of a cron expression: it does not run by itself.
NEVER = "never"


class LookIntoConfig(BaseModel):
    """Flo looks into new problems by itself."""

    model_config = ConfigDict(extra="forbid")

    after_minutes: int = Field(
        default=10,
        ge=0,
        le=1440,
        strict=True,
        description="How long a problem has to go on first, since many are over by themselves.",
    )
    most_a_day: int = Field(
        default=5, ge=1, le=1000, strict=True, description="How many problems it takes in a day."
    )


class MakeIssuesConfig(BaseModel):
    """phlo makes an issue about a problem that nobody takes."""

    model_config = ConfigDict(extra="forbid")

    tracker: str = Field(
        pattern=r"^[a-z][a-z0-9_-]{0,63}$",
        description="The issue tracker, such as `github` or `jira`.",
    )
    place: str = Field(
        min_length=1,
        max_length=512,
        description="The repository or project there, such as `acme/shop-data` or `DATA`.",
    )
    after_hours: int = Field(
        default=24,
        ge=0,
        le=8760,
        strict=True,
        description="How long a problem has to go on without anyone taking it.",
    )
    most_a_day: int = Field(
        default=5, ge=1, le=1000, strict=True, description="How many issues it makes in a day."
    )


class UpkeepConfig(BaseModel):
    """What phlo does by itself. Backups and tidying have their times in their own settings."""

    model_config = ConfigDict(extra="forbid")

    updates: str = Field(
        default="0 7 * * *",
        description=(
            "When phlo looks for a newer phlo, which it never installs by itself. It asks where "
            "the project gets its packages, and says nothing of the project there. `never` keeps "
            "it from looking."
        ),
    )

    old_data: str = Field(
        default="17 3 * * *",
        description=(
            "When phlo deletes the rows that are older than a table says it keeps them, with "
            "`retention`. A table that says nothing keeps all of its rows. `never` keeps phlo from "
            "deleting any by itself."
        ),
    )

    look_into: LookIntoConfig | None = Field(
        default=None,
        description=(
            "Has Flo look into each new problem, once. It changes nothing, and it never sees rows "
            "on such a look. `true` takes the usual numbers. It needs `assistant`."
        ),
    )
    make_issues: MakeIssuesConfig | None = Field(
        default=None,
        description=(
            "Makes an issue in GitHub or Jira about a problem that is still there after a while "
            "and that nobody took. The issue names the tables and times, and has no error text."
        ),
    )
    close_issues: bool = Field(
        default=False,
        description=(
            "Closes the issues that phlo made by itself when their problem is over, and says so "
            "there. It leaves the issues that people made alone."
        ),
    )

    @field_validator("look_into", mode="before")
    @classmethod
    def _or_just_true(cls, value: Any) -> Any:
        return {} if value is True else None if value is False else value

    @field_validator("updates", "old_data")
    @classmethod
    def _checked(cls, value: str) -> str:
        return value if value == NEVER else (_cron_expression(value) or NEVER)


class SchedulesConfig(BaseModel):
    """What runs by itself, and what phlo does when a run was missed."""

    model_config = ConfigDict(extra="forbid")

    cron: str | None = Field(
        default=None,
        description=(
            "When everything without a `cron` of its own runs: loads, models and exports, each "
            'after what it reads. `cron="never"` on an asset keeps it out. Absent means that '
            "only assets with a `cron` run by themselves."
        ),
    )
    catch_up_days: int = Field(
        default=7,
        ge=0,
        le=366,
        strict=True,
        description=(
            "How many days back a scheduled run looks for days that were missed, because the "
            "computer was off or a run failed, and loads them too. 0 loads only the latest day."
        ),
    )
    late_after_hours: float = Field(
        default=2,
        gt=0,
        description=(
            "How long after its scheduled time a table counts as late, if it was not loaded. A "
            "table with its own `freshness_hours` goes by those. Late tables raise an alert."
        ),
    )
    heartbeat: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)] | None = (
        Field(
            default=None,
            description=(
                "A URL that phlo requests every 5 minutes while schedules run. A service such as "
                "healthchecks.io then tells you when the requests stop. It may hold `${NAME}` "
                "references to project secrets."
            ),
        )
    )
    tidy: TidyConfig | None = Field(
        default=None,
        description=(
            "Joins the small files of every table and deletes its old versions on a schedule. "
            "`tidy: 0 4 * * 0` is enough. Absent means that phlo never does this by itself."
        ),
    )

    @field_validator("cron")
    @classmethod
    def valid_cron(cls, value: str | None) -> str | None:
        """Refuse a schedule that no orchestrator would run."""
        return _cron_expression(value)

    @field_validator("tidy", mode="before")
    @classmethod
    def tidy_shorthand(cls, value: Any) -> Any:
        """Accept ``tidy: <cron>`` for ``tidy: {cron: <cron>}``."""
        return {"cron": value} if isinstance(value, str) else value


class RetentionRuleConfig(BaseModel):
    """One table's retention policy in ``phlo.yaml``; the same keys as the decorator argument."""

    model_config = ConfigDict(extra="forbid")

    column: str
    keep: str
    snapshots: str | None = None
    store: str | None = None

    @model_validator(mode="after")
    def validate_policy(self) -> RetentionRuleConfig:
        """Reject a malformed policy when phlo.yaml loads, not on the first scheduled run."""
        from phlo.exceptions import PhloConfigError
        from phlo.retention.policy import normalize_retention

        try:
            normalize_retention(self.model_dump(exclude_none=True))
        except PhloConfigError as exc:
            raise ValueError(str(exc).splitlines()[0].split("): ", 1)[-1]) from exc
        return self


AlertEventKind = Literal[
    "run_failed",
    "check_failed",
    "problem_reported",
    "load_unusual",
    "approval_waiting",
    "backup_failed",
    "upkeep_failed",
    "service_unhealthy",
    "computer_low",
]
_ALERT_EVENT_KINDS: tuple[AlertEventKind, ...] = (
    "run_failed",
    "check_failed",
    "problem_reported",
    "load_unusual",
    "approval_waiting",
    "backup_failed",
    "upkeep_failed",
    "service_unhealthy",
    "computer_low",
)


class AlertsConfig(BaseModel):
    """Opt-in alerting: where alerts go and, optionally, which events raise one.

    ``alerts: <url>`` is the whole setting; a list sends to several places.
    A URL may hold ``${NAME}`` references to project secrets, so credentials
    stay out of phlo.yaml.
    """

    model_config = ConfigDict(extra="forbid")

    to: list[Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]] = Field(
        min_length=1,
        description="Destination URLs, such as a Slack incoming webhook or smtp:// server.",
    )
    events: list[AlertEventKind] = Field(
        default_factory=lambda: list(_ALERT_EVENT_KINDS),
        min_length=1,
        description="Events that raise an alert. Default: all of them.",
    )
    ignore_unusual_loads: list[
        Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]
    ] = Field(
        default_factory=list,
        description="Assets whose loads may have any size. `*` stands for any text.",
    )

    @model_validator(mode="before")
    @classmethod
    def shorthand(cls, value: Any) -> Any:
        """Accept ``alerts: <url>`` and ``alerts: [<url>, ...]`` for ``alerts: {to: ...}``."""
        if isinstance(value, str | list):
            return {"to": value}
        return value

    @field_validator("to", mode="before")
    @classmethod
    def one_url(cls, value: Any) -> Any:
        """Accept a single URL for ``to``."""
        return [value] if isinstance(value, str) else value


_DESTINATION_NAME = r"^[a-z0-9][a-z0-9_-]{0,62}$"


class ExportDestinationConfig(BaseModel):
    """One named place to deliver exports to, such as a client's bucket or SFTP server.

    ``to`` is the destination URL (``s3://bucket/prefix``, ``sftp://host/dir``,
    ``postgresql://host/db``, ...); an installed export destination recognises
    it. ``layout`` chooses immutable run folders (``runs``) or one folder
    replaced on every run (``latest``). Every other key is passed to the
    destination, which documents and checks it. Values may hold ``${NAME}``
    references to project secrets.
    """

    model_config = ConfigDict(extra="allow")

    to: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]
    layout: Literal["runs", "latest"] = "runs"

    @model_validator(mode="before")
    @classmethod
    def shorthand(cls, value: Any) -> Any:
        """Accept ``<name>: <url>`` for ``<name>: {to: <url>}``."""
        return {"to": value} if isinstance(value, str) else value

    def options(self) -> dict[str, Any]:
        """The destination's own keys: everything except ``to`` and ``layout``."""
        return dict(self.model_extra or {})


class TableExportConfig(BaseModel):
    """One table to write to a file, and send to named destinations."""

    model_config = ConfigDict(extra="forbid")

    table: Annotated[str, StringConstraints(pattern=r"^[^\s./]+(\.[^\s./]+){1,2}$")] = Field(
        description="The table to read, as `schema.table`."
    )
    columns: list[Annotated[str, StringConstraints(min_length=1)]] = Field(
        default_factory=list, description="The columns to write, in order. Absent means all."
    )
    to: list[Annotated[str, StringConstraints(pattern=_DESTINATION_NAME)]] = Field(
        default_factory=list,
        description=(
            "Names under `exports.destinations` to send it to, or `postgres` for the project's own "
            "PostgreSQL, which PostgREST and Hasura read. One name needs no list."
        ),
    )
    file: Annotated[str, StringConstraints(pattern=r"^[^\s/\\]+\.(csv|parquet)$")] | None = Field(
        default=None,
        description=(
            "The file's name, ending in `.csv` or `.parquet`. Absent means the table's name, as "
            "CSV, or as Parquet when it only goes to databases, which keeps the column types."
        ),
    )
    cron: str | None = Field(
        default=None,
        description='When to run, if not on `schedules.cron`. `"never"` means only by hand.',
    )

    @model_validator(mode="before")
    @classmethod
    def shorthand(cls, value: Any) -> Any:
        """Accept ``<name>: <table>`` for ``<name>: {table: <table>}``."""
        return {"table": value} if isinstance(value, str) else value

    @field_validator("to", mode="before")
    @classmethod
    def one_name(cls, value: Any) -> Any:
        """Accept a single destination name for ``to``."""
        return [value] if isinstance(value, str) else value

    @field_validator("cron")
    @classmethod
    def valid_cron(cls, value: str | None) -> str | None:
        """Refuse a schedule that no orchestrator would run."""
        return value if value == "never" else _cron_expression(value)


class ExportsConfig(BaseModel):
    """Files that leave the stack: tables to export, and the places to send them.

    ``tables`` exports a table without code. An export with its own code is an
    ``@phlo.export``. Both name the destinations they deliver to, and the
    connection details live here, so the same project delivers to each client's
    own place in each environment.
    """

    model_config = ConfigDict(extra="forbid")

    destinations: dict[
        Annotated[str, StringConstraints(pattern=_DESTINATION_NAME)], ExportDestinationConfig
    ] = Field(default_factory=dict, description="Destination name -> where and how to deliver.")
    tables: dict[
        Annotated[str, StringConstraints(pattern=_DESTINATION_NAME)], TableExportConfig
    ] = Field(default_factory=dict, description="Export name -> the table to write to a file.")


_CONNECTION_NAME = r"^[a-z][a-z0-9_]{0,62}$"


class ConnectionEntryConfig(BaseModel):
    """One database outside the stack that pipelines read from or write to.

    ``type`` names an installed connection type (``snowflake``, ``bigquery``,
    ``databricks``, ...); every other key is that type's own setting, which
    the type documents and checks. Values may hold ``${NAME}`` references to
    project secrets, which is where credentials go. ``sling`` holds extra
    Sling connection properties, passed through as written.
    """

    model_config = ConfigDict(extra="allow")

    type: Annotated[
        str,
        StringConstraints(strip_whitespace=True, min_length=1, pattern=r"^[a-z0-9][a-z0-9_-]*$"),
    ] = Field(description="Installed connection type, such as `snowflake`.")
    sling: dict[str, Any] = Field(
        default_factory=dict,
        description="Extra Sling connection properties, such as `use_bulk: false`.",
    )

    def settings(self) -> dict[str, Any]:
        """The type's own keys: everything except ``type`` and ``sling``."""
        return dict(self.model_extra or {})


class SecretsConfig(BaseModel):
    """Opt-in external secret manager for the project's generated credentials.

    Absent means the secrets stay in the project (``.phlo/secrets/.env``, or
    encrypted in ``.phlo/secrets.sops.env``). ``provider`` names an installed
    secret backend; the other keys are that backend's own settings.
    """

    model_config = ConfigDict(extra="allow")

    provider: Annotated[
        str,
        StringConstraints(strip_whitespace=True, min_length=1, pattern=r"^[a-z0-9][a-z0-9_-]*$"),
    ] = Field(
        description="Installed secret backend that holds the secrets, such as `openbao`; "
        "`phlo secrets use <provider>` moves them there.",
    )


class ObjectStoreConfig(BaseModel):
    """Opt-in object store outside the stack, such as a cloud bucket.

    Absent means the stack runs its own object store (MinIO by default).
    ``provider`` names an installed object store provider and ``location`` the
    bucket (and optional prefix) phlo keeps tables and staged files under; the
    other keys are that provider's own settings. Credentials never go here: set
    them with ``phlo secrets set``.
    """

    model_config = ConfigDict(extra="allow")

    provider: Annotated[
        str,
        StringConstraints(strip_whitespace=True, min_length=1, pattern=r"^[a-z0-9][a-z0-9_-]*$"),
    ] = Field(
        description="Installed object store provider, such as `s3`; "
        "`phlo init --object-store <url>` records it.",
    )
    location: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)] = Field(
        description="Bucket URL phlo keeps its data under, such as `s3://acme-lake/phlo`.",
    )


class TlsConfig(BaseModel):
    """Opt-in TLS for traffic inside the generated stack (off by default)."""

    model_config = ConfigDict(extra="forbid")

    enabled: bool = Field(
        default=False,
        strict=True,
        description=(
            "Generate a local CA and per-service certificates in .phlo/certs and serve "
            "PostgreSQL, MinIO, Nessie and Trino over TLS, with the stack's clients "
            "verifying them. `phlo services init --tls` records this."
        ),
    )


class QueryUserConfig(BaseModel):
    """A query user that is not a service: a person, BI tool or downstream consumer."""

    model_config = ConfigDict(extra="forbid")

    user: str = Field(
        pattern=r"^[a-z0-9][a-z0-9_.-]*$", description="User name the client signs in with."
    )
    access: Literal["read", "write"] = Field(
        description="read: SELECT only; write: everything. access_policies narrow it further."
    )
    password: str | None = Field(
        default=None,
        pattern=r"^[A-Z][A-Z0-9_]*$",
        description=(
            "Secret holding the generated password; defaults to QUERY_USER_<USER>_PASSWORD. "
            "Read it with `phlo secrets get`."
        ),
    )


class QueryPersonConfig(BaseModel):
    """A person who signs in to the query engines through the identity provider."""

    model_config = ConfigDict(extra="forbid")

    user: str = Field(
        pattern=r"^[a-z0-9][a-z0-9_.@+-]*$",
        description="The user name the identity provider's token gives them (see `principal`).",
    )
    access: Literal["read", "write"] = Field(
        description="read: SELECT only; write: everything. access_policies narrow it further."
    )


class QueryIdentityProviderConfig(BaseModel):
    """People sign in to the query engines through the stack's identity provider."""

    model_config = ConfigDict(extra="forbid")

    enabled: bool = Field(
        default=False,
        strict=True,
        description=(
            "Query engines that support it also accept the identity provider oauth2-proxy "
            "uses (OAUTH2_PROXY_OIDC_ISSUER_URL, client ID and secret): people through the "
            "browser or the Trino CLI's --external-authentication, tools with its tokens."
        ),
    )
    principal: str = Field(
        default="email",
        pattern=r"^[A-Za-z_][A-Za-z0-9_]*$",
        description="The token claim that names the user.",
    )
    discovery: bool = Field(
        default=False,
        strict=True,
        description=(
            "Read the provider's endpoints from its discovery document, which the query "
            "engine must reach at the issuer URL. Off: they come from OAUTH2_PROXY_LOGIN_URL, "
            "OAUTH2_PROXY_REDEEM_URL and OAUTH2_PROXY_OIDC_JWKS_URL, which "
            "`phlo services init --auth` sets for the local provider."
        ),
    )
    people: list[QueryPersonConfig] = Field(
        default_factory=list,
        description=(
            "Who may query and with what access. Anyone else who signs in may do nothing."
        ),
    )


class QueryAuthConfig(BaseModel):
    """Opt-in sign-in for the stack's query engines (off by default)."""

    model_config = ConfigDict(extra="forbid")

    enabled: bool = Field(
        default=False,
        strict=True,
        description=(
            "Query engines that check passwords accept only the identities the stack's "
            "services declare, each with a generated password and read or write access. "
            "Needs `tls`. `phlo services init --query-auth` records both."
        ),
    )
    users: list[QueryUserConfig] = Field(
        default_factory=list,
        description=(
            "Query users that are not services, each with its own generated password, "
            "signed in like a service identity."
        ),
    )
    identity_provider: QueryIdentityProviderConfig = Field(
        default_factory=QueryIdentityProviderConfig,
        description="Opt-in single sign-on for people through the stack's identity provider.",
    )


class ConnectConfig(BaseModel):
    """How tools outside the stack connect to it (``phlo connect``)."""

    model_config = ConfigDict(extra="forbid")

    reader: bool = Field(
        default=False,
        strict=True,
        description=(
            "Give the query engines a read-only identity (phlo-reader) with a generated "
            "password, for BI tools and other clients outside the stack. Needs `query_auth`; "
            "`phlo connect --reader on` records it."
        ),
    )
    catalog: bool = Field(
        default=False,
        strict=True,
        description=(
            "Run a read-only Iceberg REST catalogue (nessie-reader) for engines outside "
            "the stack, which also gives them an object store address they can reach. "
            "`phlo connect --catalog on` records it."
        ),
    )
    host: str | None = Field(
        default=None,
        pattern=r"^[A-Za-z0-9]([A-Za-z0-9.-]{0,251}[A-Za-z0-9])?$",
        description=(
            "Host name tools use to reach the stack. Empty means localhost, where "
            "the stack publishes its ports unless `--publish-all-interfaces` is used."
        ),
    )


class PromotionEnvironments(BaseModel):
    """Cross-environment promotion roles, independent of environment names."""

    model_config = ConfigDict(extra="forbid", strict=True)
    source_environment: EnvironmentId
    target_environment: EnvironmentId


class ChangesConfig(BaseModel):
    """How a change to a model, made in Observatory, goes live."""

    model_config = ConfigDict(extra="forbid", strict=True)
    review: Literal["optional", "required"] = Field(
        default="optional",
        description=(
            "`required` lets a change go live only after someone else approved exactly that text."
        ),
    )
    commit: bool = Field(
        default=False,
        description="Commit the changed files to the project's git repository when they go live.",
    )


class TerminalConfig(BaseModel):
    """Terminals in Observatory."""

    model_config = ConfigDict(extra="forbid", strict=True)
    enabled: bool = Field(
        default=False,
        description=(
            "Lets administrators open a shell on this computer from Observatory, as the person "
            "who started phlo. Only `phlo settings set` or this file turns it on, not a page."
        ),
    )


#: What happens when an agent asks for an action: it runs, a person decides, or it is refused.
AgentLevel = Literal["auto", "ask", "never"]


class AgentsConfig(BaseModel):
    """What agents may do without a person, by action."""

    model_config = ConfigDict(extra="forbid", strict=True)
    actions: dict[
        Annotated[str, StringConstraints(pattern=r"^[a-z][a-z0-9_.]{0,127}$")], AgentLevel
    ] = Field(
        default_factory=dict,
        description=(
            "`auto` runs an action at once, `ask` waits until a person approves it in "
            "Observatory, and `never` refuses it. An action that is not here is `ask`."
        ),
    )


class AssistantConfig(BaseModel):
    """The language models that Observatory may ask, and what they may be shown."""

    model_config = ConfigDict(extra="forbid", strict=True)
    enabled: bool = Field(
        default=False,
        description="Turns on Flo, the AI helper, and the drafts of descriptions, SQL, models and metrics.",
    )
    provider: str = Field(
        default="own",
        pattern=r"^[a-z][a-z0-9_-]{0,63}$",
        description=(
            "Who writes SQL and drafts: `own` for a server that speaks OpenAI's chat completions, such as "
            "Ollama or vLLM, `openai`, `anthropic`, or one that another package adds."
        ),
    )
    address: str = Field(
        default="",
        max_length=2000,
        description=(
            "Where your own server is, as the computer that runs phlo opens it, such as "
            "`http://localhost:11434/v1`. A hosted provider needs none."
        ),
    )
    model: str = Field(
        default="", max_length=200, description="The model that writes SQL and drafts."
    )
    chat_provider: str = Field(
        default="",
        pattern=r"^([a-z][a-z0-9_-]{0,63})?$",
        description=(
            "Who answers in the chat: a hosted provider, such as `openai` or `anthropic`. Empty "
            "means `provider` when that is hosted, and no chat when it is a server of your own."
        ),
    )
    chat_model: str = Field(
        default="",
        max_length=200,
        description=(
            "The model that answers in the chat. Empty means `model`, when both have the same "
            "provider."
        ),
    )
    show_rows: bool = Field(
        default=False,
        description=(
            "Lets the model see rows that the person asking may read. Hidden columns stay hidden."
        ),
    )
    show_errors: bool = Field(
        default=False, description="Lets the model see the error of a failed run or query."
    )
    show_logs: bool = Field(
        default=False, description="Lets the model see the last lines of a failed run's log."
    )
    show_files: bool = Field(
        default=True,
        description=(
            "Lets the chat read the project's code and settings files for someone who may change "
            "the project. Files that can hold secrets stay closed."
        ),
    )
    search_web: bool = Field(
        default=True,
        description=(
            "Lets the chat search the web and read pages there, with the search of its own "
            "`chat_provider`. It sends a question and no rows. After it saw rows, errors or logs, a "
            "person reads each question first."
        ),
    )
    send_texts: bool = Field(
        default=False,
        description=(
            "Lets the `ai_` functions in SQL send texts from your rows to a hosted `provider`, or "
            "to an `address` on the internet. A server on this computer or its own network gets them "
            "without this."
        ),
    )
    most_texts: int = Field(
        default=1000,
        ge=1,
        le=30_000,
        description=(
            "The most new texts that one query or model may ask about with the `ai_` functions. "
            "With more, it is refused before anything is asked."
        ),
    )
    monthly_limit: int = Field(
        default=0,
        ge=0,
        description=(
            "The most tokens a month, read and written together. A token is about three "
            "quarters of a word. 0 means no limit."
        ),
    )
    keep_days: int = Field(
        default=90,
        ge=1,
        le=3650,
        description=(
            "Days that phlo keeps chats, the record of what the model was sent, and an answer of "
            "an `ai_` function that nothing uses."
        ),
    )

    @field_validator("address")
    @classmethod
    def _is_a_web_address(cls, value: str) -> str:
        if value and not re.fullmatch(r"https?://\S+", value):
            raise ValueError(
                "an address starts with http:// or https://, such as http://localhost:11434/v1"
            )
        return value


class HostConfig(BaseModel):
    """The machine away from here that the project runs on, which sleeps between its loads."""

    model_config = ConfigDict(extra="forbid", strict=True)

    provider: str = Field(
        pattern=r"^[a-z][a-z0-9_-]{0,63}$", description="Who runs the machine, such as `fly`."
    )
    name: str = Field(
        pattern=r"^[a-z][a-z0-9-]{1,50}[a-z0-9]$", description="What the machine is called there."
    )
    region: str = Field(pattern=r"^[a-z0-9-]{2,32}$", description="Where the machine is.")
    size: str = Field(
        pattern=r"^[a-z0-9.-]{2,64}$",
        description="The provider's name for its processors.",
    )
    memory_mb: int = Field(default=2048, ge=1024, description="Its memory, in megabytes.")
    disk_gb: int = Field(default=5, ge=2, le=500, description="Its disk, in gigabytes.")
    wake: list[str] = Field(
        default_factory=list,
        description="Times to be awake besides those of the schedules and the backup, each as "
        "five fields such as `0 */4 * * *`. A watched source is only looked at while it is awake.",
    )

    awake: list[str] = Field(
        default_factory=list,
        description="Hours to stay awake for the people it is shared with, whose visit cannot wake "
        "it. Each names every minute of them, as five fields: `* 9-17 * * 1-5` is from 9:00 until "
        "18:00 on weekdays.",
    )

    @field_validator("wake", "awake")
    @classmethod
    def valid_times(cls, value: list[str]) -> list[str]:
        """Refuse a time that never comes."""
        return [_cron_expression(item) or item for item in value]


class PortsConfig(BaseModel):
    """Host port allocation and proxy exposure settings for the project."""

    model_config = ConfigDict(extra="forbid")
    # Uniform offset added to every service's default host port (0..50000).
    offset: int = Field(default=0, strict=True, ge=0, le=50000)
    # Automatically pick free host ports for colliding services during init.
    auto: bool = Field(default=False, strict=True)
    # When Traefik is enabled, omit direct host ports for Traefik-routed HTTP services.
    proxy_only: bool = Field(default=False, strict=True)
    # Serve containerized web UIs via the shared host name proxy (<service>.<project>.phlo.localhost).
    shared_names: bool = Field(default=False, strict=True)


class ProjectConfig(BaseModel):
    """One parse of core-owned phlo.yaml fields; extension blocks remain opaque."""

    model_config = ConfigDict(extra="allow")
    name: str | None = None
    # Variables for phlo and its services, by name.
    env: dict[str, Any] | None = None
    # Host port allocation and proxy exposure settings.
    ports: PortsConfig = Field(default_factory=PortsConfig)
    # Whose midnight starts a day, and whose clock schedules go by.
    timezone: str = "UTC"
    # What runs by itself, and what happens after a run was missed.
    schedules: SchedulesConfig = Field(default_factory=SchedulesConfig)
    # When phlo does its own jobs, apart from the runs of the orchestrator.
    upkeep: UpkeepConfig = Field(default_factory=UpkeepConfig)
    infrastructure: InfrastructureConfig = Field(default_factory=InfrastructureConfig)
    services: ProjectServices = Field(default_factory=ProjectServices)
    capabilities: CapabilityDefaultsConfig = Field(default_factory=CapabilityDefaultsConfig)
    authentication: AuthenticationConfig | None = None
    api: ApiConfig | None = None
    wap: WapConfig = Field(default_factory=WapConfig)
    notebooks: NotebooksConfig = Field(default_factory=NotebooksConfig)
    backup: BackupConfig = Field(default_factory=BackupConfig)
    # The machine of `phlo host add`. Absent, `phlo deploy` changes the project in this folder.
    host: HostConfig | None = None
    # Table name -> retention policy, for tables phlo did not create. Absent
    # means no table-level retention is configured here.
    retention: dict[str, RetentionRuleConfig] = Field(default_factory=dict)

    # The process on this machine that restarts and changes services when Observatory
    # asks; false keeps it off, and those pages then show the command instead.
    helper: bool = Field(default=True, strict=True)
    # Observatory and the tools of a puddle also by name, such as
    # http://observatory.phlo.localhost. The helper serves them; false keeps that off.
    names: bool = Field(default=True, strict=True)
    # How a change to a model goes live.
    changes: ChangesConfig = Field(default_factory=ChangesConfig)
    # A shell on this machine from a page. Off, because it can do all that its owner can.
    terminal: TerminalConfig = Field(default_factory=TerminalConfig)
    # A language model that helps in Observatory. Off, and shown no rows, errors or logs.
    assistant: AssistantConfig = Field(default_factory=AssistantConfig)
    # What agents may do without a person. Without exceptions, a person approves every change.
    agents: AgentsConfig = Field(default_factory=AgentsConfig)
    # Opt-in alerting; absent means phlo sends no alerts.
    alerts: AlertsConfig | None = None
    # Opt-in external secret manager; absent keeps secrets in the project.
    secrets: SecretsConfig | None = None
    # Opt-in object store outside the stack; absent runs the bundled one.
    object_store: ObjectStoreConfig | None = None
    # Opt-in export delivery destinations; absent means exports stay local.
    exports: ExportsConfig | None = None
    # Databases outside the stack (warehouses) that pipelines read or write,
    # by name; absent means none.
    connections: dict[
        Annotated[str, StringConstraints(pattern=_CONNECTION_NAME)], ConnectionEntryConfig
    ] = Field(default_factory=dict)
    tls: TlsConfig = Field(default_factory=TlsConfig)
    query_auth: QueryAuthConfig = Field(default_factory=QueryAuthConfig)
    connect: ConnectConfig = Field(default_factory=ConnectConfig)
    regulated: bool | None = Field(default=None, strict=True)
    # The phlo.yaml format (phlo.config.migrations); absent means format 1.
    format_version: int | None = Field(default=None, strict=True, ge=1)
    environments: dict[EnvironmentId, EnvironmentTarget] = Field(default_factory=dict)
    default_environment: EnvironmentId | None = None
    promotion: PromotionEnvironments | None = None

    @field_validator("env")
    @classmethod
    def names_as_phlo_reads_them(cls, value: dict[str, Any] | None) -> dict[str, Any] | None:
        """Refuse a phlo setting in lower case: it would count nowhere."""
        for name in value or {}:
            if name != name.upper() and name.upper().startswith("PHLO_"):
                raise ValueError(f"write {name.upper()} instead of {name}: upper case counts")
        return value

    @model_validator(mode="before")
    @classmethod
    def reject_removed_regulated_mode(cls, value: Any) -> Any:
        """Fail closed instead of silently dropping a removed regulated-mode key."""
        if isinstance(value, dict) and "regulated_mode" in value:
            raise ValueError(
                "'regulated_mode' was removed in 0.19.0; use 'regulated' instead "
                "(`phlo migrate config --write` renames it)"
            )
        return value

    @model_validator(mode="after")
    def one_object_store_choice(self) -> ProjectConfig:
        """Refuse an object store provider that disagrees with the capability default."""
        chosen = self.capabilities.defaults.get("object_store")
        if self.object_store is not None and chosen and chosen != self.object_store.provider:
            raise ValueError(
                "capabilities.defaults.object_store and object_store.provider name different "
                "providers; keep only object_store.provider"
            )
        return self

    @model_validator(mode="after")
    def validate_environments(self) -> ProjectConfig:
        """Validate the default against the same configured target map."""
        validate_environment_targets(self.environments)
        if (
            self.default_environment is not None
            and self.default_environment not in self.environments
        ):
            raise ValueError("default_environment must name a configured environment")
        if self.promotion is not None:
            source, target = self.promotion.source_environment, self.promotion.target_environment
            if source == target or not {source, target} <= self.environments.keys():
                raise ValueError("promotion requires two distinct configured environments")
        return self

    @field_validator("timezone")
    @classmethod
    def known_timezone(cls, value: str) -> str:
        """Refuse a name that not every machine and container would find."""
        from phlo.timezones import check_timezone

        return check_timezone(value)

    @field_validator("connections")
    @classmethod
    def connection_names_leave_phlo_alone(
        cls, value: dict[str, ConnectionEntryConfig]
    ) -> dict[str, ConnectionEntryConfig]:
        """Keep ``phlo_*`` for the stack's own connections (``PHLO_POSTGRES``, ...)."""
        taken = sorted(name for name in value if name.startswith("phlo_"))
        if taken:
            raise ValueError(
                f"connection name(s) {', '.join(taken)} start with phlo_, which names the "
                "stack's own connections; choose another name"
            )
        return value

    @field_validator("wap", "schedules", mode="before")
    @classmethod
    def empty_block(cls, value: Any) -> Any:
        return {} if value is None else value
