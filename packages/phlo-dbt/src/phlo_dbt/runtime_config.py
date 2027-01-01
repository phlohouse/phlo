"""Canonical dbt runtime configuration derived from phlo settings.

This module manages dbt runtime configuration, profile generation, and target
resolution. It bridges phlo's settings system with dbt's profile format,
enabling seamless integration between the two platforms.

Example:
    >>> from phlo_dbt.runtime_config import DbtRuntimeConfig, write_dbt_profile
    >>> config = DbtRuntimeConfig(
    ...     target_name="prod",
    ...     catalog="analytics",
    ...     schema="marts"
    ... )
    >>> profile_path = write_dbt_profile(config, Path("/app/profiles"))
    >>> print(f"Profile written to: {profile_path}")

"""

from __future__ import annotations

import copy
import shutil
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml
from phlo.capabilities import (
    CapabilitySupport,
    RefQueryCatalogManager,
    RuntimeContext,
    SessionQueryEngine,
    resolve_capability,
    resolve_runtime_ref,
    routing_from_context,
)
from phlo.capabilities.refs import is_owned_ref, is_try_ref
from phlo.config.tls import ca_file, tls_enabled
from phlo.config.yaml_blocks import render_changes
from phlo.exceptions import PhloConfigError
from phlo.logging import get_logger
from phlo.yaml_reader import load_yaml
from phlo.yaml_writer import dump_yaml

from phlo_dbt.discovery import read_dbt_project_name
from phlo_dbt.settings import DbtSettings
from phlo_dbt.settings import get_settings as get_dbt_settings

logger = get_logger(__name__)

DEFAULT_DBT_TARGET = "dev"
DBT_QUERY_ENGINE_SUPPORT = CapabilitySupport(supports_refs=True)
DEFAULT_DBT_PROFILE_NAME = "phlo"
# The one adapter whose connection phlo-dbt writes itself: it depends on dbt-trino.
DEFAULT_ENGINE_TYPE: str = DbtSettings.model_fields["dbt_query_engine_type"].default


@dataclass(frozen=True, slots=True)
class DbtRuntimeConfig:
    """Canonical dbt runtime configuration for the active execution target.

    Holds everything needed to generate a dbt profile: connection details for
    the query engine (typically Trino), authentication settings, and execution
    parameters. Field defaults encode the bundled stack layout.

    Example:
        >>> config = DbtRuntimeConfig(
        ...     target_name="prod",
        ...     catalog="analytics",
        ...     schema="marts",
        ...     threads=4
        ... )
        >>> payload = config.to_profile_payload()
        >>> print(dump_yaml(payload))
    """

    profile_name: str = DEFAULT_DBT_PROFILE_NAME
    target_name: str = DEFAULT_DBT_TARGET
    engine_type: str = "trino"
    user: str = "dagster"
    host: str = "trino"
    port: int = 8080
    catalog: str = "iceberg"
    schema: str = "raw"
    threads: int = 2
    http_scheme: str = "http"
    method: str = "none"
    password: str = ""
    # CA bundle dbt-trino verifies an https Trino against (internal TLS).
    cert: str = ""
    # A whole output supplied by the query engine itself (an in-process engine
    # knows how to attach the table store, and a server which fields its dbt
    # adapter takes); used as given.
    engine_output: dict[str, Any] = field(default_factory=dict)

    def knows_connection(self) -> bool:
        """Whether phlo can write the connection of this engine."""
        return bool(self.engine_output) or self.engine_type.lower() == DEFAULT_ENGINE_TYPE

    def to_profile_payload(self) -> dict[str, Any]:
        """Return the config in dbt `profiles.yml` shape.

        Example:
            >>> config = DbtRuntimeConfig(target_name="prod")
            >>> payload = config.to_profile_payload()
            >>> "phlo" in payload
            True

        Raises: PhloConfigError when nothing says how dbt connects to the engine.
        """
        if not self.knows_connection():
            raise PhloConfigError(
                message=f"No installed package says how dbt connects to {self.engine_type!r}",
                suggestions=[
                    f"Install the package of that query engine, such as phlo-{self.engine_type}",
                    "Or write the dbt profile for it yourself, in the project's profiles.yml",
                ],
            )
        output = dict(self.engine_output) or self._default_output()
        return {
            self.profile_name: {
                "target": self.target_name,
                "outputs": {self.target_name: output},
            }
        }

    def _default_output(self) -> dict[str, Any]:
        """Connection block of the default engine, Trino."""
        return {
            "type": self.engine_type,
            "method": self.method,
            "user": self.user,
            # dbt-trino's ldap method is HTTP basic sign-in, sent only over https.
            **({"password": self.password} if self.method == "ldap" and self.password else {}),
            "host": self.host,
            "port": self.port,
            "catalog": self.catalog,
            "schema": self.schema,
            "http_scheme": self.http_scheme,
            "threads": self.threads,
            **({"cert": self.cert} if self.cert else {}),
        }


