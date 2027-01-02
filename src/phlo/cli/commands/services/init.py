"""Init command for the project's services.

Creates the .phlo project directory, selects services (expanding
declared dependencies and setup companions), writes phlo.yaml and env
files, and generates docker-compose via ComposeGenerator. Mutation is
authorization-gated, re-init into a non-empty directory is refused, and
production mode rejects default or reused passwords unless
--allow-default-credentials downgrades that to a warning.
"""

import copy
import json
import os
from collections.abc import Iterable, Mapping, Sequence
from collections.abc import Set as AbstractSet
from pathlib import Path
from typing import Any

import click
from pydantic import ValidationError

from phlo.application.access_policies import check_access_policies
from phlo.capabilities.authentication import NO_AUTH_USER
from phlo.cli import show
from phlo.cli.authorization_wrappers import require_mutation_authorization
from phlo.cli.commands.services.common import (
    default_compose_service_names,
    load_enabled_service_names,
)
from phlo.cli.commands.services.planner import ServiceSelectionPlan, build_service_selection_plan
from phlo.cli.commands.services.processes import PROJECT_FILE, _enabled, _selected
from phlo.cli.commands.services.utils import (
    PHLO_CONFIG_FILE,
    UV_LOCK_METADATA_FILES,
    _get_env_overrides,
    _get_service_overrides,
    _warn_secret_env_overrides,
    apply_action_defaults,
    apply_notebook_defaults,
    apply_preview_defaults,
    apply_project_tls,
    apply_sign_in_defaults,
    apply_uv_lock_env_override,
    container_limits,
    detect_phlo_source_path,
    dev_platform_read_policies,
    expand_service_dependencies,
    generate_compose_or_fail,
    get_phlo_dir,
    grant_dev_access,
    inline_service_definitions,
    prepare_api_runtime_directories,
    project_settings,
    replaced_local_edits,
    report_replaced_local_edits,
    resolve_phlo_package_dir,
    warn_unlisted_query_readers,
)
from phlo.cli.infrastructure.build_context import PROJECT_DATA, keep_out_of_builds
from phlo.cli.infrastructure.secure_files import write_sensitive_file
from phlo.cli.infrastructure.utils import get_project_name
from phlo.cli.output import json_option, json_result, user_error
from phlo.cli.templates.project_config import project_config
from phlo.config.layout import (
    ACCESS,
    OLD_ACCESS,
    POLICIES_FILE,
    ROLES_FILE,
    SHARED_LAYOUT_MARKER,
    env_defaults_path,
    env_secrets_path,
)
from phlo.config.project import get_enabled_disabled_service_names, runs_without_containers
from phlo.config.project_file import (
    changed_names,
    project_file_names,
    project_files_or_new,
    write_project_document,
)
from phlo.config.project_secrets import (
    encrypted_secrets_path,
    own_recipient,
    parse_dotenv,
    project_provider,
    project_recipients,
    read_project_secrets,
    recording_changes,
    secrets_form,
    write_project_secrets,
)
from phlo.config.tls import project_tls_enabled
from phlo.config_schema import ProjectConfig
from phlo.connect.ingress import public_url_settings
from phlo.infrastructure.container_backend import project_container_host_identity
from phlo.infrastructure.sign_in import (
    LOCAL_SIGN_IN_EMAIL,
    LOCAL_SIGN_IN_SERVICES,
    NO_AUTH_AUTHENTICATION,
    authentication_env,
    local_subject,
)
from phlo.infrastructure.utils import compose_project_name
from phlo.logging import get_logger
from phlo.operations.generated_stack import BASELINE, generation_baseline
from phlo.plugins.compose.artifacts import render_shared_gitignore, write_compose_layers
from phlo.plugins.compose.backup import apply_backup_overlays
from phlo.plugins.compose.env import unsupported_env_settings
from phlo.plugins.compose.generator import ComposeGenerator
from phlo.plugins.compose.ports import (
    apply_port_defaults,
    collect_effective_host_ports,
    ports_proxy_only,
    proxy_only_requested,
    record_project_ports,
)
from phlo.plugins.compose.service_files import prepare_service_files
from phlo.plugins.discovery.services import ServiceDefinition, ServiceDiscovery
from phlo.rbac.files import plan_access
from phlo.rbac.statements import DropUser, RoleGrant
from phlo.yaml_writer import dump_yaml

logger = get_logger(__name__)

_PRODUCTION_PASSWORD_DEFAULTS = {
    "POSTGRES_PASSWORD": "phlo",
    "MINIO_ROOT_PASSWORD": "minio123",
}


def _expand_selected_services(
    discovery: ServiceDiscovery,
    services: list[ServiceDefinition],
    *,
    additional_services: list[ServiceDefinition] | None = None,
    excluded: Iterable[str] = (),
    project_config: dict | None = None,
) -> list[ServiceDefinition]:
    """Expand selected services with declared dependencies and setup companions."""
    if not additional_services:
        return expand_service_dependencies(
            discovery, services, excluded=excluded, project_config=project_config
        )
    return expand_service_dependencies(
        discovery,
        services,
        additional_services=additional_services,
        excluded=excluded,
        project_config=project_config,
    )


def _is_uninitialized_phlo_dir(phlo_dir: Path) -> bool:
    """Return true when `.phlo` only contains runtime artifacts created before init."""
    allowed_files = {".DS_Store", *UV_LOCK_METADATA_FILES}
    for path in phlo_dir.rglob("*"):
        if path.is_dir():
            if path.relative_to(phlo_dir).parts[:1] == ("logs",):
                continue
            return False
        relative = path.relative_to(phlo_dir)
        if relative.parts[:1] == ("logs",):
            continue
        if path.name in allowed_files:
            continue
        return False
    return True


def _validate_production_credentials(
    env_overrides: dict,
    existing_local_values: dict[str, str],
    *,
    allow_default_credentials: bool = False,
) -> bool:
    """Reject bundled or reused passwords before rendering a production profile.

    User names are identifiers, not secrets, and are never checked. With
    ``allow_default_credentials`` the same findings are warnings and rendering
    continues.

    Returns whether the caller opted in to such passwords, so the choice can be
    recorded for the production readiness check.

    Raises: click.ClickException when a password is empty, bundled or reused
    and the caller did not opt in.
    """
    invalid: list[str] = []

    supplied_passwords: dict[str, str] = {}
    for variable, default in _PRODUCTION_PASSWORD_DEFAULTS.items():
        value = existing_local_values.get(variable, env_overrides.get(variable))
        if value is None:
            continue  # generate_env_local creates an independent secret for new deployments.
        if not isinstance(value, str) or not value.strip() or value.strip() == default:
            invalid.append(variable)
        else:
            supplied_passwords[variable] = value

    if len(set(supplied_passwords.values())) != len(supplied_passwords):
        invalid.extend(sorted(supplied_passwords))

    if not invalid:
        return False
    variables = ", ".join(sorted(set(invalid)))
    if allow_default_credentials:
        message = (
            "Production credentials are empty, bundled or reused "
            f"({variables}); continuing because --allow-default-credentials was given. "
            "Anyone who knows the published defaults can sign in to these services."
        )
        logger.warning("production_default_credentials_allowed", variables=sorted(set(invalid)))
        show.warning(f"{message}")
        return True
    raise user_error(
        "Production passwords must be non-empty, non-default, and independent: "
        f"{variables}. Replace each one (or remove it with `phlo secrets unset NAME` "
        "to have an independent secret generated), or pass "
        "--allow-default-credentials to accept them.",
        run="phlo secrets set NAME",
        reason_code="default_credentials",
    )


def _production_env_overrides(
    env_overrides: dict, existing_local_values: dict[str, str], allow_default_credentials: bool
) -> dict:
    """Validate production credentials and return the overrides for the production profile."""
    accepted = _validate_production_credentials(
        env_overrides, existing_local_values, allow_default_credentials=allow_default_credentials
    )
    result = {**env_overrides, "PHLO_ENVIRONMENT": "production"}
    if accepted:
        # Recorded so the production readiness check honours the same choice.
        result["PHLO_ALLOW_DEFAULT_CREDENTIALS"] = "true"
    return result


