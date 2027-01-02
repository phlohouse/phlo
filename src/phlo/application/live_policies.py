"""Gives running services the project's ``access_policies`` as they are now.

An engine in phlo's own process asks for the rules each time. A server, such as Trino,
reads them from a file of its own, so that file is written again when the rules change.
What labels hide also changes with the models, so it is written before models are built:
a new table never has a labelled column that its engine does not know of.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from pathlib import Path
from time import sleep, time
from typing import Any

from phlo.application.access_policies import change_while_running
from phlo.config.env import resolve_project_root
from phlo.exceptions import PhloConfigError
from phlo.logging import get_logger
from phlo.operations.generated_stack import record_generated
from phlo.plugins.compose.service_files import replaced_files, write_live
from phlo.security.access_policy import PolicyChange, read_access_policies
from phlo.security.labels_seen import note_labels
from phlo.security.policies_now import project_labels, project_policies, settings_now

logger = get_logger(__name__)


def tell_services(
    root: Path, before: Mapping[str, Any], after: Mapping[str, Any], *, check_only: bool = False
) -> PolicyChange | None:
    """Write what services read of the rules in ``after``. ``None`` without services."""
    if not check_only:
        project_policies(root)  # Writes down the labels too, for when a model changes.
    generated = root / ".phlo"
    if not generated.is_dir():
        return None
    change = change_while_running(before, after)
    if not check_only and (written := write_live(generated, change.files, replaced_files(after))):
        record_generated(generated, written)
    return change


def follow_labels_before_build(
    root: Path | None = None, *, read_models: Callable[[], object] = lambda: None
) -> None:
    """Have the engines hide what labels hide in tables that are about to be built.

    Does nothing in a project without a rule about a label. ``read_models`` brings up to
    date what the project's models are read from. Waits until the services have read
    their new files. Raises ``PhloConfigError`` when they cannot be told: the tables
    would show what nobody may see.
    """
    where = resolve_project_root(root)
    try:
        settings = settings_now(where)
        policies = read_access_policies(settings)
        if policies is None or not policies.labels:
            return
        read_models()
        note_labels(where, project_labels(where))
        change = tell_services(where, settings, settings)
    except (OSError, ValueError) as exc:
        raise PhloConfigError(
            "phlo could not tell the query engine which columns to hide, so nothing was built: "
            f"{exc}",
            suggestions=["Run phlo authz validate to see what is wrong."],
        ) from exc
    if change is not None and (seconds := _until_read(where, change)):
        logger.info("waiting_for_access_rules", seconds=round(seconds, 1))
        sleep(seconds)


def _until_read(root: Path, change: PolicyChange) -> float:
    """How long it takes until the services have surely read the files, whoever wrote them."""
    written = [
        path.stat().st_mtime for name in change.files if (path := root / ".phlo" / name).is_file()
    ]
    if not written:
        return 0.0
    return min(max(0.0, max(written) + change.settles - time()), change.settles)