def resolve_dbt_target_name(
    runtime: RuntimeContext | None = None, *, target: str | None = None
) -> str:
    """Resolve the effective dbt target name from canonical routing.

    Resolution order:
    1. Explicit target argument
    2. Canonical routing environment
    3. Legacy `dbt_target` tag
    4. Default `DEFAULT_DBT_TARGET`

    Example:
        >>> target = resolve_dbt_target_name(target="prod")
        >>> print(target)
        prod
        >>>
        >>> # With runtime context containing environment
        >>> target = resolve_dbt_target_name(runtime=ctx)
        >>> # Returns environment name from routing context
    """
    if target:
        return target
    if runtime is not None:
        routing = routing_from_context(runtime)
        if routing.environment:
            return routing.environment
        runtime_tags = getattr(runtime, "tags", {}) or {}
        legacy_target = runtime_tags.get("dbt_target") if isinstance(runtime_tags, dict) else None
        if isinstance(legacy_target, str) and legacy_target:
            return legacy_target
    return DEFAULT_DBT_TARGET


def resolve_dbt_runtime_config(
    runtime: RuntimeContext | None = None,
    *,
    target: str | None = None,
    project_dir: Path | None = None,
) -> DbtRuntimeConfig:
    """Resolve canonical dbt runtime config from query-engine settings and routing.

    Combines phlo settings with runtime context to produce a complete dbt
    runtime configuration. Handles catalogue name resolution based on runtime
    references. When ``project_dir`` is given, the profile name is read from
    that project's ``dbt_project.yml`` instead of the globally activated
    project — required for multi-project federation where each project
    declares its own profile.

    Example:
        >>> config = resolve_dbt_runtime_config(target="prod")
        >>> print(f"Catalog: {config.catalog}, Target: {config.target_name}")
        >>> # With runtime that has a branch reference
        >>> config = resolve_dbt_runtime_config(runtime=ctx)
        >>> # Catalogue will include branch suffix if not "main"
    """
    settings = get_dbt_settings()
    target_name = resolve_dbt_target_name(runtime, target=target)
    catalog = settings.dbt_query_catalog
    schema = settings.dbt_query_schema
    # Multi-project federation isolates each domain in its own schema so
    # independent projects do not interleave models in one shared schema.
    if (
        project_dir is not None
        and not settings.dbt_shared_schema
        and len(settings.dbt_project_paths) > 1
    ):
        schema = f"{read_dbt_project_name(project_dir)}_{schema}"
    ref = resolve_runtime_ref(runtime, support=DBT_QUERY_ENGINE_SUPPORT, default_ref="main")
    # Non-main refs run against an isolated catalog. A ref phlo made for one
    # run (a WAP run, a try) gets its catalog provisioned by the query engine
    # when it implements RefQueryCatalogManager; any other ref falls back to
    # the plain "<catalog>_<ref>" name.
    if ref and ref != "main":
        catalog = f"{catalog}_{ref}"
        if is_owned_ref(ref):
            query_engine = resolve_capability("query_engine", runtime=runtime)
            if query_engine is not None and isinstance(
                query_engine.provider, RefQueryCatalogManager
            ):
                catalog = query_engine.provider.provision_ref_query_catalog(ref)
            elif is_try_ref(ref):
                raise PhloConfigError(
                    message="The project's query engine cannot build dbt models on a private copy",
                    suggestions=["Nothing was built, and the live tables were not touched"],
                )

    engine_type, host, port = _query_engine_connection(runtime, settings)
    engine_output = _engine_supplied_output(
        runtime,
        settings,
        engine_type,
        schema=schema,
        threads=settings.dbt_query_threads,
        ref=ref if is_try_ref(ref) else None,
    )
    if is_try_ref(ref):
        _require_selected_engine(runtime, engine_type)
    # Internal TLS: the stack's engine serves HTTPS, verified against the stack CA.
    # An explicit DBT_QUERY_HTTP_SCHEME other than the default http wins.
    http_scheme = settings.dbt_query_http_scheme
    cert = ""
    if tls_enabled() and http_scheme == "http":
        http_scheme, cert = "https", ca_file() or ""
    user, password, method = (
        settings.dbt_query_user,
        settings.dbt_query_password,
        settings.dbt_query_auth_method,
    )
    signed_in = _engine_sign_in(runtime, settings, engine_type)
    if signed_in is not None:
        user, password = signed_in
        method = "ldap"
    if not engine_output:
        engine_output = _engine_connection_output(
            runtime,
            engine_type,
            user=user,
            password=password,
            host=host,
            port=port,
            schema=schema,
            threads=settings.dbt_query_threads,
        )
    return DbtRuntimeConfig(
        profile_name=resolve_dbt_profile_name(project_dir or settings.dbt_project_path),
        target_name=target_name,
        engine_type=engine_type,
        password=password,
        user=user,
        host=host,
        port=port,
        catalog=catalog,
        schema=schema,
        threads=settings.dbt_query_threads,
        http_scheme=http_scheme,
        method=method,
        cert=cert,
        engine_output=engine_output,
    )