def _show_rendered_services(
    compose_file: Path, project_root: Path, services_to_install: Sequence[Any]
) -> None:
    """List the services a plain start runs, and any the project uses outside the stack."""
    # Jobs that prepare a volume and exit are not services anyone looks for.
    lasting = {s.name for s in services_to_install if s.compose.get("restart") != "no"}
    started = default_compose_service_names(compose_file, load_enabled_service_names(project_root))
    show.fact("Services", ", ".join(sorted(lasting & set(started))))
    outside = sorted(service.name for service in services_to_install if service.external)
    if outside:
        show.fact("Outside", f"{', '.join(outside)}, which this lakehouse does not run itself")


def _refuse_second_name(config_file: Path, project_name: str | None) -> None:
    """``--name`` names a new project; one with a name of its own would go on with that."""
    if not project_name or not config_file.exists():
        return
    named = project_settings(config_file.parent).get("name")
    if named and str(named) != project_name:
        raise user_error(
            f"phlo.yaml calls this project {named}, so --name {project_name} has no effect. "
            "Change `name` in phlo.yaml instead.",
            reason_code="project_named",
        )


@click.command("init")
@click.option("--force", is_flag=True, help="Overwrite existing configuration")
@click.option("--name", "project_name", help="Project name (default: directory name)")
@click.option(
    "--dev",
    is_flag=True,
    help="Development mode: mount local phlo source for instant iteration",
)
@click.option(
    "--no-dev",
    is_flag=True,
    help="Explicitly disable dev mode (useful when regenerating without dev mounts)",
)
@click.option(
    "--phlo-source",
    type=click.Path(exists=True),
    help="Path to phlo repo root or `src/phlo` (default: auto-detect or PHLO_DEV_SOURCE env var)",
)
@click.option(
    "--service-dev",
    is_flag=True,
    help="Also apply service-specific `dev:` runtime overrides (opt-in)",
)
@click.option(
    "--observatory-dev/--no-observatory-dev",
    default=None,
    help=(
        "Set up the local Observatory (API, UI and a configured environment). "
        "Development stacks with the API and UI get it by default; "
        "--no-observatory-dev leaves authentication to you."
    ),
)
@click.option(
    "--auth",
    is_flag=True,
    help=(
        "Require sign-in: set up the local identity provider (Dex), oauth2-proxy and the "
        "sign-in gateway in front of every web UI. People then use the same account for the "
        "query engine, and see the same there. Without it there is no sign-in."
    ),
)
@click.option(
    "--no-auth",
    is_flag=True,
    help=(
        "No sign-in (the default): every request acts as dev_user with admin rights. "
        "Pass it to set this up outside loopback development too."
    ),
)
@click.option(
    "--production",
    is_flag=True,
    help="Render the production deployment profile without core host ports.",
)
@click.option(
    "--publish-all-interfaces",
    is_flag=True,
    help="Publish generated host ports on all interfaces instead of loopback (LAN exposure).",
)
@click.option(
    "--allow-default-credentials",
    is_flag=True,
    help=(
        "With --production, accept bundled default or reused passwords (warns instead of refusing)."
    ),
)
@click.option(
    "--allow-insecure",
    is_flag=True,
    help="Allow generated local secrets on platforms that cannot enforce 0600 permissions.",
)
@click.option(
    "--tls",
    "tls",
    is_flag=True,
    help=(
        "Serve PostgreSQL, MinIO, Nessie and Trino over TLS with a generated local CA "
        "(.phlo/certs) and record `tls: {enabled: true}` in phlo.yaml. With --force, "
        "leaf certificates are reissued; the CA is kept."
    ),
)
@click.option(
    "--query-auth/--no-query-auth",
    "query_auth",
    default=None,
    help=(
        "Make the query engine (Trino) accept only the stack's own identities, each "
        "with a generated password and read or write access, and record "
        "`query_auth: {enabled: true}` in phlo.yaml. Turns on --tls, which carries the "
        "passwords. --auth turns it on too; --no-query-auth leaves it out."
    ),
)
@click.option(
    "--secure",
    is_flag=True,
    help=(
        "Turn on the hardened set in one go: --tls, --query-auth, and the settings each "
        "installed service declares for a hardened stack (MinIO encryption at rest, the "
        "Trino query audit log), recorded in phlo.yaml. Settings already in phlo.yaml are "
        "kept. Off by default."
    ),
)
@click.option(
    "--encrypt-secrets",
    is_flag=True,
    help="Encrypt the generated secrets with SOPS and age in .phlo/secrets.sops.env, "
    "which can be committed. Off by default; `phlo secrets encrypt` turns it on later.",
)
@click.option(
    "--profile",
    "profiles",
    multiple=True,
    help="Enable optional profile services (e.g., --profile observability --profile api)",
)
@click.option(
    "--port-offset",
    "port_offset",
    type=click.IntRange(0, 50000),
    default=None,
    help="Shift every service's default host port by this offset and record ports.offset in phlo.yaml.",
)
@click.option(
    "--auto-ports",
    "auto_ports",
    is_flag=True,
    help="Automatically pick free host ports for colliding services and record ports.auto in phlo.yaml.",
)
@click.option(
    "--proxy-only",
    "proxy_only",
    is_flag=True,
    help="When an ingress proxy is enabled, omit direct host ports for proxied web UI pages (data services keep their ports).",
)
@click.option(
    "--shared-names",
    "shared_names",
    is_flag=True,
    help="Serve containerized web pages via the shared host proxy (<service>.<project>.phlo.localhost).",
)
@json_option
@json_result(
    lambda **options: {
        "initialized": ".phlo",
        "project": options["project_name"] or get_project_name(),
        "profiles": list(options["profiles"]),
        "production": options["production"],
    }
)
@require_mutation_authorization("services.init")
@show.while_working(lambda **_: "Setting up the project's services")
def init_cmd(
    force: bool,
    project_name: str | None,
    dev: bool,
    no_dev: bool,
    phlo_source: str | None,
    service_dev: bool,
    observatory_dev: bool | None,
    auth: bool,
    no_auth: bool,
    production: bool,
    publish_all_interfaces: bool,
    allow_default_credentials: bool,
    allow_insecure: bool,
    tls: bool,
    query_auth: bool | None,
    secure: bool,
    encrypt_secrets: bool,
    profiles: tuple[str, ...],
    port_offset: int | None,
    auto_ports: bool,
    proxy_only: bool,
    shared_names: bool,
):
    """Prepare the project's services: write their settings and passwords in .phlo/.

    Renders Docker Compose configuration for the services of the installed
    phlo packages. With phlo[defaults] that is PostgreSQL, MinIO and Nessie
    (storage), Trino (query), Dagster (orchestration) and, in development,
    phlo-api with Observatory signed in as the local dev user on loopback.
    Other packages add their services when installed; `phlo services add`
    renders optional ones, and --profile renders a whole profile.

    Use --dev to mount local phlo source for development iteration.
    Use --service-dev to opt into service-specific `dev:` runtimes as well.
    Use --no-dev to explicitly generate config without dev mounts.

    Examples:
        phlo services init
        phlo services init --name my-lakehouse
        phlo services init --force
        phlo services init --profile observability
        phlo services init --profile api --profile observability
        phlo services init --dev
        phlo services init --dev --phlo-source ../../src/phlo
        phlo services init --dev --service-dev
        phlo services init --no-dev --force  # Regenerate without dev mode
        phlo services init --production --no-dev
        phlo services init --production --no-dev --allow-default-credentials
        phlo services init --publish-all-interfaces  # Expose host ports to the LAN
        phlo services init --auth  # Require sign-in for every web UI
        phlo services init --no-auth --publish-all-interfaces  # No sign-in, on the LAN
        phlo services init --tls  # TLS inside the stack (CA in .phlo/certs/ca.crt)
        phlo services init --tls --force  # Reissue leaf certificates
        phlo services init --query-auth  # Trino accepts only the stack's identities
    """
    if runs_without_containers(Path.cwd()):
        from phlo.cli.commands.services import processes

        processes.refuse_container_options(
            {
                "--dev": dev,
                "--service-dev": service_dev,
                "--observatory-dev": observatory_dev,
                "--auth": auth,
                "--production": production,
                "--publish-all-interfaces": publish_all_interfaces,
                "--tls": tls,
                "--query-auth": query_auth,
                "--secure": secure,
                "--profile": profiles,
                "--port-offset": port_offset,
                "--auto-ports": auto_ports,
                "--proxy-only": proxy_only,
                "--shared-names": shared_names,
            }
        )
        _say_ready(any_service=bool(set_up(encrypt=encrypt_secrets)))
        return
    phlo_dir = get_phlo_dir()
    config_file = Path.cwd() / PHLO_CONFIG_FILE
    _check_auth_flags(observatory_dev, auth, no_auth, production, publish_all_interfaces)

    marker = phlo_dir / ".gitignore"
    shared_layout = marker.is_file() and SHARED_LAYOUT_MARKER in marker.read_text(encoding="utf-8")
    new_layout = not phlo_dir.exists() or _is_uninitialized_phlo_dir(phlo_dir)
    preserve_shared = shared_layout and not force
    preserve_generation = preserve_shared and (phlo_dir / "docker-compose.yml").exists()
    if (
        phlo_dir.exists()
        and not force
        and not shared_layout
        and not _is_uninitialized_phlo_dir(phlo_dir)
    ):
        raise user_error(
            f"Directory {phlo_dir} already exists",
            run="phlo services init --force",
            reason_code="project_exists",
        )

    dev, phlo_src_path = _resolve_dev_mode(
        dev,
        no_dev or (bool(observatory_dev or auth) and not dev),
        service_dev,
        production,
        phlo_source,
        phlo_dir,
    )
    _require_project_folder(config_file)

    _refuse_second_name(config_file, project_name)
    # Derive project name from directory if not specified
    if not project_name:
        project_name = Path.cwd().name.lower().replace(" ", "-").replace("_", "-")

    # Create phlo.yaml config file in project root (only if it doesn't exist)
    if not config_file.exists():
        config_content = project_config(project_name, f"{project_name} data lakehouse")
        config_file.write_text(config_content, encoding="utf-8")
        show.detail(f"Created: {PHLO_CONFIG_FILE}")
    else:
        show.detail(f"Using existing: {PHLO_CONFIG_FILE}")

    # Create .phlo directory
    phlo_dir.mkdir(parents=True, exist_ok=True)
    if new_layout:
        marker.write_text(render_shared_gitignore([]), encoding="utf-8")
        shared_layout = True
    if shared_layout:
        create_shared_layout(phlo_dir)

    # Discover services
    discovery = ServiceDiscovery()
    all_services = discovery.discover()

    if not all_services:
        raise user_error(
            "No installed package brings a service",
            run="phlo packages search",
            reason_code="no_services",
        )

    _record_security_choices(
        config_file,
        discovery,
        all_services,
        profiles,
        tls=tls,
        query_auth=query_auth,
        auth=auth,
        secure=secure,
    )
    _record_port_choices(
        config_file,
        port_offset=port_offset,
        auto_ports=auto_ports,
        proxy_only=proxy_only,
        shared_names=shared_names,
    )

    # Load existing phlo.yaml config for user overrides
    existing_config = project_settings(config_file.parent)
    signed_in = _apply_observatory_dev(
        existing_config,
        project_name,
        phlo_dir,
        config_file,
        explicit=bool(observatory_dev or auth or no_auth),
        no_auth=not auth,
        automatic=observatory_dev is None
        and not (auth or no_auth)
        and _wants_local_observatory(
            existing_config, all_services, production, publish_all_interfaces
        ),
    )
    user_overrides = _get_service_overrides(existing_config)
    # Service selection and inline-service discovery use the same effective
    # overrides as Compose generation, plus the project's enabled/disabled
    # lists (`phlo services add`/`remove`), so a re-init keeps the selection.
    legacy_services = existing_config.get("services")
    selection_lists = (
        {key: legacy_services[key] for key in ("enabled", "disabled") if key in legacy_services}
        if isinstance(legacy_services, dict)
        else {}
    )
    existing_config["services"] = {**user_overrides, **selection_lists}
    env_overrides = _get_env_overrides(existing_config)
    existing_env_local = read_project_secrets(phlo_dir, as_written=True)
    if production:
        env_overrides = _production_env_overrides(
            env_overrides, existing_env_local, allow_default_credentials
        )

    selection_plan, services_to_install = _select_initial_services(
        discovery, all_services, existing_config, user_overrides, env_overrides, profiles
    )
    _record_profile_services(config_file, selection_plan, profiles)
    services_to_install = apply_project_tls(
        services_to_install,
        existing_config,
        phlo_dir,
        force=force,
        allow_insecure=allow_insecure,
    )
    services_to_install = apply_backup_overlays(services_to_install, existing_config)
    # Same precedence as `phlo services start`: the shell wins over the files.
    if unsupported := unsupported_env_settings(
        services_to_install, {**existing_env_local, **env_overrides, **os.environ}
    ):
        raise click.ClickException(" ".join(unsupported))
    env_overrides = apply_sign_in_defaults(services_to_install, env_overrides, existing_config)
    # Read again: the services of the profiles asked for were enabled above.
    env_overrides = apply_notebook_defaults(
        services_to_install, env_overrides, project_settings(config_file.parent)
    )
    env_overrides = apply_action_defaults(services_to_install, env_overrides)
    env_overrides = apply_preview_defaults(
        services_to_install, env_overrides, existing_config.get("environments")
    )
    env_overrides = _apply_init_port_defaults(
        services_to_install,
        env_overrides,
        existing_config,
        config_file=config_file,
        profiles=profiles,
        project_name=project_name,
        port_offset=port_offset,
        auto_ports=auto_ports,
        shared_names=shared_names,
    )
    effective_proxy_only = _proxy_only_now(existing_config, services_to_install)
    _warn_secret_env_overrides(env_overrides, services_to_install)
    grant_dev_access(
        phlo_dir.parent, services_to_install, existing_config.get("environments") or {}
    )

    # Generate docker-compose.yml
    composer = ComposeGenerator(discovery, host_identity=project_container_host_identity())
    try:
        warn_unlisted_query_readers(existing_config, check_access_policies(existing_config))
        service_files = prepare_service_files(
            services_to_install, phlo_dir, user_overrides=user_overrides
        )
    except (ValueError, OSError) as exc:
        raise user_error("cannot prepare service files", details={"Error": str(exc)}) from exc
    _rewrite_tls_files(service_files, services_to_install, existing_config)
    # Stage build inputs only after service-file validation succeeds.
    env_overrides = apply_uv_lock_env_override(phlo_dir, env_overrides)
    limits = container_limits(existing_config)
    env_values = {
        **authentication_env(existing_config),
        **os.environ,
        **env_overrides,
        **existing_env_local,
    }
    compose_content = generate_compose_or_fail(
        composer,
        services_to_install,
        phlo_dir,
        dev_mode=dev,
        service_dev_mode=service_dev,
        phlo_src_path=phlo_src_path,
        user_overrides=user_overrides,
        env_values=env_values,
        deployment_profile="production" if production else "development",
        publish_all_interfaces=publish_all_interfaces,
        proxy_only=effective_proxy_only,
        container_limits=limits,
    )

    portable_content = None
    if shared_layout and (dev or service_dev):
        portable_content = composer.generate_compose(
            services_to_install,
            phlo_dir,
            user_overrides=user_overrides,
            env_values=env_values,
            publish_all_interfaces=publish_all_interfaces,
            proxy_only=effective_proxy_only,
            container_limits=limits,
        )
    compose_file = phlo_dir / "docker-compose.yml"
    kept_stale = write_compose_layers(
        phlo_dir,
        compose_content,
        portable_rendered=portable_content,
        preserve_shared=preserve_shared,
        production=production,
    )
    _report_compose_file(compose_file, kept_stale=kept_stale)

    env_overrides |= public_url_settings(
        compose_content,
        services_to_install,
        env_values,
        phlo_dir,
        proxy_only=effective_proxy_only,
    )

    # Generate .env + .env.local
    env_file = env_defaults_path(phlo_dir)
    env_local_file = env_secrets_path(phlo_dir)
    env_content = composer.generate_env(services_to_install, env_overrides=env_overrides)
    env_local_content = composer.generate_env_local(
        services_to_install,
        env_overrides=env_overrides,
        existing_values=existing_env_local,
    )
    env_file.parent.mkdir(parents=True, exist_ok=True)
    env_file.write_text(env_content, encoding="utf-8")
    show.detail(f"Created: {env_file.relative_to(Path.cwd())}")
    env_local_file = _write_initial_secrets(
        phlo_dir,
        env_local_file,
        env_local_content,
        shared_layout,
        allow_insecure,
        encrypt=encrypt_secrets,
    )

    _write_initial_gitignore(phlo_dir, shared_layout, composer, services_to_install)

    # Create volumes directory
    volumes_dir = phlo_dir / "volumes"
    volumes_dir.mkdir(exist_ok=True)
    prepare_api_runtime_directories(phlo_dir, (service.name for service in services_to_install))

    # Copy service files (Dockerfiles, configs, etc.). A forced regeneration
    # replaces hand edits, so keep a copy of each and say how to keep the change.
    replaced = (
        ([], None)
        if preserve_shared
        else replaced_local_edits(phlo_dir, service_files, services_to_install)
    )
    copied_files = service_files.write(overwrite=not preserve_shared)
    for f in copied_files:
        show.detail(f"Created: .phlo/{f}")
    report_replaced_local_edits(*replaced)

    # Never adopt existing customized files during a preserving re-init.
    _record_initial_generation(
        phlo_dir,
        copied_files,
        preserve_existing=preserve_generation,
        allow_insecure=allow_insecure,
        sign_in=signed_in,
    )

    _show_rendered_services(phlo_dir / "docker-compose.yml", Path.cwd(), services_to_install)
    if available_profiles := discovery.get_available_profiles():
        show.detail(f"Optional profiles: {', '.join(sorted(available_profiles))}")
    _show_secrets_location(phlo_dir, env_local_file)
    if project_tls_enabled(existing_config):
        show.fact("TLS", "trust .phlo/certs/ca.crt on this host; phlo services ports says how")
    _say_ready()


