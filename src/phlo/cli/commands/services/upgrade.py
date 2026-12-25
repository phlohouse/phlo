"""Review generated files and explicit empty-bind ownership, never migrate data."""

from __future__ import annotations

import json
import os
import re
import shlex
import subprocess
import tempfile
from collections.abc import Mapping
from contextlib import nullcontext
from pathlib import Path

import click
import yaml
from click.core import ParameterSource
from pydantic import ValidationError

from phlo.application.access_policies import check_access_policies
from phlo.backup.postgres import image_major
from phlo.cli.authorization_wrappers import require_mutation_authorization
from phlo.cli.commands.services.utils import (
    _get_env_overrides,
    _get_service_overrides,
    apply_action_defaults,
    apply_notebook_defaults,
    apply_preview_defaults,
    apply_project_tls,
    apply_sign_in_defaults,
    container_limits,
    dev_access_policies,
    ensure_compose_project,
    expand_service_dependencies,
    normalize_services_enabled_disabled_config,
)
from phlo.cli.infrastructure.secure_files import write_sensitive_file
from phlo.cli.output import echo_json, json_option
from phlo.config.layout import (
    OLD_ACCESS,
    POLICIES_FILE,
    ROLES_FILE,
    SHARED_LAYOUT_MARKER,
    project_env_paths,
)
from phlo.config.project import as_current_format, read_older_format_in_memory
from phlo.config.project_file import (
    ProjectFileError,
    ProjectFiles,
    project_file_names,
    read_project_document,
    read_project_files,
)
from phlo.config.project_secrets import encrypted_secrets_path, project_env_layers
from phlo.infrastructure.container_backend import (
    project_compose_paths,
    project_container_host_identity,
    select_project_container_backend,
)
from phlo.infrastructure.sign_in import LOCAL_SIGN_IN_SERVICES, is_no_auth
from phlo.installed_packages import installed_phlo_packages
from phlo.logging import get_logger
from phlo.operations.api_runtime import (
    pending_directories,
    plan_api_runtime,
    repair_api_runtime,
    verify_api_runtime,
)
from phlo.operations.generated_stack import (
    BASELINE,
    REWRITES,
    GeneratedStackPlan,
    apply_rewrites,
    checked_path,
    file_digest,
    generation_baseline,
    plan_generated_stack,
)
from phlo.plugins.compose.artifacts import (
    HOST_OVERRIDES,
    HOST_OVERRIDES_HEADER,
    merge_host_overrides,
    split_host_compose,
)
from phlo.plugins.compose.backup import apply_backup_overlays
from phlo.plugins.compose.generator import ComposeGenerator
from phlo.plugins.compose.secret_env import wrap_entrypoint, wrapped_entrypoint_target
from phlo.plugins.compose.service_files import prepare_service_files
from phlo.plugins.discovery._service_definition import ServiceUpgradePolicy
from phlo.plugins.discovery.services import ServiceDefinition, ServiceDiscovery
from phlo.yaml_reader import load_yaml
from phlo.yaml_writer import dump_yaml

logger = get_logger(__name__)


def _development_activation(
    root: Path, config: dict, production: bool, auth: bool = False, *, explicit: bool = False
) -> dict[str, tuple[bytes, int]]:
    """Render explicit local onboarding without writing or adopting existing auth.

    The local Observatory has no sign-in unless ``auth`` asks for the local
    sign-in; a stack without sign-in moves to it only then. ``explicit`` is the
    ``--observatory-dev`` flag: it proceeds with a warning in a non-development
    environment, where the automatic path declines.
    """
    from phlo.config.env import load_project_env
    from phlo.security.mode import is_regulated

    environment = load_project_env(root).get("PHLO_ENVIRONMENT", "development").lower()
    development = environment in {"dev", "development", "local", "test"}
    if production or is_regulated() or (not development and not explicit):
        raise ValueError(
            "Development activation is forbidden outside local development; "
            "pass --observatory-dev explicitly to activate it anyway"
        )
    from phlo.cli.commands.services.init import (
        _configure_observatory_dev,
        sign_in_files,
        warn_observatory_dev_outside_development,
    )

    if not development:
        warn_observatory_dev_outside_development(environment)

    baseline_path = checked_path(root, f".phlo/{BASELINE}")
    recorded = json.loads(baseline_path.read_text()) if baseline_path.exists() else {}
    owned = recorded.get("files", {})
    names = sign_in_files(root)
    # Only a previous reviewed activation can be repeated. Existing OIDC or
    # hand-written roles are never adopted or converted to development auth.
    if config.get("authentication"):
        written = [_access_name(root, name) for name in names]
        if config["authentication"] not in (_DEV_AUTHENTICATION, _LOCAL_AUTHENTICATION) or any(
            name not in owned or file_digest(root, name) != owned[name] for name in written
        ):
            raise ValueError("Existing or edited authentication requires manual review")
        if auth and is_no_auth(config):
            return _replace_development_identity(root, config)
        return {
            name: (checked_path(root, now).read_bytes(), 0o600)
            for name, now in zip(names, written, strict=True)
        }
    if any(_access_name(root, name) != name for name in names):
        raise ValueError("Existing files in .phlo/authorization/ will not be overwritten")
    return {
        path.relative_to(root).as_posix(): (content.encode(), 0o600)
        for path, content in _configure_observatory_dev(
            config,
            config.get("name") or root.name,
            root / ".phlo",
            root / "phlo.yaml",
            write=False,
            no_auth=not auth,
            allow_non_development=explicit,
        ).items()
    }