def _engine_sign_in(
    runtime: RuntimeContext | None, settings: Any, engine_type: str
) -> tuple[str, str] | None:
    """The identity and password the selected engine signs in with, when it has one.

    An engine that checks passwords (query sign-in) hands them out through its
    session; explicit ``DBT_QUERY_USER`` or ``DBT_QUERY_PASSWORD`` settings win.
    """
    explicit = getattr(settings, "model_fields_set", None) or set()
    if explicit & {"dbt_query_user", "dbt_query_password", "dbt_query_auth_method"}:
        return None
    try:
        resolution = resolve_capability("query_engine", runtime=runtime)
    except Exception:  # reason: no engine selected keeps the defaults
        return None
    if resolution is None or str(getattr(resolution, "name", "")).lower() != engine_type.lower():
        return None
    provider = resolution.provider
    if not isinstance(provider, SessionQueryEngine):
        return None
    session = provider.engine_session()
    if session.user and session.password:
        return session.user, session.password
    return None


def _require_selected_engine(runtime: RuntimeContext | None, engine_type: str) -> None:
    """Refuse a private copy when dbt is pointed at an engine that did not make its catalogue.

    ``DBT_QUERY_*`` settings can send dbt to another warehouse, where the
    copy does not exist and a build would write that warehouse's live tables.
    """
    resolution = resolve_capability("query_engine", runtime=runtime)
    selected = resolution.name if resolution is not None else None
    if selected is None or selected.lower() != engine_type.lower():
        raise PhloConfigError(
            message=(
                f"dbt runs on {engine_type!r}, but the private copy is served by the project's "
                f"query engine {selected!r}"
            ),
            suggestions=[
                "Unset DBT_QUERY_ENGINE_TYPE so dbt uses the project's query engine",
                "Nothing was built, and the live tables were not touched",
            ],
        )