def _say_ready(*, any_service: bool = True) -> None:
    if not any_service:
        show.done(
            "The project is set up, and has no services yet",
            next=[("phlo services add observatory", "add the web app")],
        )
        return
    show.done(
        "The project's services are ready to start",
        next=[
            ("phlo services start", "start them"),
            ("phlo doctor", "check this machine first"),
        ],
    )


def create_shared_layout(phlo_dir: Path) -> None:
    """Create the folders and git settings of the .phlo layout that can be committed."""
    phlo_dir.mkdir(parents=True, exist_ok=True)
    marker = phlo_dir / ".gitignore"
    if not marker.exists():
        marker.write_text(render_shared_gitignore([]), encoding="utf-8")
    (phlo_dir / "overrides").mkdir(exist_ok=True)
    (phlo_dir / "secrets").mkdir(exist_ok=True)
    attributes = phlo_dir / ".gitattributes"
    if not attributes.exists():
        attributes.write_text("* text=auto eol=lf\n", encoding="utf-8")
    keep_out_of_builds(phlo_dir, "data", PROJECT_DATA)


def _check_auth_flags(
    observatory_dev: bool | None,
    auth: bool,
    no_auth: bool,
    production: bool,
    publish_all_interfaces: bool,
) -> None:
    exposed = production or publish_all_interfaces
    if auth and no_auth:
        raise click.UsageError("Choose one of --auth and --no-auth.")
    if (auth or no_auth) and observatory_dev is False:
        raise click.UsageError("--no-observatory-dev leaves authentication to you.")
    if auth and exposed:
        raise click.UsageError(
            "The local sign-in is for development on loopback ports. Configure your own "
            "identity provider (see the Secure the stack guide), or pass --no-auth."
        )
    if observatory_dev and not no_auth and production:
        raise click.UsageError(
            "--observatory-dev with --production needs --no-auth, or your own identity "
            "provider (see the Secure the stack guide)."
        )