_DEV_AUTHENTICATION = {"provider": "static", "static": {"enabled": True, "dev_mode": True}}
_LOCAL_AUTHENTICATION = {"provider": "jwt"}


def _replace_development_identity(root: Path, config: dict) -> dict[str, tuple[bytes, int]]:
    """Move a generated no-login development identity to the local sign-in.

    Asked for with ``--auth``. The generated roles move from ``dev_user`` to
    the local account, and the generated policies stay as they are, so the
    same rights remain.
    """
    import copy

    from phlo.infrastructure.sign_in import local_subject

    updated = copy.deepcopy(config)
    updated["authentication"] = dict(_LOCAL_AUTHENTICATION)
    services = updated.setdefault("services", {})
    api_environment = services.setdefault("phlo-api", {}).setdefault("environment", {})
    api_environment.pop("PHLO_AUTH_DEV_MODE", None)
    api_environment["PHLO_AUTHENTICATION_PROVIDER"] = "jwt"
    for name in LOCAL_SIGN_IN_SERVICES:
        services.setdefault(name, {})["enabled"] = True
    roles_path = checked_path(root, _access_name(root, ROLES_FILE))
    roles = load_yaml(roles_path.read_text(encoding="utf-8")) or {}
    users = (roles.get("subjects") or {}).get("users") or {}
    if set(users) != {"dev_user"}:
        raise ValueError("Edited development roles require manual review")
    roles["subjects"]["users"] = {local_subject(): users["dev_user"]}
    policies = POLICIES_FILE
    return {
        # Only the changed keys' lines are rewritten, so phlo.yaml keeps its comments.
        **{
            name: (text.encode(), 0o600)
            for name, text in read_project_files(root).holding(updated).texts.items()
        },
        ROLES_FILE: (dump_yaml(roles, sort_keys=True).encode(), 0o600),
        policies: (checked_path(root, _access_name(root, policies)).read_bytes(), 0o600),
    }


def _automatic_activation(
    root: Path, config: dict, old: dict, production: bool
) -> dict[str, tuple[bytes, int]]:
    """Set up the local Observatory a development stack lacks, as init does, without sign-in.

    Only a stack with the API and UI, and no sign-in other than this one, takes
    part; anything the activation refuses is left for an explicit review.
    """
    services = old["services"]
    if "phlo-api" not in services or "observatory" not in services:
        return {}
    if config.get("authentication") not in (None, {}, _DEV_AUTHENTICATION, _LOCAL_AUTHENTICATION):
        return {}
    try:
        return _development_activation(root, config, production)
    except (ValueError, click.ClickException):
        return {}


def _activated_config(config: dict, activation: dict[str, tuple[bytes, int]]) -> dict:
    """Return phlo.yaml as the reviewed activation leaves it, to generate that stack."""
    if "phlo.yaml" not in activation:
        return config
    texts = {
        name: content.decode()
        for name, (content, _mode) in activation.items()
        if name not in (ROLES_FILE, POLICIES_FILE)
    }
    return ProjectFiles.parse(texts).document


def _candidate_service_names(old: dict, overrides: dict, *, activated: bool) -> list[str]:
    """Return the services to regenerate: the existing ones, plus sign-in when activated."""
    names = list(old["services"])
    if activated:
        names += [
            name
            for name in LOCAL_SIGN_IN_SERVICES
            if (overrides.get(name) or {}).get("enabled") is True and name not in names
        ]
    return names


def _project_file_env(root: Path, state: Path) -> dict[str, str]:
    """The project's environment layers merged, with encrypted secrets decrypted."""
    for path in (*project_env_paths(state), encrypted_secrets_path(state)):
        checked_path(root, path.relative_to(root).as_posix())
    file_env: dict[str, str] = {}
    for _, values in project_env_layers(state):
        file_env.update(values)
    return file_env


