"""Typed, fresh process overrides for configuration resolved by runtime consumers.

These values do not load dotenv files. Safe scalar/list parsing belongs here;
consumers combine overrides with YAML, explicit arguments and deployment defaults.
JSON wire contracts retain their operation-local validators and error boundaries.
An empty override is not the same as an absent override. Never cache these
models across environment changes: ``get_process_settings`` builds them once per
environment generation (see ``phlo.config.source_cache``), which is as fresh as
building them on every call.
"""

from __future__ import annotations

from typing import Annotated

from pydantic import AliasChoices, Field, SecretStr, ValidationInfo, field_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict

from phlo.config.process_base import ProcessOverrides as ProcessOverrides
from phlo.config.process_base import ProjectRootProcessSettings, process_override
from phlo.config.source_cache import per_environment


class CoreProcessSettings(ProjectRootProcessSettings):
    """Read core process overrides without replacing contextual consumer fallbacks."""

    phlo_authz_token: SecretStr | None = Field(
        None,
        validation_alias="PHLO_AUTHZ_TOKEN",
        description="Token with which `phlo authz verify` asks a running service what it allows. Phlo does not keep it.",
    )

    phlo_private_run: bool = Field(
        False,
        validation_alias="PHLO_PRIVATE_RUN",
        description="Set by phlo for a run on a private copy of the lake; such a run alerts nobody.",
    )

    phlo_host_address: str | None = Field(
        None,
        validation_alias="PHLO_HOST_ADDRESS",
        description="Set by phlo in a container: the name under which it reaches the computer it runs on.",
    )

    phlo_hosted: bool = Field(
        False,
        validation_alias="PHLO_HOSTED",
        description="Set by phlo on a machine of `phlo host add`: the services are beside phlo there, also when the machine is a container.",
    )

    phlo_asked_by: str | None = Field(
        None,
        validation_alias="PHLO_ASKED_BY",
        description="Set by phlo for a command that it sends to a machine of `phlo host add`: who asked for it.",
    )

    @property
    def phlo_environment(self) -> str | None:
        """Project the core Settings declaration without its logging fallbacks."""
        from phlo.config.settings import Settings

        return process_override(Settings, "phlo_environment")

    @property
    def phlo_project(self) -> str | None:
        """Project the core Settings declaration without loading dotenv."""
        from phlo.config.settings import Settings

        return process_override(Settings, "phlo_project")

    @property
    def api_database_url(self) -> str | None:
        """The PostgreSQL database phlo-api keeps its own records in, if it has one."""
        return self.phlo_api_db_url or self.phlo_run_evidence_db_url

    @property
    def phlo_lineage_db_url(self) -> str | None:
        """Read only the namespaced shared database alias for the fallback chain."""
        return process_override(
            LineageDatabaseSettings, "lineage_db_url", alias="PHLO_LINEAGE_DB_URL"
        )

    phlo_observatory_environment: str | None = Field(
        None,
        validation_alias="PHLO_OBSERVATORY_ENVIRONMENT",
        description="The environment, prod or staging, whose failed runs Dagster reports.",
    )
    phlo_maintenance_policy_path: str | None = Field(
        None,
        validation_alias="PHLO_MAINTENANCE_POLICY_PATH",
        description="File with the maintenance policy. Without it, maintenance_policy.yaml.",
    )
    phlo_service_nonce_db_url: str | None = Field(
        None,
        validation_alias="PHLO_SERVICE_NONCE_DB_URL",
        description="Database that stops a service request from being used twice. Without it, Phlo uses PHLO_RUN_EVIDENCE_DB_URL.",
    )
    phlo_authentication_provider: str | None = Field(
        None,
        validation_alias="PHLO_AUTHENTICATION_PROVIDER",
        description="The way people sign in: static, proxy, service_token, jwt, or one from a package. If phlo.yaml names one too, it must be the same.",
    )
    phlo_authorization_backend: str | None = Field(
        None,
        validation_alias="PHLO_AUTHORIZATION_BACKEND",
        description="The package that decides who may do what. If phlo.yaml names one too, it must be the same.",
    )
    phlo_authorization_mode: str | None = Field(
        None,
        validation_alias="PHLO_AUTHORIZATION_MODE",
        description="Whether the API checks permissions. Wins over phlo.yaml. With optional, production runs without them, and Phlo warns once.",
    )
    phlo_auth_dev_mode: bool | None = Field(
        None,
        validation_alias="PHLO_AUTH_DEV_MODE",
        description="With 1, true or yes, signs everyone in as a fixed test user. Wins over phlo.yaml. Phlo warns loudly if you use it in production.",
    )
    phlo_auth_static_enabled: bool | None = Field(
        None,
        validation_alias="PHLO_AUTH_STATIC_ENABLED",
        description="Turns sign-in with a fixed list of users on (true) or off (false). Wins over phlo.yaml. To choose it, set PHLO_AUTHENTICATION_PROVIDER or authentication.provider in phlo.yaml to static.",
    )
    phlo_auth_static_users: str | None = Field(
        None,
        validation_alias="PHLO_AUTH_STATIC_USERS",
        description="The fixed list of users, as JSON. Wins over phlo.yaml, unless the JSON is not valid.",
    )
    phlo_auth_proxy_enabled: bool | None = Field(
        None,
        validation_alias="PHLO_AUTH_PROXY_ENABLED",
        description="Turns sign-in through a proxy on (true) or off (false). Wins over phlo.yaml. To choose it, set PHLO_AUTHENTICATION_PROVIDER or authentication.provider in phlo.yaml to proxy.",
    )
    phlo_auth_proxy_trusted_proxies: Annotated[list[str] | None, NoDecode] = Field(
        None,
        validation_alias="PHLO_AUTH_PROXY_TRUSTED_PROXIES",
        description="The addresses that a sign-in proxy may call from, separated by commas. Wins over phlo.yaml. Without either, only this computer.",
    )
    phlo_auth_proxy_header_subject: str | None = Field(
        None,
        validation_alias="PHLO_AUTH_PROXY_HEADER_SUBJECT",
        description="The header in which the sign-in proxy sends who the person is. Wins over phlo.yaml.",
    )
    phlo_auth_proxy_header_email: str | None = Field(
        None,
        validation_alias="PHLO_AUTH_PROXY_HEADER_EMAIL",
        description="The header in which the sign-in proxy sends a person's email address. Wins over phlo.yaml.",
    )
    phlo_auth_proxy_header_groups: str | None = Field(
        None,
        validation_alias="PHLO_AUTH_PROXY_HEADER_GROUPS",
        description="The header in which the sign-in proxy sends a person's groups. Wins over phlo.yaml.",
    )
    phlo_auth_proxy_shared_secret: str | None = Field(
        None,
        validation_alias="PHLO_AUTH_PROXY_SHARED_SECRET",
        description="Secret that the sign-in proxy sends to prove that it is the proxy. Wins over phlo.yaml.",
    )
    phlo_auth_service_enabled: bool | None = Field(
        None,
        validation_alias="PHLO_AUTH_SERVICE_ENABLED",
        description="Turns sign-in with service tokens on (true) or off (false). Wins over phlo.yaml. To choose it, set PHLO_AUTHENTICATION_PROVIDER or authentication.provider in phlo.yaml to service_token.",
    )
    phlo_auth_service_tokens: str | None = Field(
        None,
        validation_alias="PHLO_AUTH_SERVICE_TOKENS",
        description="The service tokens and who each one stands for, as JSON. Wins over phlo.yaml. Every token must name its subject.",
    )
    phlo_auth_jwt_enabled: bool | None = Field(
        None,
        validation_alias="PHLO_AUTH_JWT_ENABLED",
        description="Turns sign-in with tokens (JWT) on (true) or off (false). Wins over phlo.yaml. To choose it, set PHLO_AUTHENTICATION_PROVIDER or authentication.provider in phlo.yaml to jwt.",
    )
    phlo_auth_jwt_secret: str | None = Field(
        None,
        validation_alias="PHLO_AUTH_JWT_SECRET",
        description="Shared secret that signs the tokens, for trying things out. Wins over phlo.yaml.",
    )
    phlo_auth_jwt_issuer: str | None = Field(
        None,
        validation_alias="PHLO_AUTH_JWT_ISSUER",
        description="The sign-in service that a token must come from. Wins over phlo.yaml.",
    )
    phlo_auth_jwt_audience: str | None = Field(
        None,
        validation_alias="PHLO_AUTH_JWT_AUDIENCE",
        description="The audience that a sign-in token must name. Wins over phlo.yaml.",
    )
    phlo_auth_jwt_jwks_url: str | None = Field(
        None,
        validation_alias="PHLO_AUTH_JWT_JWKS_URL",
        description="Address of the sign-in service's public keys. Wins over phlo.yaml.",
    )
    phlo_auth_jwt_groups_claim: str | None = Field(
        None,
        validation_alias="PHLO_AUTH_JWT_GROUPS_CLAIM",
        description="The part of the token that lists a person's groups. Wins over phlo.yaml. Without either, it is groups.",
    )
    phlo_auth_jwt_ca_file: str | None = Field(
        None,
        validation_alias="PHLO_AUTH_JWT_CA_FILE",
        description="Certificate file to trust when Phlo talks to the sign-in service. Wins over phlo.yaml.",
    )
    phlo_auth_jwt_allow_insecure_http: bool | None = Field(
        None,
        validation_alias="PHLO_AUTH_JWT_ALLOW_INSECURE_HTTP",
        description="With true, allows http instead of https for a sign-in service on this computer. Wins over phlo.yaml.",
    )
    phlo_auth_subject: str | None = Field(
        None,
        validation_alias="PHLO_AUTH_SUBJECT",
        description="Who you are when you use the phlo command. Without it, Phlo uses the service account or the development user.",
    )
    phlo_auth_type: str | None = Field(
        None,
        validation_alias="PHLO_AUTH_TYPE",
        description="What you are when you use the phlo command: user (the default) or service.",
    )
    phlo_auth_groups: Annotated[list[str], NoDecode] = Field(
        default_factory=list,
        validation_alias="PHLO_AUTH_GROUPS",
        description="The groups that you belong to when you use the phlo command, separated by commas.",
    )
    phlo_service_account: str | None = Field(
        None,
        validation_alias="PHLO_SERVICE_ACCOUNT",
        description="The service account that the phlo command acts as.",
    )
    phlo_dev_mode: bool | None = Field(
        None,
        validation_alias="PHLO_DEV_MODE",
        description="With true, the phlo command may use a development user when it does not know who you are. Production still checks.",
    )
    phlo_request_id: str | None = Field(
        None,
        validation_alias="PHLO_REQUEST_ID",
        description="An id to find one use of the phlo command in the logs.",
    )
    phlo_container_backend: str | None = Field(
        None,
        validation_alias="PHLO_CONTAINER_BACKEND",
        description="What runs the containers. Wins over phlo.yaml. Without either, it is docker.",
    )
    phlo_operations_journal_dir: str | None = Field(
        None,
        validation_alias="PHLO_OPERATIONS_JOURNAL_DIR",
        description="Folder where Phlo records maintenance and other operations. Without it, a folder in the project. Computers that start runs for the same stack must share one.",
    )
    phlo_trivy_cache_dir: str | None = Field(
        None,
        validation_alias="PHLO_TRIVY_CACHE_DIR",
        description="Folder where the security scanner Trivy keeps its downloads when it checks plugins.",
    )
    phlo_dev_source: str | None = Field(
        None,
        validation_alias="PHLO_DEV_SOURCE",
        description="Folder with a copy of Phlo's own code to run the services from, for people who work on Phlo.",
    )
    phlo_audit_hmac_key: str | None = Field(
        None,
        validation_alias="PHLO_AUDIT_HMAC_KEY",
        description="Secret key that seals audit records. It also seals evidence and signatures that have no key of their own.",
    )
    phlo_evidence_hmac_key: str | None = Field(
        None,
        validation_alias="PHLO_EVIDENCE_HMAC_KEY",
        description="Secret key that seals evidence. Without it, Phlo uses PHLO_AUDIT_HMAC_KEY.",
    )
    phlo_signature_hmac_key: str | None = Field(
        None,
        validation_alias="PHLO_SIGNATURE_HMAC_KEY",
        description="Secret key that seals electronic signatures. Without it, Phlo uses PHLO_AUDIT_HMAC_KEY.",
    )
    phlo_dataset_state_store: str | None = Field(
        None,
        validation_alias="PHLO_DATASET_STATE_STORE",
        description="Where Phlo keeps the state of datasets. Without it, durable storage.",
    )
    phlo_identity_authority_enabled: bool = Field(
        False,
        validation_alias="PHLO_IDENTITY_AUTHORITY_ENABLED",
        description="With 1, Phlo keeps its own list of people, roles and service accounts, which an administrator changes in Observatory. In the stack, phlo-api has it on unless you set 0.",
    )
    phlo_project_name: str | None = Field(
        None,
        validation_alias="PHLO_PROJECT_NAME",
        description="The project's name in the addresses of tables in the data catalogue, and in the API's permission checks. Without it, the catalogue uses the name in phlo.yaml.",
    )
    phlo_v1_environments: str | None = Field(
        None,
        validation_alias="PHLO_V1_ENVIRONMENTS",
        description="The environments, as JSON. Replaces everything under environments in phlo.yaml.",
    )
    phlo_run_evidence_db_url: str | None = Field(
        None,
        validation_alias="PHLO_RUN_EVIDENCE_DB_URL",
        description="PostgreSQL address for run evidence. Production, staging and regulated projects need it, unless you choose a file with PHLO_RUN_EVIDENCE_SQLITE_PATH.",
    )
    phlo_api_db_url: str | None = Field(
        None,
        validation_alias="PHLO_API_DB_URL",
        description="PostgreSQL address for what the API itself keeps: incidents, query history and the audit trail. Without it, the API uses PHLO_RUN_EVIDENCE_DB_URL. Set it when run evidence is a file.",
    )
    phlo_run_evidence_sqlite_path: str | None = Field(
        None,
        validation_alias="PHLO_RUN_EVIDENCE_SQLITE_PATH",
        description="File for run evidence, when you do not use PostgreSQL. Without it, .phlo/run-evidence.sqlite.",
    )
    phlo_regulated: bool | None = Field(
        None,
        validation_alias="PHLO_REGULATED",
        description="Turns regulated mode on (true) or off (false). Wins over phlo.yaml.",
    )
    phlo_regulated_mode: str | None = Field(
        None,
        validation_alias="PHLO_REGULATED_MODE",
        description="Removed in 0.19.0. Use PHLO_REGULATED. Phlo stops with an error if only this one is set.",
    )
    phlo_service_credentials_file: str | None = Field(
        None,
        validation_alias="PHLO_SERVICE_CREDENTIALS_FILE",
        description="File with the credentials that services use to talk to each other, as JSON. Only its owner may be able to change it.",
    )
    phlo_service_secret: str | None = Field(
        None,
        validation_alias="PHLO_SERVICE_SECRET",
        description="One secret that all services share. It works only in local development.",
    )
    phlo_enabled_services: Annotated[list[str], NoDecode] = Field(
        default_factory=list,
        validation_alias="PHLO_ENABLED_SERVICES",
        description="More services that the security check should look at, separated by commas. The ones in phlo.yaml always count.",
    )
    phlo_observability_public_host: str | None = Field(
        None,
        validation_alias="PHLO_OBSERVABILITY_PUBLIC_HOST",
        description="The host name in links to the monitoring services.",
    )
    phlo_observability_public_scheme: str | None = Field(
        None,
        validation_alias="PHLO_OBSERVABILITY_PUBLIC_SCHEME",
        description="http or https, in links to the monitoring services.",
    )
    phlo_telemetry_path: str | None = Field(
        None,
        validation_alias="PHLO_TELEMETRY_PATH",
        description="File to write telemetry to, one JSON object on each line.",
    )
    phlo_registry_db_url: str | None = Field(
        None,
        validation_alias="PHLO_REGISTRY_DB_URL",
        description="Database address of the schema registry. Without it, Phlo uses the lineage database, then Dagster's, then the project's own. A project without containers keeps the registry in .phlo/state/records.sqlite.",
    )

    @field_validator("phlo_auth_proxy_trusted_proxies", mode="before")
    @classmethod
    def _proxies(cls, value: object) -> object:
        return (
            [part.strip() for part in value.split(",")]
            if isinstance(value, str) and value
            else value or None
        )

    @field_validator("phlo_auth_groups", "phlo_enabled_services", mode="before")
    @classmethod
    def _groups(cls, value: object) -> object:
        return (
            [part.strip() for part in value.split(",") if part.strip()]
            if isinstance(value, str)
            else value
        )

    @field_validator("phlo_auth_jwt_allow_insecure_http", mode="before")
    @classmethod
    def _insecure_http(cls, value: object) -> object:
        if value == "":
            return None
        return (
            value.strip().lower() in {"1", "true", "yes", "on"} if isinstance(value, str) else value
        )

    @field_validator(
        "phlo_auth_static_enabled",
        "phlo_auth_proxy_enabled",
        "phlo_auth_service_enabled",
        "phlo_auth_jwt_enabled",
        "phlo_dev_mode",
        mode="before",
    )
    @classmethod
    def _switch(cls, value: object) -> object:
        """Read on or off. Other text is off, so that a typing error turns nothing on."""
        if not isinstance(value, str):
            return value
        text = value.strip().lower()
        return text in {"1", "true", "yes", "on"} if text else None

    @field_validator("phlo_identity_authority_enabled", mode="before")
    @classmethod
    def _one(cls, value: object) -> bool:
        return value is True or value == "1"

    @field_validator("phlo_auth_dev_mode", mode="before")
    @classmethod
    def _dev_mode(cls, value: object) -> bool | None:
        if isinstance(value, str):
            return value.lower() in {"1", "true", "yes"} if value else None
        return value if isinstance(value, bool) else None

    @field_validator("phlo_regulated", mode="before")
    @classmethod
    def _regulated(cls, value: object) -> bool | None:
        if isinstance(value, bool):
            return value
        if isinstance(value, str):
            normalized = value.strip().lower()
            if normalized in {"1", "true", "yes", "on"}:
                return True
            if normalized in {"0", "false", "no", "off"}:
                return False
        return None