def _show_secrets_location(phlo_dir: Path, env_local_file: Path) -> None:
    if secrets_form(phlo_dir) == "provider":
        said = "in the secret manager that phlo.yaml names (secrets.provider)"
    elif env_local_file == encrypted_secrets_path(phlo_dir):
        said = f"encrypted in {env_local_file.relative_to(Path.cwd())}"
    else:
        said = f"in {env_local_file.relative_to(Path.cwd())}"
    show.fact("Credentials", f"{said}; phlo secrets get NAME reads one")


def _write_initial_secrets(
    phlo_dir: Path,
    plaintext_file: Path,
    content: str,
    shared_layout: bool,
    allow_insecure: bool,
    *,
    encrypt: bool = False,
) -> Path:
    """Write the generated secrets in the form the project already uses.

    A new project gets the plaintext file unless ``encrypt`` asks for SOPS and
    age; encryption is opt-in, so a plain local init needs no key. A project
    that already encrypts keeps doing so. The legacy layout has nowhere to put
    an encrypted file.
    """
    form = secrets_form(phlo_dir)
    if form == "provider":
        if encrypt:
            raise click.ClickException(
                "phlo.yaml keeps the secrets in a secret manager (secrets.provider), so "
                "--encrypt-secrets does not apply."
            )
        write_project_secrets(phlo_dir, parse_dotenv(content))
        provider = project_provider(phlo_dir)
        assert provider is not None
        show.detail(f"Stored the generated credentials in {provider.describe()}")
        return plaintext_file
    if encrypt and not shared_layout:
        raise user_error(
            "--encrypt-secrets needs the shared .phlo layout; move the project to it first.",
            run="phlo services migrate",
            reason_code="layout_outdated",
        )
    if form == "plaintext" or (form == "absent" and not encrypt):
        with recording_changes(phlo_dir):
            write_sensitive_file(plaintext_file, content, allow_insecure=allow_insecure)
        show.detail(f"Created: {plaintext_file.relative_to(Path.cwd())}")
        return plaintext_file
    created_key: Path | None = None
    if form == "absent":
        _, created_key = own_recipient()
    path = write_project_secrets(phlo_dir, parse_dotenv(content), encrypt=True)
    recipients = ", ".join(project_recipients(phlo_dir))
    show.detail(f"Created: {path.relative_to(Path.cwd())} (encrypted to {recipients})")
    if created_key is not None:
        show.warning(
            f"Created an age key in {created_key}. Back it up somewhere safe: without it "
            "nobody can start this lakehouse or restore its backups."
        )
    return path


def _report_compose_file(compose_file: Path, *, kept_stale: bool) -> None:
    """Say whether the Compose file was written, or kept although it is out of date.

    A re-init keeps the shared file other checkouts use; changes to phlo.yaml
    (or a newer phlo) only reach it on a forced regeneration.
    """
    shown = compose_file.relative_to(Path.cwd())
    if not kept_stale:
        show.detail(f"Created: {shown}")
        return
    show.detail(f"Kept: {shown}")
    show.warning(
        f"phlo.yaml or phlo now generates a different {shown}, which this "
        "re-init kept. To apply phlo.yaml changes run `phlo services init --force` "
        "(hand edits are kept as copies in .phlo/replaced-edits); after upgrading "
        "phlo use `phlo upgrade plan`."
    )


def _record_initial_generation(
    phlo_dir: Path,
    copied_files: list[str],
    *,
    preserve_existing: bool,
    allow_insecure: bool,
    sign_in: bool = False,
) -> None:
    if preserve_existing:
        return
    generated = [".phlo/docker-compose.yml", *(f".phlo/{name}" for name in copied_files)]
    if sign_in:
        # The local sign-in files are generated too; record them so a later
        # reviewed upgrade can repeat the activation instead of refusing it.
        generated.extend(sign_in_files(Path.cwd()))
    if (phlo_dir / "overrides/compose.host.yaml").is_file():
        generated.append(".phlo/overrides/compose.host.yaml")
    baseline = json.loads(generation_baseline(Path.cwd(), generated))
    if not sign_in:
        # A re-init leaves an earlier automatic sign-in alone; keep its record.
        baseline["files"].update(_recorded_sign_in(phlo_dir / BASELINE))
        baseline["files"] = dict(sorted(baseline["files"].items()))
    write_sensitive_file(
        phlo_dir / BASELINE,
        json.dumps(baseline, indent=2) + "\n",
        allow_insecure=allow_insecure,
    )