def _candidate(
    root: Path,
    production: bool,
    observatory_dev: bool | None = False,
    major_by_upgrade: bool = False,
    auth: bool = False,
) -> tuple[dict[str, tuple[bytes, int]], tuple, tuple, tuple, dict, frozenset[str]]:
    state = root / ".phlo"
    for name in project_file_names(root):
        checked_path(root, name)
    config = as_current_format(read_project_document(root))
    old = load_yaml(checked_path(root, ".phlo/docker-compose.yml").read_text(encoding="utf-8"))
    if not isinstance(old, dict) or not isinstance(old.get("services"), dict):
        raise ValueError("Existing Compose must contain services")
    if observatory_dev is None:
        activation = _automatic_activation(root, config, old, production)
    else:
        activation = (
            _development_activation(root, config, production, auth, explicit=True)
            if observatory_dev
            else {}
        )
    if "/opt/phlo-dev" in json.dumps(old):
        raise ValueError(
            "Source-mounted development stacks require an explicit non-dev regeneration"
        )
    discovery = ServiceDiscovery()
    known = discovery.discover()
    config = _activated_config(config, activation)
    overrides = _get_service_overrides(config)
    selected = []
    for name in _candidate_service_names(old, overrides, activated="phlo.yaml" in activation):
        if name in known:
            selected.append(known[name])
        elif overrides.get(name, {}).get("type") == "inline":
            selected.append(ServiceDefinition.from_inline(name, overrides[name]))
    _, disabled = normalize_services_enabled_disabled_config(config)
    services = expand_service_dependencies(
        discovery, selected, excluded=disabled, project_config=config
    )
    services = apply_project_tls(services, config, state, issue=False)
    services = apply_backup_overlays(services, config)
    # The same derived settings `phlo services init` writes, so a service the
    # upgrade brings in (such as trino-preview) is switched on, not left idle.
    configured_env = _get_env_overrides(config)
    derived_env = apply_preview_defaults(
        services,
        apply_action_defaults(
            services,
            apply_notebook_defaults(
                services, apply_sign_in_defaults(services, configured_env), config
            ),
        ),
        config.get("environments"),
    )
    env = {**os.environ, **derived_env}
    file_env = _project_file_env(root, state)
    env.update(file_env)
    generator = ComposeGenerator(discovery, host_identity=project_container_host_identity())
    rendered = load_yaml(
        generator.generate_compose(
            services,
            state,
            user_overrides=overrides,
            env_values=env,
            deployment_profile="production" if production else "development",
            container_limits=container_limits(config),
        )
    )
    migrations = _retain_storage(
        old,
        rendered,
        major_by_upgrade,
        {service.name: service.upgrade for service in services if service.upgrade is not None},
    )
    # Preserve unrelated services and top-level networks/volumes verbatim.
    rendered["services"] = {**old["services"], **rendered["services"]}
    for key, value in old.items():
        if key == "services":
            continue
        if isinstance(value, dict):
            rendered[key] = {**rendered.get(key, {}), **value}
        else:
            rendered.setdefault(key, value)
    _bake_derived_defaults(
        rendered, _derived_values(config, services, generator, derived_env, file_env)
    )
    marker = checked_path(root, ".phlo/.gitignore")
    shared = marker.exists() and SHARED_LAYOUT_MARKER in marker.read_text(encoding="utf-8")
    moved = _moved_access(root)
    files: dict[str, tuple[bytes, int]] = {**moved, **activation}
    host_overrides: set[str] = set()
    if shared and not production:
        rendered, host = split_host_compose(rendered)
        host_overrides = _host_overrides(root, host, files)
    files[".phlo/docker-compose.yml"] = (dump_yaml(rendered).encode(), 0o600)
    check_access_policies(config)
    prepared = prepare_service_files(services, state, user_overrides=overrides)
    for name, (source, content) in prepared.files.items():
        target = checked_path(root, f".phlo/{name}")
        mode = source.stat().st_mode & 0o777
        if target.exists():
            mode &= target.stat().st_mode & 0o777
        files[f".phlo/{name}"] = (
            content if content is not None else source.read_bytes(),
            mode,
        )
    additive = _derived_files(state, config, services, files) | host_overrides | moved.keys()
    companions = tuple(name for name in rendered["services"] if name not in old["services"])
    order = tuple(service.name for service in discovery.resolve_dependencies(services))
    images = {
        name: (old["services"].get(name, {}).get("image"), config.get("image"))
        for name, config in rendered["services"].items()
    }
    return files, companions, order, migrations, images, frozenset(additive)


def _access_name(root: Path, name: str) -> str:
    """Where a settings file is now: roles and rules can still be where 0.21 and older had them."""
    old = f"{OLD_ACCESS}/{Path(name).name}"
    if (
        name in (ROLES_FILE, POLICIES_FILE)
        and not checked_path(root, name).is_file()
        and checked_path(root, old).is_file()
    ):
        return old
    return name


def _moved_access(root: Path) -> dict[str, tuple[bytes, int]]:
    """Roles and their rules, which releases up to 0.21 kept in .phlo, where git ignores them."""
    moved = {}
    for name in (ROLES_FILE, POLICIES_FILE):
        if checked_path(root, f"{OLD_ACCESS}/{Path(name).name}").is_file():
            path = checked_path(root, _access_name(root, name))
            moved[name] = (path.read_bytes(), path.stat().st_mode & 0o777)
    return moved


def _derived_values(
    config: dict,
    services: list,
    generator: ComposeGenerator,
    derived_env: dict,
    file_env: dict[str, str],
) -> dict[str, str]:
    """Return the Phlo-derived settings the project's env files leave empty.

    These are the values `phlo services init` writes for a new stack (actions,
    query preview, notebook providers). An upgrade never edits the operator's
    env files, so they travel in the generated Compose file instead.
    """
    owned = (set(derived_env) - set(_get_env_overrides(config))) | {"PHLO_API_EXTRAS"}
    rendered = parse_env_text(generator.generate_env(services, env_overrides=derived_env))
    return {
        key: value
        for key, value in rendered.items()
        if key in owned and value and not file_env.get(key, "").strip()
    }


def _bake_derived_defaults(rendered: dict, values: dict[str, str]) -> None:
    """Make each ``${KEY:-}`` or ``${KEY:?}`` reference to a derived setting default to its value.

    A value set later in an env file still wins; a value Compose cannot carry
    inside a default (one with ``}``) is written literally.
    """
    if not values:
        return
    for service in rendered.get("services", {}).values():
        if not isinstance(service, dict):
            continue
        build = service.get("build")
        mappings = [service.get("environment")]
        if isinstance(build, dict):
            mappings.append(build.get("args"))
        for mapping in mappings:
            if not isinstance(mapping, dict):
                continue
            for key, current in mapping.items():
                if key not in values or not _is_plain_reference(key, current):
                    continue
                escaped = values[key].replace("$", "$$")
                mapping[key] = escaped if "}" in escaped else f"${{{key}:-{escaped}}}"