def _engine_supplied_output(
    runtime: RuntimeContext | None,
    settings: Any,
    engine_type: str,
    *,
    schema: str,
    threads: int,
    ref: str | None = None,
) -> dict[str, Any]:
    """Return the dbt output the selected query engine builds itself, if it offers one.

    An engine provider with ``dbt_profile_output(schema=..., threads=...)`` owns its
    whole connection block; ``ref`` is passed on when the run builds a private
    copy of the tables. Explicit ``DBT_QUERY_*`` connection settings for
    another engine still win.
    """
    explicit = getattr(settings, "model_fields_set", None) or set()
    try:
        resolution = resolve_capability("query_engine", runtime=runtime)
    except Exception:  # reason: no engine selected keeps the defaults
        return {}
    if resolution is None or str(getattr(resolution, "name", "")).lower() != engine_type.lower():
        return {}
    builder = getattr(resolution.provider, "dbt_profile_output", None)
    if not callable(builder) or "dbt_query_host" in explicit:
        return {}
    # Only an explicit thread count overrides the engine's own default.
    output = builder(
        schema=schema,
        threads=threads if "dbt_query_threads" in explicit else None,
        **({"ref": ref} if ref else {}),
    )
    return dict(output) if isinstance(output, dict) else {}


def _engine_connection_output(
    runtime: RuntimeContext | None, engine_type: str, **connection: Any
) -> dict[str, Any]:
    """Return the dbt output the named engine makes of a connection, if it has its own form.

    A provider with ``dbt_connection_output(user=..., password=..., host=..., port=...,
    schema=..., threads=...)`` knows which fields its dbt adapter takes. The engine is
    the one dbt runs on, which ``DBT_QUERY_ENGINE_TYPE`` can set to another than the
    project's own.
    """
    name = engine_type.lower()
    resolution = resolve_capability("query_engine", name, runtime=runtime)
    if resolution is None and name != DEFAULT_ENGINE_TYPE:
        # A command may not have looked for the installed engines yet.
        from phlo.application.discovery import discover_capabilities

        discover_capabilities()
        resolution = resolve_capability("query_engine", name, runtime=runtime)
    if resolution is None or resolution.name.lower() != name:
        return {}
    builder = getattr(resolution.provider, "dbt_connection_output", None)
    return dict(builder(**connection)) if callable(builder) else {}


def _query_engine_connection(runtime: RuntimeContext | None, settings: Any) -> tuple[str, str, int]:
    """The dbt adapter, host and port: explicit DBT_QUERY_* settings win, then the
    project's query engine capability, then the Trino defaults."""
    engine_type = settings.dbt_query_engine_type
    host, port = settings.dbt_query_host, settings.dbt_query_port
    # Settings objects that do not track defaults hold explicit values only.
    explicit = getattr(settings, "model_fields_set", None)
    if explicit is None:
        return engine_type, host, port
    try:
        resolution = resolve_capability("query_engine", runtime=runtime)
    except Exception:  # reason: no engine selected keeps the defaults
        resolution = None
    name = getattr(resolution, "name", None)
    if not isinstance(name, str) or not name:
        return engine_type, host, port
    if "dbt_query_engine_type" in explicit:
        if engine_type.lower() != name.lower():
            # Another engine's endpoint is never this adapter's.
            return engine_type, host, port
        name = engine_type
    metadata = getattr(resolution, "metadata", None) or {}
    if "dbt_query_host" not in explicit and metadata.get("host"):
        host = str(metadata["host"])
    if "dbt_query_port" not in explicit and metadata.get("port"):
        port = int(metadata["port"])
    return name, host, port


def resolve_dbt_profile_name(project_dir: Path) -> str:
    """Resolve the dbt profile name declared by the project, if any.

    Reads the profile name out of dbt_project.yml, falling back to the default
    profile name when the file is missing or declares none.

    Example:
        >>> profile = resolve_dbt_profile_name(Path("/app/dbt"))
        >>> print(profile)
        phlo  # or the profile name from dbt_project.yml
    """
    project_file = project_dir / "dbt_project.yml"
    if not project_file.exists():
        return DEFAULT_DBT_PROFILE_NAME
    try:
        payload = load_yaml(project_file.read_text(encoding="utf-8")) or {}
    except Exception:
        return DEFAULT_DBT_PROFILE_NAME
    profile_name = payload.get("profile")
    if isinstance(profile_name, str) and profile_name:
        return profile_name
    return DEFAULT_DBT_PROFILE_NAME