def _rewrite_tls_files(plan, services: list[ServiceDefinition], config: dict) -> None:
    """With TLS on, rewrite the bundled files it replaces (Trino's config) even when a
    re-init otherwise preserves the existing ones."""
    if project_tls_enabled(config):
        plan.overridden.update(
            spec["dest"] for service in services for spec in service.tls.get("files", [])
        )


def _record_tls(config_file: Path, *, requested: bool) -> None:
    """Record ``tls: {enabled: true}`` in phlo.yaml so later regenerations keep TLS on."""
    _record_enabled(
        config_file,
        "tls",
        requested=requested,
        comment="TLS inside the stack (certificates in .phlo/certs)",
    )


def _record_query_auth(config_file: Path, *, requested: bool) -> None:
    """Record ``query_auth: {enabled: true}``, and TLS, which carries the passwords."""
    _record_tls(config_file, requested=requested)
    _record_enabled(
        config_file,
        "query_auth",
        requested=requested,
        comment="Query engines accept only the stack's identities, each with its own password",
    )


def _record_query_auth_off(config_file: Path) -> None:
    """Record that query engines ask nobody to sign in. TLS stays as it is."""
    config = project_settings(config_file.parent)
    block = config.get("query_auth")
    if isinstance(block, dict) and block.get("enabled") is True:
        config["query_auth"] = {**block, "enabled": False}
        write_project_document(config_file.parent, config)
        show.detail(f"Turned off in {PHLO_CONFIG_FILE}: query_auth")


def _record_enabled(config_file: Path, key: str, *, requested: bool, comment: str) -> None:
    """Record ``<key>: {enabled: true}`` in phlo.yaml, keeping any other settings of it."""
    if not requested:
        return
    config = project_settings(config_file.parent)
    block = config.get(key)
    if isinstance(block, dict) and block.get("enabled") is True:
        return
    if key in config:
        config[key] = {**(block if isinstance(block, dict) else {}), "enabled": True}
        write_project_document(config_file.parent, config)
    else:
        text = config_file.read_text(encoding="utf-8")
        config_file.write_text(
            f"{text.rstrip()}\n\n# {comment}\n{key}:\n  enabled: true\n",
            encoding="utf-8",
        )
    show.detail(f"Enabled in {PHLO_CONFIG_FILE}: {key}")


def _record_security_choices(
    config_file: Path,
    discovery: ServiceDiscovery,
    all_services: dict[str, ServiceDefinition],
    profiles: tuple[str, ...],
    *,
    tls: bool,
    query_auth: bool | None,
    auth: bool,
    secure: bool,
) -> None:
    """Record the opt-in hardening the flags ask for; ``secure`` asks for all of it."""
    _record_tls(config_file, requested=tls or secure)
    if query_auth is None and auth:
        # Whoever signs in to the web pages gets the same answer from the query engine.
        query_auth = any(
            service.query_auth
            for service in _chosen_services(config_file, discovery, all_services, profiles)
        )
    if query_auth is False:
        _record_query_auth_off(config_file)
    else:
        _record_query_auth(config_file, requested=bool(query_auth or secure))
    if secure:
        _record_hardening(config_file, discovery, all_services, profiles)


def _record_port_choices(
    config_file: Path,
    *,
    port_offset: int | None,
    auto_ports: bool,
    proxy_only: bool,
    shared_names: bool,
) -> None:
    """Persist requested port allocation and proxy flags under ``ports:`` in phlo.yaml."""
    updates: dict[str, Any] = {}
    if port_offset is not None:
        updates["offset"] = port_offset
    if auto_ports:
        updates["auto"] = True
    if proxy_only:
        updates["proxy_only"] = True
    if shared_names:
        updates["shared_names"] = True
    if not updates:
        return
    config = project_settings(config_file.parent)
    existing = config.get("ports")
    merged = {**(existing if isinstance(existing, dict) else {}), **updates}
    if existing == merged:
        return
    config["ports"] = merged
    write_project_document(config_file.parent, config)


def _proxy_only_now(config: Mapping[str, Any], services: Sequence[ServiceDefinition]) -> bool:
    """Whether web pages lose their ports, saying so when they can't yet."""
    now = ports_proxy_only(config, services)
    if proxy_only_requested(config) and not now:
        show.warning(
            "The web pages keep their ports until the project has a proxy: "
            "phlo services init --profile proxy"
        )
    return now


def _persist_allocated_ports(config_file: Path, allocated_ports: Mapping[str, str]) -> None:
    if not allocated_ports:
        return
    config = project_settings(config_file.parent)
    existing_env = config.get("env")
    env_block = dict(existing_env) if isinstance(existing_env, dict) else {}
    changed = False
    for key, value in allocated_ports.items():
        if key not in env_block:
            env_block[key] = int(value) if value.isdigit() else value
            changed = True
    if not changed:
        return
    config["env"] = env_block
    write_project_document(config_file.parent, config)


def _apply_init_port_defaults(
    services: Sequence[ServiceDefinition],
    env_overrides: Mapping[str, Any],
    existing_config: Mapping[str, Any],
    *,
    config_file: Path,
    profiles: tuple[str, ...],
    project_name: str | None,
    port_offset: int | None,
    auto_ports: bool,
    shared_names: bool,
) -> dict[str, Any]:
    enabled_names, _ = get_enabled_disabled_service_names(dict(existing_config))
    observer_active = "observability" in profiles or "phlo-observer" in enabled_names
    allocated_ports: dict[str, str] = {}
    try:
        resolved = apply_port_defaults(
            services,
            env_overrides,
            existing_config,
            project_name=project_name or str(existing_config.get("name") or get_project_name()),
            project_root=config_file.parent,
            port_offset=port_offset,
            auto_ports=auto_ports or None,
            shared_names=shared_names or None,
            observer_enabled=observer_active,
            enabled_services=enabled_names,
            allocated_ports_out=allocated_ports,
        )
    except ValueError as exc:
        raise click.ClickException(str(exc)) from exc
    _persist_allocated_ports(config_file, allocated_ports)
    record_project_ports(
        config_file.parent,
        collect_effective_host_ports(services, resolved, enabled_services=enabled_names),
    )
    return resolved


def _leaf_paths(value: object, path: str) -> list[str]:
    if isinstance(value, Mapping) and value:
        return [leaf for key, item in value.items() for leaf in _leaf_paths(item, f"{path}.{key}")]
    return [path]


def _merge_missing(target: dict, suggested: Mapping[str, Any], path: str = "") -> list[str]:
    """Add the keys of ``suggested`` that ``target`` lacks; return their dotted paths."""
    added: list[str] = []
    for key, value in suggested.items():
        dotted = f"{path}{key}"
        if key not in target:
            target[key] = copy.deepcopy(value)
            added.extend(_leaf_paths(value, dotted))
        elif isinstance(target[key], dict) and isinstance(value, Mapping):
            added.extend(_merge_missing(target[key], value, f"{dotted}."))
    return added


def _chosen_services(
    config_file: Path,
    discovery: ServiceDiscovery,
    all_services: dict[str, ServiceDefinition],
    profiles: tuple[str, ...],
) -> list[ServiceDefinition]:
    """The services that the project runs, as phlo.yaml has them now."""
    config = project_settings(config_file.parent)
    return _select_initial_services(
        discovery,
        all_services,
        config,
        _get_service_overrides(config),
        _get_env_overrides(config),
        profiles,
    )[1]


def _record_hardening(
    config_file: Path,
    discovery: ServiceDiscovery,
    all_services: dict[str, ServiceDefinition],
    profiles: tuple[str, ...],
) -> None:
    """Record, in phlo.yaml, the hardening settings the selected services declare.

    Each service's ``hardening`` block names phlo.yaml settings for a hardened
    stack. A setting the project already has, whatever its value, is the
    project's choice and is kept.
    """
    config = project_settings(config_file.parent)
    added: list[str] = []
    for service in _chosen_services(config_file, discovery, all_services, profiles):
        if isinstance(service.hardening, Mapping):
            added.extend(_merge_missing(config, service.hardening))
    if added:
        changed = changed_names(write_project_document(config_file.parent, config))
        for name in added:
            show.detail(f"Enabled in {changed}: {name}")
    show.fact(
        "Your choice",
        "access_policies (who sees which tables), sign-in for the web UIs (--auth), encrypted "
        "secrets (--encrypt-secrets) and MinIO audit logging (needs an endpoint)",
    )
    show.then("phlo doctor --security", "see what hardening is left")