def _is_plain_reference(key: str, value: object) -> bool:
    """Whether ``value`` only reads ``key`` from the environment, with any default."""
    if not isinstance(value, str):
        return False
    return (
        any(
            value.startswith(prefix) and value.endswith("}") and "${" not in value[len(prefix) :]
            # A required reference (``:?``) is satisfied by the derived value.
            for prefix in (f"${{{key}:-", f"${{{key}-", f"${{{key}:?", f"${{{key}?")
        )
        or value == f"${{{key}}}"
    )


def _host_overrides(root: Path, host: dict, files: dict[str, tuple[bytes, int]]) -> set[str]:
    """Add the host overrides to ``files``; returns them when they only add entries.

    Host overrides are generated host data: an existing file gets the entries of
    services this release brings in (such as dagster-code) and keeps the rest.
    """
    name = f".phlo/{HOST_OVERRIDES}"
    path = checked_path(root, name)
    if not path.is_file():
        if host["services"]:
            files[name] = (dump_yaml(host, sort_keys=True).encode(), 0o600)
        return set()
    current = load_yaml(path.read_text(encoding="utf-8")) or {}
    merged = merge_host_overrides(current, host)
    content = path.read_bytes()
    if merged != current:
        content = (HOST_OVERRIDES_HEADER + dump_yaml(merged)).encode()
    files[name] = (content, path.stat().st_mode & 0o777)
    return {name}


def _derived_files(
    state: Path, config: dict, services: list, files: dict[str, tuple[bytes, int]]
) -> set[str]:
    """Add the dev grants the rendered services need to ``files``.

    Returns the paths whose new content only adds to the operator's file.
    """
    additive: set[str] = set()
    policies_name = POLICIES_FILE
    activated = files.get(policies_name)
    policies = dev_access_policies(
        state.parent,
        services,
        config.get("environments") or {},
        announce=False,
        current=activated[0].decode("utf-8") if activated else None,
    )
    if policies is not None:
        files[policies_name] = (policies.encode("utf-8"), 0o600)
        if not activated:
            additive.add(policies_name)
    elif not activated:
        _keep_current(state.parent, policies_name, files)
    return additive


def _keep_current(root: Path, name: str, files: dict[str, tuple[bytes, int]]) -> None:
    """List an up-to-date derived file as unchanged, so re-applying a plan still matches."""
    path = checked_path(root, name)
    if path.is_file():
        files[name] = (path.read_bytes(), path.stat().st_mode & 0o777)


def parse_env_text(text: str) -> dict[str, str]:
    """Parse ``KEY=value`` lines, ignoring comments and blanks."""
    values: dict[str, str] = {}
    for line in text.splitlines():
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        key, sep, value = line.partition("=")
        if sep:
            values[key.strip()] = value
    return values


def _version(image: str | None) -> tuple[int, ...] | None:
    """An image tag's (major, minor, patch), or None for a non-version tag."""
    tag = (image or "").split("@", 1)[0].rpartition(":")[2]
    if not re.fullmatch(r"\d+(\.\d+){1,2}", tag):
        return None
    # Compare as (major, minor, patch): a two-part tag means patch 0.
    return (*(int(part) for part in tag.split(".")), 0, 0)[:3]


_PRERELEASE_RANKS = {"alpha": 0, "beta": 1, "preview": 1, "rc": 2}


def _is_older(after: str | None, before: str | None) -> bool:
    """Whether ``after`` is certainly an older release than ``before``.

    A pre-release comes before its release (1.0.0-beta.11 before 1.0.0). A
    floating major tag (``18`` next to ``18.4``) is compared only by its major,
    a two-part tag means patch 0, and other suffixes (``-alpine3.24``) say nothing about the release.
    """
    releases = []
    for image in (after, before):
        tag = (image or "").split("@", 1)[0].rpartition(":")[2]
        match = re.match(r"(\d+(?:\.\d+)*)(?:-(alpha|beta|preview|rc)[.\-]?(\d*))?", tag)
        if match is None:
            return False
        numbers = tuple(int(part) for part in match[1].split("."))
        if len(numbers) == 2:
            numbers = (*numbers, 0)
        rank = _PRERELEASE_RANKS.get(match[2] or "", len(_PRERELEASE_RANKS))
        releases.append((numbers, (rank, int(match[3] or 0))))
    (new, new_stage), (old, old_stage) = releases
    shared = min(len(new), len(old))
    if new[:shared] != old[:shared]:
        return new[:shared] < old[:shared]
    return len(new) == len(old) and new_stage < old_stage