def render_dbt_profile_yaml(config: DbtRuntimeConfig) -> str:
    """Render canonical dbt runtime config as `profiles.yml` text.

    Example:
        >>> config = DbtRuntimeConfig(target_name="prod")
        >>> yaml_text = render_dbt_profile_yaml(config)
        >>> print(yaml_text)
        phlo:
          target: prod
          outputs:
            prod:
              type: trino
              ...
    """
    return dump_yaml(config.to_profile_payload())


# First line of every profile phlo writes. phlo owns only the output for the
# target it runs; other targets and profiles in the file are the project's and
# are kept on every rewrite. A profile without the line is the user's own and is
# never replaced by one for another engine.
GENERATED_PROFILE_MARKER = (
    "# Generated by phlo for the project's query engine. phlo rewrites only its own "
    "target; other targets and profiles you add here are kept."
)
# Every marker phlo has written, so files from older releases are still known.
_MARKER_PREFIX = "# Generated by phlo for the project's query engine"


def _profile_engines(existing: Mapping[str, Any]) -> set[str]:
    engines: set[str] = set()
    for profile in existing.values():
        outputs = profile.get("outputs", {}) if isinstance(profile, dict) else {}
        if not isinstance(outputs, dict):
            continue
        for output in outputs.values():
            if isinstance(output, dict) and output.get("type"):
                engines.add(str(output["type"]).lower())
    return engines


def _read_existing_profile(profile_path: Path) -> tuple[dict[str, Any], bool] | None:
    """The existing profile and whether phlo wrote it; None when there is none.

    Raises: ValueError when a profile phlo did not write cannot be read as a
    dbt profiles mapping, so it is never silently replaced.
    """
    try:
        text = profile_path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return None
    generated = text.startswith(_MARKER_PREFIX)
    try:
        existing = load_yaml(text) or {}
    except yaml.YAMLError as exc:
        if generated:
            return {}, True
        raise ValueError(
            f"{profile_path} is not valid YAML, so phlo will not rewrite it: {exc}"
        ) from exc
    if not isinstance(existing, dict):
        if generated:
            return {}, True
        raise ValueError(f"{profile_path} is not a dbt profiles mapping; phlo will not rewrite it")
    return existing, generated


def _merged_profile(existing: Mapping[str, Any], config: DbtRuntimeConfig) -> dict[str, Any]:
    """``existing`` with phlo's own target output and default target replaced."""
    payload = config.to_profile_payload()
    merged = copy.deepcopy(dict(existing))
    for name, generated in payload.items():
        profile = merged.get(name)
        profile = dict(profile) if isinstance(profile, dict) else {}
        outputs = profile.get("outputs")
        outputs = dict(outputs) if isinstance(outputs, dict) else {}
        outputs.update(generated["outputs"])
        profile["target"] = generated["target"]
        profile["outputs"] = outputs
        merged[name] = profile
    return merged