def _record_profile_services(
    config_file: Path, selection_plan: ServiceSelectionPlan, profiles: tuple[str, ...]
) -> None:
    """Enable the requested profiles' services in phlo.yaml.

    A plain ``phlo services start`` starts enabled services, and a later
    regeneration (``phlo services add``, ``phlo upgrade``) keeps them, so the
    profiles chosen here keep working without repeating ``--profile``.
    """
    requested = {profile.strip() for profile in profiles if profile.strip()}
    names = [
        service.name for service in selection_plan.selected_services if service.profile in requested
    ]
    if not names:
        return
    config = project_settings(config_file.parent)
    enabled, disabled = get_enabled_disabled_service_names(config)
    services = config.get("services")
    if not isinstance(services, dict):
        services = config["services"] = {}
    listed = services.get("enabled")
    listed_names = [str(name) for name in listed] if isinstance(listed, list) else []
    added = sorted(name for name in names if name not in disabled and name not in enabled)
    if not added:
        return
    services["enabled"] = sorted({*listed_names, *added})
    changed = changed_names(write_project_document(config_file.parent, config))
    show.detail(f"Enabled in {changed}: {', '.join(added)}")


def _require_project_folder(config_file: Path) -> None:
    """Refuse to generate a stack into a folder that holds something other than a project.

    An empty folder still gets a standalone ``phlo.yaml``; a folder with other files but
    no ``phlo.yaml`` usually means ``phlo init`` refused to run there.
    """
    if config_file.exists():
        return
    project_root = config_file.parent
    other = sorted(
        entry.name for entry in project_root.iterdir() if entry.name not in {".phlo", ".DS_Store"}
    )
    if not other:
        return
    raise user_error(
        f"{project_root} has no {PHLO_CONFIG_FILE} but isn't empty, so it doesn't look like a "
        "phlo project. Create the project here first (add --force if you want the project "
        "files alongside what is already in the folder), then run `phlo services init`.",
        run="phlo init",
        reason_code="project_not_initialised",
    )


def sign_in_files(root: Path) -> list[str]:
    """What setting up the local Observatory writes outside .phlo."""
    return [*project_file_names(root), ROLES_FILE, POLICIES_FILE]


def _recorded_sign_in(path: Path) -> dict[str, str | None]:
    try:
        recorded = json.loads(path.read_text(encoding="utf-8")).get("files") or {}
    except (OSError, ValueError, AttributeError):
        return {}
    return {name: digest for name, digest in recorded.items() if not name.startswith(".phlo/")}


def _apply_observatory_dev(
    config: dict,
    project_name: str,
    phlo_dir: Path,
    config_file: Path,
    *,
    explicit: bool,
    automatic: bool,
    no_auth: bool = False,
    enable: Sequence[str] = ("phlo-api", "observatory"),
) -> bool:
    """Set up the local Observatory when asked, or by default in development.

    Observatory is part of the default local stack: with the API and UI
    installed and no authentication configured, it is set up without a flag,
    without sign-in. ``--auth`` adds sign-in. Only an explicit flag turns a
    refusal into an error.
    """
    _restore_local_access(config, phlo_dir.parent)
    if not (explicit or automatic):
        return False
    if not no_auth and _signs_people_in(config):
        return True
    try:
        _configure_observatory_dev(
            config,
            project_name,
            phlo_dir,
            config_file,
            no_auth=no_auth,
            allow_non_development=explicit,
            enable=enable,
        )
    except click.ClickException as exc:
        if explicit:
            raise
        show.warning(f"Local Observatory not configured: {exc.message}")
        return False
    if no_auth:
        _say_no_sign_in(phlo_dir.parent)
    return True


def _signs_people_in(config: Mapping[str, Any]) -> bool:
    """Whether the project has sign-in already, with the account that phlo brings or its own."""
    services = config.get("services") or {}
    return config.get("authentication") == {"provider": "jwt"} and bool(
        (services.get("oauth2-proxy") or {}).get("enabled")
    )


def _say_no_sign_in(root: Path) -> None:
    """Say what running without sign-in means here, and what changes it."""
    if runs_without_containers(root):
        # Its web app and API listen to this machine alone, and it has no sign-in of its own.
        show.fact("Access", "this machine only, no sign-in")
        show.then("phlo share on", "let other people in")
        return
    show.fact(
        "Access",
        "no sign-in: anyone who can reach the web UI and API ports acts as "
        f"{NO_AUTH_USER} with admin rights",
    )
    show.then("phlo services init --auth", "ask people to sign in")


def _render_project_config(root: Path, original: dict, config: dict) -> dict[str, str]:
    """Return phlo.yaml and the files it includes with ``config``'s changes, with their comments.

    New top-level sections are appended to phlo.yaml. When a section that already
    exists changes, only the changed keys' lines are rewritten, in the file that has it.
    """
    files = project_files_or_new(root)
    changed = [key for key in config if config[key] != original.get(key)]
    main = files.texts[PHLO_CONFIG_FILE]
    if not main.strip() or any(key in original for key in changed):
        return files.holding(config).texts
    added = dump_yaml({key: config[key] for key in changed})
    text = f"{main.rstrip()}\n\n# Local sign-in (development only)\n{added}"
    return {**files.texts, PHLO_CONFIG_FILE: text}


def _wants_local_observatory(
    config: dict,
    all_services: dict,
    production: bool,
    publish_all_interfaces: bool,
    needs: AbstractSet[str] = frozenset({"phlo-api", "observatory"}),
) -> bool:
    """Return whether init should set up the local Observatory without a flag.

    Only a development, loopback-only stack with ``needs`` installed and
    no authentication of its own qualifies; it gets no sign-in unless asked. Anything else keeps its settings.
    """
    from phlo.config.env import load_project_env
    from phlo.security.mode import is_regulated

    if production or publish_all_interfaces or is_regulated():
        return False
    if not needs <= set(all_services):
        return False
    if config.get("authentication"):
        return False
    _enabled, disabled = get_enabled_disabled_service_names(config)
    if disabled & needs:
        return False
    environment = load_project_env(Path.cwd()).get("PHLO_ENVIRONMENT", "development")
    return environment.lower() in {"dev", "development", "local", "test"}


def warn_observatory_dev_outside_development(environment: str) -> None:
    """Warn loudly that the local dev identity is being set up outside development."""
    message = (
        f"--observatory-dev in environment {environment!r}: everyone who can reach "
        "Observatory is signed in as the local dev user with admin privileges. "
        "PHLO_ENVIRONMENT is left as configured."
    )
    logger.warning("observatory_dev_outside_development", environment=environment)
    show.warning(f"{message}")


def _check_observatory_environment(environment: str, allow_non_development: bool) -> bool:
    """Return whether ``environment`` is development; refuse or warn otherwise."""
    from phlo.security.mode import is_regulated

    development = environment.lower() in {"dev", "development", "local", "test"}
    if is_regulated() or (not development and not allow_non_development):
        raise click.ClickException(
            "Observatory development identity is forbidden outside development. "
            "Pass --observatory-dev explicitly to set it up anyway."
        )
    if not development:
        warn_observatory_dev_outside_development(environment)
    return development


def _orchestrator_code_location() -> str:
    """The code location of the project's orchestrator, for its first environment."""
    from phlo.exceptions import PhloConfigError
    from phlo.orchestrators.selection import active_orchestrator_name, get_active_orchestrator

    try:
        return get_active_orchestrator().code_location()
    except PhloConfigError:
        return active_orchestrator_name()


def _require_no_other_provider(effective: Mapping[str, str], *, allowed: str) -> None:
    if effective.get("PHLO_AUTHENTICATION_PROVIDER") not in {None, "", allowed}:
        raise click.ClickException(
            "Remove the conflicting authentication provider before local onboarding."
        )


