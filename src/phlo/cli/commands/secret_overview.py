"""``phlo secrets list --details``: what each secret is for, who reads it and how old it is.

Says everything about a secret except its value.
"""

from __future__ import annotations

import json
from collections.abc import Iterable, Mapping
from pathlib import Path
from typing import TYPE_CHECKING, Any

import click

from phlo import secret_rotation as rotation
from phlo.capabilities.secrets import SECRET_BACKEND_ENTRY_POINT_GROUP
from phlo.cli import show
from phlo.config import age_keys
from phlo.config import project_secrets as store
from phlo.config.project import runs_without_containers
from phlo.config.secret_ages import secret_ages
from phlo.installed_packages import entry_points
from phlo.logging import get_logger
from phlo.secret_readers import SecretReaders, readers_of_containers, readers_of_processes

if TYPE_CHECKING:
    from phlo.plugins.discovery._service_definition import ServiceDefinition

logger = get_logger(__name__)

_BACKUP_KEY = "Part of the key to the bucket that backups are copied to"


def where_kept(phlo_dir: Path) -> dict[str, Any]:
    """Where the secrets are, and whether this machine can read them."""
    form = store.secrets_form(phlo_dir)
    kept: dict[str, Any] = {"form": form, "place": None, "readable": True, "problem": None}
    # The key that opens encrypted secrets, or that would once they are encrypted.
    kept["key_file"] = str(age_keys.key_file())
    kept["vaults"] = _installed_vaults()
    if form == "plaintext":
        kept["place"] = store.plaintext_secrets_path(phlo_dir).relative_to(phlo_dir.parent)
    elif form == "encrypted":
        kept["place"] = store.encrypted_secrets_path(phlo_dir).relative_to(phlo_dir.parent)
        kept["people"] = len(store.project_recipients(phlo_dir))
    elif form == "provider":
        provider = store.project_provider(phlo_dir)
        kept["place"] = provider.describe() if provider else None
    kept["place"] = str(kept["place"]) if kept["place"] else None
    try:
        store.read_project_secrets(phlo_dir)
    except store.ProjectSecretsError as exc:
        kept |= {"readable": False, "problem": str(exc)}
    return kept


def _installed_vaults() -> list[str]:
    """What the installed packages can keep secrets in, as people call it."""
    vaults: set[str] = set()
    for entry in entry_points(group=SECRET_BACKEND_ENTRY_POINT_GROUP):
        try:
            found = entry.load()
            spec = found() if callable(found) and not hasattr(found, "read") else found
        except Exception:  # reason: a broken package must not hide the passwords
            logger.warning("secret_backend_not_loaded", backend=entry.name, exc_info=True)
            continue
        vaults.update((getattr(spec, "metadata", None) or {}).get("compatible") or [entry.name])
    return sorted(vaults, key=str.lower)


def overview(root: Path) -> dict[str, Any]:
    """Every secret of the project, without its value. Nothing is changed."""
    phlo_dir = root / ".phlo"
    kept = where_kept(phlo_dir)
    found: dict[str, Any] = {"kept": kept, "secrets": [], "blockers": [], "unfinished": []}
    if not kept["readable"]:
        return found
    plan, readers, described, idle = _looked_at(root)
    ages = secret_ages(phlo_dir)
    plans = {item.name: item for item in plan.secrets}
    values = {
        name: value
        for name, value in sorted(store.read_project_secrets(phlo_dir).items())
        if not name.startswith(store.ROTATION_PREVIOUS_PREFIX) and name not in idle
    }
    found["secrets"] = [
        {
            "name": name,
            "description": described.get(name),
            "has_value": bool(value),
            "changed_at": ages.get(name),
            **(_from_phlo(plans[name], readers) if name in plans else _from_you(name, readers)),
        }
        for name, value in values.items()
    ]
    found["blockers"] = list(plan.blockers)
    found["unfinished"] = _unfinished(root)
    return found


def _from_phlo(item: rotation.SecretPlan, readers: SecretReaders) -> dict[str, Any]:
    return {
        "made_by": "phlo",
        "used_by": readers.of(item.name) or list(item.services),
        "swap": "no" if item.action == "refuse" else "yes",
        "why_not": item.reason,
        "waits_for": list(item.waits_for),
        "effects": list(item.impacts),
        # These keep it in their own data, so phlo changes it there first.
        "changed_in": sorted({service for service, _ in item.appliers}),
    }


def _from_you(name: str, readers: SecretReaders) -> dict[str, Any]:
    backups = name.startswith(store.BACKUP_KEYS_PREFIX)
    return {
        "made_by": "you",
        "used_by": [] if backups else readers.of(name),
        "swap": "no",
        "why_not": None,
        "waits_for": [],
        "effects": [],
        "changed_in": [],
    } | ({"description": _BACKUP_KEY} if backups else {})


def _looked_at(
    root: Path,
) -> tuple[rotation.RotationPlan, SecretReaders, dict[str, str], frozenset[str]]:
    if runs_without_containers(root):
        from phlo.cli.commands.services.containerless import ProcessStack, rotated_services

        services = rotated_services(root)
        running = ProcessStack(root).running_services()
        plan = rotation.plan_rotation(root, services=services, running=running)
        readers = readers_of_processes(services)
    else:
        services = rotation.installed_services(root)
        try:
            plan = rotation.plan_rotation(root, services=services)
        except (click.ClickException, OSError):
            # Without an answer from the containers, nothing can be swapped in them now.
            logger.warning("secrets_containers_not_inspected", exc_info=True)
            plan = rotation.plan_rotation(root, services=services, running=())
        readers = readers_of_containers(root, services)
    return plan, readers, _descriptions(), _idle(services)


def _idle(services: Iterable[ServiceDefinition]) -> frozenset[str]:
    """Secrets that are only for use with a service this project does not run."""
    services = list(services)
    names = {service.name for service in services}
    return frozenset(
        name
        for service in services
        for name, config in (service.env_vars or {}).items()
        if isinstance(config, Mapping) and config.get("only_with", service.name) not in names
    )


def _descriptions() -> dict[str, str]:
    """What each secret that a package knows is for, also of services this project lacks."""
    from phlo.plugins.discovery.services import ServiceDiscovery

    return {
        name: str(config["description"])
        for service in ServiceDiscovery().discover().values()
        for name, config in (service.env_vars or {}).items()
        if isinstance(config, Mapping) and config.get("secret") and config.get("description")
    }


def _unfinished(root: Path) -> list[str]:
    """The secrets of a swap that was cut off."""
    path = root / rotation.JOURNAL
    if not path.is_file():
        return []
    return [str(name) for name in json.loads(path.read_text(encoding="utf-8")).get("names") or []]


def describe(found: dict[str, Any]) -> None:
    """Print the overview for someone who reads it in a terminal."""
    if found["kept"]["problem"]:
        show.warning(f"This machine cannot read the secrets: {found['kept']['problem']}")
    for secret in found["secrets"]:
        show.heading(secret["name"], secret["description"] or None)
        show.facts(
            {
                "Changed": show.minute(secret["changed_at"])
                if secret["changed_at"]
                else "not recorded",
                "Used by": ", ".join(secret["used_by"]) or None,
                "Fixed": f"phlo cannot change it: {secret['why_not']}"
                if secret["why_not"]
                else None,
            }
        )
        show.line()