def _image_change_blocker(
    name: str,
    policy: ServiceUpgradePolicy,
    before: str | None,
    after: str | None,
    major_by_upgrade: bool,
) -> str | None:
    """Why ``name`` cannot simply switch images under its declared policy, or None."""
    label = policy.label or name
    rule = policy.image_change
    if rule == "same-major":
        old_major, new_major = image_major(before), image_major(after)
        if old_major is not None and old_major == new_major:
            if _is_older(after, before):
                return (
                    f"{name}: {before} -> {after} goes back to an older {label} release, "
                    "which may not read data the newer one wrote; keep the newer image, or "
                    "restore a backup taken before the upgrade"
                )
            return None  # Newer minor releases read the same on-disk format.
        if old_major is not None and new_major is not None and new_major > old_major:
            if policy.major_change is None:
                # Nothing reloads this service's data, so `phlo upgrade` cannot either.
                return (
                    f"{name}: {label} {old_major} -> {new_major} changes its on-disk "
                    f"format; back up, follow {label}'s upgrade notes and validate "
                    "before replanning"
                )
            if major_by_upgrade:
                return None
            return (
                f"{name}: {label} {old_major} -> {new_major} needs its data dumped and "
                "restored; run `phlo upgrade`, which does that from its backup"
            )
        return (
            f"{name}: cannot tell that {before} -> {after} keeps {label}'s data "
            "readable; pin an image with a newer major version tag"
        )
    if rule.startswith("in-place-from:"):
        floor = _version("image:" + rule.partition(":")[2])
        old_version, new_version = _version(before), _version(after)
        if (
            floor is not None
            and old_version is not None
            and new_version is not None
            and floor <= old_version <= new_version
        ):
            return None
        return (
            f"{name}: {before} -> {after} is not an upgrade {label} supports in place; "
            f"back up, follow {label}'s server upgrade notes and validate before replanning"
        )
    return policy.instructions or (
        f"{name}: {label} image change needs a provider-owned backup, supported migration "
        "and data validation before replanning"
    )


def _upgrade_policies() -> dict[str, ServiceUpgradePolicy]:
    """Every installed service's declared upgrade policy, by service name."""
    from phlo.upgrade.engine import declared_upgrade_policies

    return declared_upgrade_policies()


def _retain_storage(
    old: dict,
    candidate: dict,
    major_by_upgrade: bool = False,
    policies: Mapping[str, ServiceUpgradePolicy] | None = None,
) -> tuple[str, ...]:
    """Keep stateful services' storage and report image changes they cannot take.

    Which services keep state, and how their images may change, comes from each
    service's ``upgrade`` declaration rather than from names known here.
    """
    if policies is None:
        policies = _upgrade_policies()
    migrations = []
    for name, policy in policies.items():
        if not policy.retain_storage:
            continue
        current = old["services"].get(name)
        desired = candidate["services"].get(name)
        if not current or not desired:
            continue
        if current.get("image") != desired.get("image"):
            instruction = _image_change_blocker(
                name,
                policy,
                current.get("image"),
                desired.get("image"),
                major_by_upgrade,
            )
            if instruction and instruction not in migrations:
                migrations.append(instruction)
        if name.endswith("-setup"):
            continue
        # A general template upgrade must never relocate retained data or undo
        # the MinIO image migration's preserved layout/ownership decisions.
        target = wrapped_entrypoint_target(desired.get("entrypoint"))
        for key in ("volumes", "command", "entrypoint", "user"):
            if key == "entrypoint" and target is not None:
                # The retained entrypoint still runs behind the credential
                # loader, or the service starts without its secret_env values.
                # Assigning in place keeps the rendered key order stable.
                desired[key] = wrap_entrypoint(current.get(key, target))
            elif key in current:
                desired[key] = current[key]
            else:
                desired.pop(key, None)
    return tuple(migrations)


def build_plan(
    root: Path,
    previous_generated: Path | None,
    production: bool,
    observatory_dev: bool | None = False,
    repair_empty_api_binds: bool = False,
    publish_all_interfaces: bool = False,
    major_by_upgrade: bool = False,
    auth: bool = False,
) -> tuple[GeneratedStackPlan, dict[str, tuple[bytes, int]]]:
    if auth:
        observatory_dev = True
    files, companions, order, migrations, images, additive = _candidate(
        root, production, observatory_dev, major_by_upgrade, auth
    )
    # Only the sign-in activation adds phlo.yaml to the generated files.
    activated = bool(observatory_dev) or (observatory_dev is None and "phlo.yaml" in files)
    runtime_ownership = ()
    if repair_empty_api_binds:
        if select_project_container_backend().name != "docker":
            raise ValueError("Empty API bind ownership repair requires the Docker backend")
        document = _validate_compose(
            root, files, allow_insecure=False, publish_all_interfaces=publish_all_interfaces
        )
        runtime_ownership = plan_api_runtime(root, document)
    else:
        service = load_yaml(files[".phlo/docker-compose.yml"][0])["services"].get("phlo-api", {})
        host = files.get(".phlo/overrides/compose.host.yaml")
        if host:
            service.update(load_yaml(host[0])["services"].get("phlo-api", {}))
        if pending_directories(root, service):
            migrations += (
                "API writable binds require ownership review: stop API and replan with --repair-empty-api-binds; non-empty or custom directories require operator reconciliation",
            )
    baseline_path = checked_path(root, f".phlo/{BASELINE}")
    recorded = (
        json.loads(baseline_path.read_text(encoding="utf-8")) if baseline_path.exists() else {}
    )
    baseline = recorded.get("files", {})
    if previous_generated:
        if previous_generated.resolve() == root.resolve():
            raise ValueError("The previous baseline must not be the project being upgraded")
        baseline = {name: file_digest(previous_generated, name) for name in files}
        previous_baseline = checked_path(previous_generated, f".phlo/{BASELINE}")
        recorded = (
            json.loads(previous_baseline.read_text(encoding="utf-8"))
            if previous_baseline.exists()
            else {}
        )
    if activated:
        baseline.update(
            {name: file_digest(root, name) for name in files if not name.startswith(".phlo/")}
        )
    baseline = apply_rewrites(root, baseline)
    # Additive merges keep every operator value, so the current file is their base.
    baseline.update({name: file_digest(root, name) for name in additive})
    inputs = [*project_file_names(root), f".phlo/{BASELINE}", f".phlo/{REWRITES}"]
    if activated:
        inputs.extend((ROLES_FILE, POLICIES_FILE))
    inputs.extend(path.relative_to(root).as_posix() for path in project_env_paths(root / ".phlo"))
    inputs.append(encrypted_secrets_path(root / ".phlo").relative_to(root).as_posix())
    inputs.append(".phlo/.gitignore")
    inputs.extend(
        path.relative_to(root).as_posix() for path in project_compose_paths(root / ".phlo")
    )
    plan = plan_generated_stack(
        root=root,
        candidate=files,
        baseline=baseline,
        source_distributions=recorded.get("distributions", {}),
        distributions=installed_phlo_packages(),
        images=images,
        inputs=inputs,
        new_companions=companions,
        restart_order=order,
        migrations=migrations,
    )
    plan = plan.model_copy(update={"api_runtime_ownership": runtime_ownership})
    return plan, files