def _require_local_sign_in(config: dict, effective: Mapping[str, str]) -> None:
    """Refuse local sign-in when its services are missing or another provider is set."""
    missing = sorted(set(LOCAL_SIGN_IN_SERVICES) - set(ServiceDiscovery().discover()))
    if missing:
        raise click.ClickException(
            f"Local sign-in needs the {', '.join(missing)} service(s) from phlo-oauth2-proxy; "
            "install phlo[defaults] or phlo-oauth2-proxy, or use --no-auth."
        )
    _require_no_other_provider(effective, allowed="jwt")
    if config.get("services", {}).get("dex", {}).get("enabled") is False:
        raise click.ClickException(
            "The local identity provider (dex) is disabled in phlo.yaml; configure your own "
            "identity provider instead."
        )


def _own_code_locations(config: dict) -> str | None:
    """Name the setting that has the orchestrator serve other code locations, if any.

    That is another command, or another version of a file that the command
    reads. The rest, such as memory or a port, leaves the location as it is.
    """
    overrides = _get_service_overrides(config)
    for name, service in ServiceDiscovery().discover().items():
        override = overrides.get(name) or {}
        if not service.orchestrator or override.get("enabled") is False:
            continue
        if override.get("command"):
            return f"services.{name}.command"
        command = str(service.compose.get("command") or "")
        for file in override.get("files") or {}:
            if Path(file).name in command:
                return f"services.{name}.files"
    return None


_LOCAL_API = {"authorization": {"backend": "default", "mode": "required"}}


def _own_api(config: Mapping[str, Any]) -> Any:
    """``api`` if it says more than what phlo wrote there itself."""
    return None if config.get("api") == _LOCAL_API else config.get("api")


def _require_untouched_security(config: dict, effective: Mapping[str, str]) -> None:
    """Refuse onboarding over environment mappings or security set up by hand."""
    if effective.get("PHLO_V1_ENVIRONMENTS"):
        raise click.ClickException(
            "Move runtime environment mappings into phlo.yaml before development onboarding."
        )
    if not config.get("environments") and (changed := _own_code_locations(config)):
        raise click.ClickException(
            f"Say under `environments:` in phlo.yaml which code location Observatory shows: "
            f"{changed} makes the orchestrator serve its own."
        )
    if config.get("authentication"):
        raise click.ClickException(
            "Existing authentication must be reviewed manually; it will not be overwritten."
        )
    if config.get("api") or config.get("services", {}).get("phlo-api", {}).get("authorization"):
        raise click.ClickException("Existing API authorization will not be overwritten.")


def _local_access_files(root: Path, user: str, environments: Iterable[str]) -> dict[Path, str]:
    """Return the files that let the local ``user`` do everything on this machine."""
    policies = (
        [
            {
                "policy_id": "observatory-dev-discovery",
                "effect": "allow",
                "principal": {"roles": ["admin"]},
                "action": "platform_metadata.read",
                "resource": {"type": "platform_metadata", "id_pattern": "*"},
            },
            {
                "policy_id": "observatory-dev-admin-read",
                "effect": "allow",
                "principal": {"roles": ["admin"]},
                "action": "admin.read",
                "resource": {"type": "admin", "id_pattern": "*"},
            },
            {
                "policy_id": "observatory-dev-settings-read",
                "effect": "allow",
                "principal": {"roles": ["admin"]},
                "action": "settings.read",
                "resource": {"type": "settings", "id_pattern": "*"},
            },
            {
                "policy_id": "observatory-dev-settings-manage",
                "effect": "allow",
                "principal": {"roles": ["admin"]},
                "action": "settings.manage",
                "resource": {"type": "settings", "id_pattern": "*"},
            },
        ]
        + [
            {
                "policy_id": f"observatory-dev-read-{environment}-{index}",
                "effect": "allow",
                "principal": {"roles": ["admin"]},
                "action": "*.read",
                "resource": {"type": "*", "id_pattern": pattern},
            }
            for environment in environments
            for index, pattern in enumerate((f"env={environment}", f"env={environment}|*"))
        ]
        + dev_platform_read_policies()
    )
    return {
        root / ROLES_FILE: dump_yaml(
            {"roles": {"admin": {}}, "subjects": {"users": {user: ["admin"]}}}
        ),
        root / POLICIES_FILE: dump_yaml({"policies": policies}, sort_keys=True),
    }


def _restore_local_access(config: dict, root: Path) -> None:
    """Write the local user's access again where phlo.yaml counts on it and the files are gone.

    Without them the API refuses everybody. Only the setup that phlo itself writes
    is restored; a project with its own sign-in or rules is left alone.
    """
    if (config.get("api") or {}).get("authorization", {}).get("backend") != "default":
        return
    authentication = config.get("authentication")
    if authentication == NO_AUTH_AUTHENTICATION:
        user = NO_AUTH_USER
    elif authentication == {"provider": "jwt"} and (config.get("services") or {}).get(
        "dex", {}
    ).get("enabled"):
        user = local_subject()
    else:
        return
    files = _local_access_files(root, user, config.get("environments") or {})
    if any(path.exists() or path.is_symlink() for path in files):
        return
    for path, content in files.items():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
    show.detail(f"Restored the access of {user}, which phlo.yaml sets up.")


def _administrator_who_signs_in(root: Path) -> dict[Path, str]:
    """The access files with the local account in place of whoever needed no sign-in."""
    plan = plan_access(
        root,
        (
            RoleGrant(give=True, roles=("admin",), kind="user", names=(local_subject(),)),
            DropUser(NO_AUTH_USER, if_there=True),
        ),
    )
    return {root / change.path: change.after for change in plan.files}


def _configure_observatory_dev(
    config: dict,
    project_name: str,
    phlo_dir: Path,
    config_file: Path,
    *,
    write: bool = True,
    no_auth: bool = False,
    allow_non_development: bool = False,
    enable: Sequence[str] = ("phlo-api", "observatory"),
) -> dict[Path, str]:
    """Add the local development identity through the existing project config.

    Without ``no_auth`` people sign in on the bundled identity provider. With
    ``no_auth`` there is no sign-in: the API treats every request as the local
    ``dev_user``, and the sign-in services stay switched off. A non-development
    ``PHLO_ENVIRONMENT`` warns and is left as configured; for sign-in it needs
    ``allow_non_development`` (an explicit flag) and regulated mode refuses it.
    """
    import copy

    from phlo.config.env import load_project_env
    from phlo.config.project import LOCAL_ENVIRONMENT

    original = copy.deepcopy(config)
    effective = load_project_env(config_file.parent)
    environment = effective.get("PHLO_ENVIRONMENT", "development")
    if no_auth:
        # Running without sign-in is the operator's choice in any environment.
        development = environment.lower() in {"dev", "development", "local", "test"}
        if not development:
            warn_observatory_dev_outside_development(environment)
    else:
        development = _check_observatory_environment(environment, allow_non_development)
    if no_auth:
        _require_no_other_provider(effective, allowed="static")
    else:
        _require_local_sign_in(config, effective)
    root = phlo_dir.parent
    # Without sign-in everyone is one administrator, whom the one that signs in replaces.
    begins = not no_auth and config.get("authentication") == NO_AUTH_AUTHENTICATION
    _require_untouched_security(
        {**config, "authentication": None, "api": _own_api(config)} if begins else config,
        effective,
    )
    if begins and (root / OLD_ACCESS).is_dir() and not (root / ROLES_FILE).is_file():
        raise user_error(
            f"Roles are still in {OLD_ACCESS}/. An upgrade moves them to {ACCESS}/.",
            run="phlo services upgrade",
        )
    if not begins and any((root / name).exists() for name in (ROLES_FILE, POLICIES_FILE)):
        raise click.ClickException(f"Existing files in {ACCESS}/ will not be overwritten.")
    config["authentication"] = (
        copy.deepcopy(NO_AUTH_AUTHENTICATION) if no_auth else {"provider": "jwt"}
    )
    config["api"] = copy.deepcopy(_LOCAL_API)
    # Without sign-in, and outside development, the stack keeps its own environment.
    if development and not no_auth:
        config.setdefault("env", {})["PHLO_ENVIRONMENT"] = "development"
    config.setdefault(
        "environments",
        {
            LOCAL_ENVIRONMENT: {
                "dagster_location": _orchestrator_code_location(),
                "nessie_ref": effective.get("NESSIE_DEFAULT_REF", "main"),
                "compose_project": compose_project_name(config.get("name") or project_name),
            },
        },
    )
    config.setdefault("default_environment", next(iter(config["environments"])))
    services = config.setdefault("services", {})
    for name in (*enable, *(() if no_auth else LOCAL_SIGN_IN_SERVICES)):
        services.setdefault(name, {})["enabled"] = True
    try:
        ProjectConfig.model_validate(config)
    except ValidationError as exc:
        raise click.ClickException(f"phlo.yaml would not be valid: {exc}") from exc
    for name in ("phlo-api", "observatory"):
        if services.get(name, {}).get("ports"):
            raise click.ClickException(
                "Review custom UI/API port overrides before development onboarding."
            )
    files = {
        **{
            config_file.parent / name: text
            for name, text in _render_project_config(config_file.parent, original, config).items()
        },
        **(
            _administrator_who_signs_in(root)
            if begins and (root / ROLES_FILE).is_file()
            else _local_access_files(
                root, NO_AUTH_USER if no_auth else local_subject(), config["environments"]
            )
        ),
    }
    if write:
        (root / ACCESS).mkdir(exist_ok=True)
        for path, content in files.items():
            path.write_text(content, encoding="utf-8")
        from phlo.config.project import clear_config_cache

        clear_config_cache()
        if no_auth:
            show.detail(f"Configured access without sign-in as {NO_AUTH_USER}.")
        else:
            email = effective.get("PHLO_SIGN_IN_EMAIL") or LOCAL_SIGN_IN_EMAIL
            show.detail(f"Configured local sign-in for {email} (loopback only).")
    return files