def get_process_settings() -> CoreProcessSettings:
    """Read core process overrides afresh without adding dotenv precedence."""
    return _process_settings()


_process_settings = per_environment(CoreProcessSettings)


class LineageDatabaseSettings(BaseSettings):
    """Declare the database setting shared by lineage config and registry projections."""

    lineage_db_url: str | None = Field(
        None,
        validation_alias=AliasChoices(
            "LINEAGE_DB_URL", "PHLO_LINEAGE_DB_URL", "DAGSTER_PG_DB_CONNECTION_STRING"
        ),
        description="PostgreSQL address of the lineage database. If several of these names are set, the first one in this list is used.",
    )


class RunEvidencePoolSettings(BaseSettings):
    """Read pool capacity on the first non-injected PostgreSQL connection."""

    model_config = SettingsConfigDict(case_sensitive=True, extra="ignore", env_file=None)
    max_connections: int = Field(
        10,
        validation_alias="PHLO_RUN_EVIDENCE_POOL_MAX",
        description="The most connections that Phlo opens to the evidence database. At least 1.",
    )

    @field_validator("max_connections", mode="before")
    @classmethod
    def _capacity(cls, value: object) -> object:
        return max(1, int(value)) if isinstance(value, str) else value


class JwtTimingSettings(BaseSettings):
    """Read optional typed timings at authentication-provider configuration."""

    model_config = SettingsConfigDict(case_sensitive=True, extra="ignore", env_file=None)
    phlo_auth_jwt_leeway: int | None = Field(
        None,
        validation_alias="PHLO_AUTH_JWT_LEEWAY",
        description="How many seconds a token may be past its time, because clocks differ. Wins over phlo.yaml. Without either, 60.",
    )
    phlo_auth_jwt_jwks_cache_ttl_seconds: int | None = Field(
        None,
        validation_alias="PHLO_AUTH_JWT_JWKS_CACHE_TTL_SECONDS",
        description="How long Phlo keeps the sign-in service's public keys, in seconds. Wins over phlo.yaml. Without either, 300.",
    )
    phlo_auth_jwt_refresh_min_interval_seconds: int | None = Field(
        None,
        validation_alias="PHLO_AUTH_JWT_REFRESH_MIN_INTERVAL_SECONDS",
        description="The least time between two downloads of the sign-in service's public keys, in seconds. Wins over phlo.yaml. Without either, 5.",
    )

    @field_validator(
        "phlo_auth_jwt_leeway",
        "phlo_auth_jwt_jwks_cache_ttl_seconds",
        "phlo_auth_jwt_refresh_min_interval_seconds",
        mode="before",
    )
    @classmethod
    def _integer(cls, value: object, info: ValidationInfo) -> object:
        assert info.field_name is not None
        if value == "":
            return None
        try:
            return int(value) if isinstance(value, str) else value
        except ValueError as exc:
            name = cls.model_fields[info.field_name].validation_alias
            raise ValueError(f"{name} must be an integer") from exc


class PluginDiscoverySettings(BaseSettings):
    """Evaluate bootstrap controls at the plugin discovery decision boundary."""

    model_config = SettingsConfigDict(case_sensitive=True, extra="ignore", env_file=None)
    no_auto_discover: bool = Field(
        False,
        validation_alias="PHLO_NO_AUTO_DISCOVER",
        description="With true, Phlo does not look for installed plugins when it starts.",
    )

    @field_validator("no_auto_discover", mode="before")
    @classmethod
    def _disabled(cls, value: object) -> bool:
        if not isinstance(value, str):
            return bool(value)
        normalized = value.strip().lower()
        if normalized in {"0", "false", "no", "off", ""}:
            return False
        if normalized not in {"1", "true", "yes", "on"}:
            from phlo.logging_context import get_logger

            get_logger("phlo.plugins.discovery._plugin_auto_discovery").warning(
                "plugin_auto_discover_env_invalid",
                env_var="PHLO_NO_AUTO_DISCOVER",
                value=value,
                hint="Use PHLO_NO_AUTO_DISCOVER=1 to disable auto-discovery",
            )
        return True