def apply_plan(
    root: Path,
    reviewed: GeneratedStackPlan,
    current: GeneratedStackPlan,
    files: dict[str, tuple[bytes, int]],
    *,
    allow_insecure: bool,
    publish_all_interfaces: bool = False,
) -> Path:
    backup = root / ".phlo" / "upgrade-backups" / reviewed.token()
    receipt_path = checked_path(root, f".phlo/upgrade-backups/{reviewed.token()}/receipt.json")
    if receipt_path.exists():
        receipt = json.loads(receipt_path.read_text(encoding="utf-8"))
        if (
            receipt.get("plan_token") == reviewed.token()
            and receipt.get("inputs") == current.inputs
            and reviewed.distributions == current.distributions
            and all(file_digest(root, change.path) == change.after for change in reviewed.files)
            and {change.path: change.after for change in reviewed.files}
            == {change.path: change.after for change in current.files}
        ):
            verify_api_runtime(root, reviewed.api_runtime_ownership, applied=True)
            return backup
        raise ValueError("Applied plan has changed inputs or outputs; review a new plan")
    if reviewed != current:
        raise ValueError("Plan is stale or changed; generate and review a new plan")
    if current.migrations or any(change.state == "conflict" for change in current.files):
        raise ValueError("Resolve conflicts and complete provider migrations before applying")
    if os.name != "posix" and not allow_insecure:
        raise ValueError(
            "Private backup permissions are unsupported; explicit --allow-insecure is required"
        )
    _validate_compose(
        root, files, allow_insecure=allow_insecure, publish_all_interfaces=publish_all_interfaces
    )
    lock = root / ".phlo/upgrade.lock"
    checked_path(root, ".phlo/upgrade.lock/owner.json")
    lock.mkdir(mode=0o700)
    try:
        # Another apply may have completed after this invocation built its plan.
        for name, expected in current.inputs.items():
            if file_digest(root, name) != expected:
                raise ValueError("Plan is stale; inputs changed before apply")
        for change in current.files:
            if file_digest(root, change.path) != change.before:
                raise ValueError("Plan is stale; generated files changed before apply")
            files[change.path][0].decode("utf-8")
        verify_api_runtime(root, current.api_runtime_ownership, applied=False)
        _write_upgrade(root, current, files, backup, allow_insecure=allow_insecure)
    except Exception as exc:
        raise ValueError(
            f"Upgrade failed ({type(exc).__name__}); inspect {backup} and .phlo/upgrade.lock before recovery"
        ) from exc
    lock.rmdir()
    return backup


def _validate_compose(
    root: Path,
    files: dict[str, tuple[bytes, int]],
    *,
    allow_insecure: bool,
    publish_all_interfaces: bool = False,
) -> dict:
    """Resolve candidate layers with the real backend, without applying them.

    A development sign-in on non-loopback API/UI bindings is refused unless
    ``publish_all_interfaces`` (``--publish-all-interfaces``) accepts it, which
    proceeds with a warning.
    """
    state = root / ".phlo"
    backend = select_project_container_backend()
    command = backend.compose_base_cmd(phlo_dir=state, project_name="phlo-upgrade-review")
    # Rebuild the layer list so a newly generated host layer is validated too,
    # still preceding personal overrides in the canonical precedence order.
    without_layers = []
    arguments = iter(command)
    for argument in arguments:
        if argument == "-f":
            next(arguments)
        else:
            without_layers.append(argument)
    command = without_layers
    with tempfile.TemporaryDirectory(prefix="upgrade-review-", dir=state) as directory:
        for original in project_compose_paths(state):
            relative = original.relative_to(root).as_posix()
            if relative not in files and not original.is_file():
                continue
            replacement = original
            if relative in files:
                replacement = Path(directory) / original.name
                write_sensitive_file(
                    replacement, files[relative][0].decode("utf-8"), allow_insecure=allow_insecure
                )
            command.extend(["-f", str(replacement)])
        result = subprocess.run(
            [
                *command,
                "--profile",
                "*",
                "--project-directory",
                str(state),
                "config",
                "--format",
                "json",
            ],
            cwd=root,
            capture_output=True,
            timeout=60,
            check=False,
        )
        if result.returncode:
            # Compose errors can include expanded credentials and private paths.
            raise ValueError("Candidate Compose validation failed; inspect configuration privately")
        document = json.loads(result.stdout)
        if "phlo.yaml" in files:
            for name in ("phlo-api", "observatory"):
                service = document["services"][name]
                if service.get("network_mode") == "host" or any(
                    port.get("host_ip") not in {"127.0.0.1", "::1"}
                    for port in service.get("ports", [])
                ):
                    if not publish_all_interfaces:
                        raise ValueError(
                            "Development activation requires loopback API/UI bindings; pass "
                            "--publish-all-interfaces to accept them"
                        )
                    message = (
                        f"Development sign-in with non-loopback {name} bindings: anyone who can "
                        "reach this host on the network is signed in as the local dev user "
                        "with admin privileges."
                    )
                    logger.warning("upgrade_dev_activation_non_loopback", service=name)
                    click.echo(f"Warning: {message}", err=True)
        return document