def _select_initial_services(
    discovery: ServiceDiscovery,
    all_services: dict[str, ServiceDefinition],
    existing_config: dict,
    user_overrides: dict,
    env_overrides: dict,
    profiles: tuple[str, ...],
) -> tuple[ServiceSelectionPlan, list[ServiceDefinition]]:
    inline_services = inline_service_definitions(
        {"services": {**(existing_config.get("services") or {}), **user_overrides}}
    )
    requested_profiles = tuple(
        dict.fromkeys(profile.strip() for profile in profiles if profile.strip())
    )
    available_profiles = discovery.get_available_profiles()
    unknown_profiles = sorted(set(requested_profiles) - available_profiles)
    if unknown_profiles:
        raise user_error(
            f"Unknown profile(s): {', '.join(unknown_profiles)}",
            details={"Available profiles": ", ".join(sorted(available_profiles)) or "none"},
            reason_code="unknown_profile",
        )
    selection_plan = build_service_selection_plan(
        services=all_services,
        config=existing_config,
        profiles=requested_profiles,
        requested_names=[],
    )
    # A profile asked for here is switched on in phlo.yaml once selection is
    # done; the same must hold for this pass, so those services count as
    # running when their clients are given settings.
    profile_selected = sorted(
        service.name
        for service in selection_plan.selected_services
        if service.profile in requested_profiles
    )
    if profile_selected:
        listed = existing_config.setdefault("services", {}).get("enabled")
        already = [str(name) for name in listed] if isinstance(listed, list) else []
        existing_config["services"]["enabled"] = sorted({*already, *profile_selected})
    deduped_services: dict[str, ServiceDefinition] = {}
    for service in [*selection_plan.selected_services, *inline_services]:
        deduped_services[service.name] = service
    services_to_install = _expand_selected_services(
        discovery,
        list(deduped_services.values()),
        additional_services=inline_services,
        excluded=selection_plan.disabled_names,
        project_config=existing_config,
    )
    return selection_plan, services_to_install


def _write_initial_gitignore(
    phlo_dir: Path,
    shared_layout: bool,
    composer: ComposeGenerator,
    services: list[ServiceDefinition],
) -> None:
    gitignore_file = phlo_dir / ".gitignore"
    if shared_layout:
        generated_ignore = composer.generate_gitignore(services)
        existing_ignore = (
            gitignore_file.read_text(encoding="utf-8") if gitignore_file.exists() else ""
        )
        generated_ignore = render_shared_gitignore([], generated_ignore + existing_ignore)
        gitignore_file.write_text(generated_ignore, encoding="utf-8")
    elif not gitignore_file.exists():
        gitignore_file.write_text(".env\n.env.local\nvolumes/\n", encoding="utf-8")
    show.detail(f"Created: {gitignore_file.relative_to(Path.cwd())}")


def _resolve_dev_mode(
    dev: bool,
    no_dev: bool,
    service_dev: bool,
    production: bool,
    phlo_source: str | None,
    phlo_dir: Path,
) -> tuple[bool, str | None]:
    if dev and no_dev:
        raise click.UsageError("Cannot specify both --dev and --no-dev.")
    if service_dev and no_dev:
        raise click.UsageError("Cannot specify both --service-dev and --no-dev.")
    if production and (dev or service_dev):
        raise click.UsageError("Production cannot be combined with --dev or --service-dev.")
    if no_dev:
        dev = False
    if production:
        no_dev = True

    phlo_src_path: str | None = None
    if not dev and not no_dev and not phlo_source and (detected := detect_phlo_source_path()):
        dev = True
        phlo_src_path = detected
        show.detail(f"Dev mode: auto-enabled (path: {phlo_src_path})")
    if service_dev and not dev:
        dev = True
        if not phlo_src_path:
            phlo_src_path = detect_phlo_source_path()
    if dev:
        if phlo_source:
            phlo_source_path = Path(phlo_source)
            if not phlo_source_path.is_absolute():
                phlo_source_path = (Path.cwd() / phlo_source_path).resolve()
            else:
                phlo_source_path = phlo_source_path.resolve()
            resolved_phlo_source = resolve_phlo_package_dir(phlo_source_path)
            if not resolved_phlo_source:
                raise click.UsageError(
                    "--phlo-source must point to the phlo repo root or `src/phlo` package."
                )
            phlo_src_path = str(os.path.relpath(resolved_phlo_source, phlo_dir))
            show.detail(f"Dev mode: using phlo source at {resolved_phlo_source}")
        elif not phlo_src_path:
            phlo_src_path = detect_phlo_source_path()
            if phlo_src_path:
                show.detail(f"Dev mode: auto-detected phlo source (path: {phlo_src_path})")
            else:
                show.warning(
                    "--dev found no phlo source here. Set PHLO_DEV_SOURCE, or pass --phlo-source."
                )
                dev = False
    return dev, phlo_src_path


def set_up(*, encrypt: bool = False) -> list[ServiceDefinition]:
    """Write the settings, credentials and access rules of the enabled services.

    Safe to repeat: credentials and access rules a project already has are kept.
    """
    from phlo.cli.commands.services import container_tools, utils
    from phlo.config.project import clear_config_cache

    root = Path.cwd()
    phlo_dir, config_file = root / ".phlo", root / PROJECT_FILE
    create_shared_layout(phlo_dir)
    known = ServiceDiscovery().discover()
    services = _selected(_enabled(root))
    names = {service.name for service in services}
    config = project_settings(config_file.parent)
    if served := names & {"phlo-api", "observatory"}:
        # The API refuses every request until something says who may call it, so
        # it needs this with or without the Observatory. Neither brings the other.
        _apply_observatory_dev(
            config,
            config.get("name") or root.name,
            phlo_dir,
            config_file,
            explicit=False,
            automatic=_wants_local_observatory(config, known, False, False, served),
            no_auth=True,
            enable=sorted(served - {"phlo-api"}),
        )
        clear_config_cache()
        config = project_settings(config_file.parent)
    stack = container_tools.plan(root, services, config)
    env_defaults_path(phlo_dir).write_text(stack.env, encoding="utf-8")
    _write_initial_secrets(
        phlo_dir,
        env_secrets_path(phlo_dir),
        stack.env_local,
        shared_layout=True,
        allow_insecure=False,
        encrypt=encrypt,
    )
    container_tools.write(root, stack)
    utils.grant_dev_access(root, services, config.get("environments") or {})
    return services