def write_dbt_profile(
    config: DbtRuntimeConfig,
    profiles_dir: Path,
    *,
    filename: str = "profiles.yml",
    force: bool = False,
) -> Path:
    """Write phlo's target into `profiles.yml` and return its path, creating the
    profiles directory if it does not exist.

    phlo owns only the output for ``config.target_name`` (and the profile's
    default ``target``). Every other output and profile already in the file is
    kept, so a project can add targets for other warehouses next to phlo's.
    Only the changed lines are rewritten, so comments stay, and a user's own
    file (no generated-file line) stays theirs: phlo adds no marker to it.

    When the file is the user's own (no generated-file line) and names only
    **other engines** than the config, it is preserved untouched - capability
    discovery must never clobber a hand-tuned non-default profile (e.g.
    dbt-clickhouse). So is one for an engine whose connection phlo does not
    know. ``force=True`` writes phlo's target regardless.

    Raises: OSError when directory creation or the file write fails;
    ValueError when a user's own profile cannot be parsed.

    Example:
        >>> config = DbtRuntimeConfig(target_name="prod")
        >>> path = write_dbt_profile(config, Path("/app/profiles"))
        >>> print(f"Profile written to: {path}")
    """
    profiles_dir.mkdir(parents=True, exist_ok=True)
    profile_path = profiles_dir / filename

    read = _read_existing_profile(profile_path)
    existing, generated = read if read is not None else ({}, True)
    if not force and not generated:
        engines = _profile_engines(existing)
        requested = config.engine_type.lower()
        if requested in engines and not config.knows_connection():
            return profile_path
        if engines and requested not in engines:
            logger.warning(
                "dbt_profile_engine_mismatch_preserved",
                path=str(profile_path),
                existing_engines=sorted(engines),
                requested_engine=requested,
            )
            return profile_path

    merged = _merged_profile(existing, config)
    try:
        current = profile_path.read_text(encoding="utf-8")
    except OSError:
        current = ""
    if generated:
        # Notes and targets people added below the marker stay, comments included.
        _, _, below = (
            current.partition("\n") if current.startswith(_MARKER_PREFIX) else ("", "", "")
        )
        text = GENERATED_PROFILE_MARKER + "\n" + render_changes(below, merged)
    else:
        # The user's own file: only phlo's target changes, and it stays theirs.
        text = render_changes(current, merged)
    unchanged = current == text
    # An unchanged profile keeps its mtime, so a newer profile means dbt must re-parse.
    if not unchanged:
        profile_path.write_text(text, encoding="utf-8")
    return profile_path


def ensure_dbt_profile(
    profiles_dir: Path,
    *,
    runtime: RuntimeContext | None = None,
    target: str | None = None,
    project_dir: Path | None = None,
) -> Path:
    """Resolve and write canonical `profiles.yml` for the active dbt target.

    Combines configuration resolution and profile writing into a single
    convenience function so a valid profiles.yml always exists for the given
    runtime context and target. ``project_dir`` selects the profile name
    source for multi-project federation.

    Example:
        >>> from phlo_dbt.runtime_config import ensure_dbt_profile
        >>> path = ensure_dbt_profile(
        ...     Path("/app/profiles"),
        ...     target="prod"
        ... )
        >>> print(f"Profile ready at: {path}")
    """
    return write_dbt_profile(
        resolve_dbt_runtime_config(runtime, target=target, project_dir=project_dir),
        profiles_dir,
    )


def run_dbt_profile(
    profiles_dir: Path,
    run_dir: Path,
    *,
    runtime: RuntimeContext,
    target: str | None = None,
    project_dir: Path | None = None,
) -> Path:
    """Write a profile for one run on another ref, and return its directory.

    The project's ``profiles.yml`` is shared by every dbt process in it. A run
    on a branch or a private copy that wrote its catalogue there would redirect a
    live build starting at the same moment, and the other way round. So such a
    run gets a file of its own, which starts from the project's.
    """
    directory = run_dir / "profiles"
    directory.mkdir(parents=True, exist_ok=True)
    shared = profiles_dir / "profiles.yml"
    own = directory / "profiles.yml"
    if shared.is_file():
        shutil.copyfile(shared, own)
    config = resolve_dbt_runtime_config(runtime, target=target, project_dir=project_dir)
    write_dbt_profile(config, directory)
    written = load_yaml(own.read_text(encoding="utf-8")) or {}
    expected = config.to_profile_payload()[config.profile_name]["outputs"][config.target_name]
    outputs = (written.get(config.profile_name) or {}).get("outputs") or {}
    if outputs.get(config.target_name) != expected:
        # A profile the project wrote for another engine is left alone, and
        # would build into whatever tables it names.
        raise PhloConfigError(
            message=(
                f"{shared} is the project's own profile for another engine, so dbt cannot build "
                "on this run's branch or copy"
            ),
            suggestions=["Remove it so phlo writes the profile of the project's query engine"],
        )
    return directory