def _write_upgrade(
    root: Path,
    current: GeneratedStackPlan,
    files: dict[str, tuple[bytes, int]],
    backup: Path,
    *,
    allow_insecure: bool,
) -> None:
    backup.mkdir(parents=True, exist_ok=False, mode=0o700)
    changes = [change for change in current.files if change.state != "unchanged"]
    # All backups precede the first replacement. A crash leaves the complete
    # reviewed plan and originals for explicit recovery, never automatic replay.
    write_sensitive_file(
        backup / "plan.json", current.model_dump_json(indent=2), allow_insecure=allow_insecure
    )
    originals: dict[str, tuple[bytes, int] | None] = {}
    for name in [*(change.path for change in changes), f".phlo/{BASELINE}", f".phlo/{REWRITES}"]:
        target = checked_path(root, name)
        originals[name] = (
            (target.read_bytes(), target.stat().st_mode & 0o777) if target.exists() else None
        )
        if target.exists():
            write_sensitive_file(
                backup / name,
                target.read_text(encoding="utf-8"),
                allow_insecure=allow_insecure,
            )
    write_sensitive_file(
        backup / "original-modes.json",
        json.dumps(
            {name: original[1] if original else None for name, original in originals.items()}
        ),
        allow_insecure=allow_insecure,
    )
    ownership_applied = False
    try:
        repair_api_runtime(root, current.api_runtime_ownership)
        ownership_applied = True
        for change in changes:
            target = checked_path(root, change.path)
            content, mode = files[change.path]
            write_sensitive_file(target, content.decode("utf-8"), allow_insecure=allow_insecure)
            target.chmod(mode)
        baseline = generation_baseline(root, list(files))
        write_sensitive_file(root / ".phlo" / BASELINE, baseline, allow_insecure=allow_insecure)
        # The fresh baseline already covers any recorded provider rewrites.
        checked_path(root, f".phlo/{REWRITES}").unlink(missing_ok=True)
        write_sensitive_file(
            backup / "receipt.json",
            json.dumps(
                {
                    "plan_token": current.token(),
                    "state": "applied",
                    "inputs": {name: file_digest(root, name) for name in current.inputs},
                }
            ),
            allow_insecure=allow_insecure,
        )
    except Exception:
        for name, original in originals.items():
            target = checked_path(root, name)
            if original is None:
                target.unlink(missing_ok=True)
            else:
                write_sensitive_file(
                    target, original[0].decode("utf-8"), allow_insecure=allow_insecure
                )
                target.chmod(original[1])
        if ownership_applied:
            repair_api_runtime(root, current.api_runtime_ownership, rollback=True)
        raise


def _report_applied(reviewed, backup, plan_path: Path, output_json: bool) -> None:
    """Say what applying a reviewed plan changed."""
    repairs = bool(reviewed.api_runtime_ownership)
    if output_json:
        echo_json(
            {
                "applied": True,
                "plan_file": str(plan_path),
                "ownership_repairs": repairs,
                "backup": str(backup),
            }
        )
        return
    click.echo(
        f"Applied {'files and reviewed ownership repairs' if repairs else 'files only'}. "
        f"Private originals and recovery plan: {backup}"
    )
    if not repairs:
        click.echo("Use the new files: phlo services start")


def _apply_command(output: Path, token: str) -> str:
    """The command that applies a saved plan: the same flags, or the plan would not match."""
    context = click.get_current_context()
    said = [
        option.opts[0] if context.params[name] else option.secondary_opts[0]
        for option in context.command.params
        if isinstance(option, click.Option)
        and option.is_flag
        and (name := option.name or "") not in {"dry_run", "output_json"}
        and context.get_parameter_source(name) is ParameterSource.COMMANDLINE
    ]
    if previous := context.params["previous_generated"]:
        said += ["--previous-generated", shlex.quote(str(previous))]
    words = ["phlo services upgrade", *said, "--apply", shlex.quote(str(output))]
    return " ".join([*words, "--confirm", token])


def _report_plan(current, output: Path | None, output_json: bool) -> None:
    """Print the plan for review; its candidate content stays in the private review file."""
    # Full candidate content belongs only in the private review file;
    # project replacements can contain literals that must not hit logs.
    plan = current.model_dump(mode="json", exclude={"candidate_files"})
    if output_json:
        echo_json(
            {
                "applied": False,
                "plan": plan,
                "token": current.token(),
                "plan_file": str(output) if output else None,
            }
        )
        return
    click.echo(current.model_dump_json(indent=2, exclude={"candidate_files"}))
    click.echo(f"Plan token: {current.token()}")
    if output:
        click.echo(f"Go through with it: {_apply_command(output, current.token())}")


@click.command("upgrade")
@click.option("--dry-run", is_flag=True, help="Compare only; this is also the default.")
@click.option(
    "--output", type=click.Path(path_type=Path), help="Save a private reviewable JSON plan."
)
@click.option(
    "--apply",
    "plan_path",
    type=click.Path(exists=True, path_type=Path),
    help="Apply this reviewed plan, never regenerate blindly.",
)
@click.option("--confirm", help="Exact plan token printed by the dry run.")
@click.option(
    "--previous-generated",
    type=click.Path(exists=True, file_okay=False, path_type=Path),
    help="Pristine previous-release project for stacks without a generation baseline.",
)
@click.option("--production", is_flag=True, help="Keep the production rendering profile.")
@click.option(
    "--observatory-dev/--no-observatory-dev",
    default=None,
    help=(
        "Include the local Observatory in the reviewed plan. Development stacks with the "
        "API and UI and no authentication of their own get it by default, without "
        "sign-in; --no-observatory-dev leaves it out."
    ),
)
@click.option(
    "--auth",
    is_flag=True,
    help="Include the local sign-in (Dex, oauth2-proxy and the gateway) in the plan.",
)
@click.option(
    "--repair-empty-api-binds",
    is_flag=True,
    help="Review ownership-only repair of empty root-owned default API binds on Linux; requires a stopped API and local image.",
)
@click.option(
    "--publish-all-interfaces",
    is_flag=True,
    help=(
        "Accept the development sign-in on non-loopback API/UI bindings "
        "(warns instead of refusing; anyone on the network is signed in as the dev user)."
    ),
)
@click.option(
    "--allow-insecure",
    is_flag=True,
    help="Explicitly accept platforms without POSIX private-file guarantees.",
)
@click.option(
    "--read-older-config-format",
    is_flag=True,
    hidden=True,
    help="Internal: review against phlo.yaml as `phlo migrate config` would rewrite it.",
)
@click.option(
    "--major-by-upgrade",
    "--postgres-major-by-upgrade",
    "major_by_upgrade",
    is_flag=True,
    hidden=True,
    help="Internal: `phlo upgrade` moves services' data to a new major version itself.",
)
@json_option
@require_mutation_authorization(
    "services.upgrade", when=lambda kwargs: kwargs.get("plan_path") is not None
)
def upgrade_cmd(
    dry_run: bool,
    output: Path | None,
    plan_path: Path | None,
    confirm: str | None,
    previous_generated: Path | None,
    production: bool,
    observatory_dev: bool | None,
    auth: bool,
    repair_empty_api_binds: bool,
    publish_all_interfaces: bool,
    allow_insecure: bool,
    read_older_config_format: bool = False,
    major_by_upgrade: bool = False,
    output_json: bool = False,
) -> None:
    """Reconcile installed templates, preserving secrets, volumes and personal overrides.

    No services are restarted and no data is migrated. Empty API bind ownership
    changes require explicit opt-in and review. Pause writers and complete
    provider data migrations separately; container health is not data validation.
    """
    root = ensure_compose_project().parent
    if read_older_config_format and plan_path:
        raise click.UsageError("--read-older-config-format only reviews; it cannot apply")
    preview = read_older_format_in_memory() if read_older_config_format else nullcontext()
    with preview:
        try:
            if dry_run and plan_path:
                raise ValueError("--dry-run and --apply are mutually exclusive")
            if auth and observatory_dev is False:
                raise ValueError("--auth needs the local Observatory; drop --no-observatory-dev")
            current, files = build_plan(
                root,
                previous_generated,
                production,
                # Without either flag, a development stack gets Observatory as init gives it.
                observatory_dev,
                repair_empty_api_binds,
                publish_all_interfaces,
                major_by_upgrade,
                auth=auth,
            )
            if plan_path:
                reviewed = GeneratedStackPlan.model_validate_json(
                    plan_path.read_text(encoding="utf-8")
                )
                if confirm != reviewed.token():
                    raise ValueError("--confirm must match the reviewed plan token")
                backup = apply_plan(
                    root,
                    reviewed,
                    current,
                    files,
                    allow_insecure=allow_insecure,
                    publish_all_interfaces=publish_all_interfaces,
                )
                _report_applied(reviewed, backup, plan_path, output_json)
            else:
                if output:
                    write_sensitive_file(
                        output, current.model_dump_json(indent=2), allow_insecure=allow_insecure
                    )
                _report_plan(current, output, output_json)
        except ValidationError as exc:
            raise click.ClickException(
                "Invalid upgrade plan; inspect the private plan file"
            ) from exc
        except ProjectFileError as exc:
            raise click.ClickException(str(exc)) from exc
        except yaml.YAMLError as exc:
            raise click.ClickException("Invalid YAML input; no upgrade files were applied") from exc
        except (ValueError, OSError, RuntimeError) as exc:
            raise click.ClickException(str(exc)) from exc
