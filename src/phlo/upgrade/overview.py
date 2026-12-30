"""Which release this lakehouse runs, what upgrading it would change, and how past upgrades went."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any

from phlo.backup.stack import StackError
from phlo.config.project import runs_without_containers
from phlo.upgrade.engine import (
    UPGRADES_DIR,
    Stack,
    UpgradeError,
    UpgradeJournal,
    UpgradePlan,
    has_changed_since,
    load_journal,
    load_plan,
    locked_release,
    upgrade_history,
)
from phlo.upgrade.packages import installed_phlo, planned_packages
from phlo.upgrade.whats_new import whats_new

if TYPE_CHECKING:
    from collections.abc import Mapping

_LOOKED = "looked.json"
_WHATS_NEW = "whats-new.json"
_WITHOUT_CONTAINERS = "phlo upgrade packages"
_SHOWN = 20
# An upgrade in one of these states changed the lakehouse, so it can be undone.
_CAN_GO_BACK = frozenset({"applied", "failed", "interrupted", "rollback_failed"})


def note_newest(root: Path, version: str) -> None:
    """Remember what the newest release was when someone last asked."""
    folder = Path(root) / UPGRADES_DIR
    folder.mkdir(parents=True, exist_ok=True, mode=0o700)
    seen = {"at": datetime.now(UTC).isoformat(), "newest": version}
    (folder / _LOOKED).write_text(json.dumps(seen), encoding="utf-8")


def keep_whats_new(root: Path, token: str) -> dict[str, Any] | None:
    """Read what is new in the phlo that a plan upgrades to, and keep it beside the plan."""
    folder = Path(root) / UPGRADES_DIR / token
    planned = folder / "project" / "uv.lock"
    notes = whats_new((Path(root) / "uv.lock").read_bytes(), planned.read_bytes())
    (folder / _WHATS_NEW).write_text(json.dumps(notes), encoding="utf-8")
    return notes


def _whats_new(root: Path, token: str) -> dict[str, Any] | None:
    try:
        return json.loads((root / UPGRADES_DIR / token / _WHATS_NEW).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def overview(project_dir: Path, stack: Stack | None = None) -> dict[str, Any]:
    """Everything someone needs to know before they upgrade, or go back. Asks nobody outside."""
    root = Path(project_dir).resolve()
    release, not_possible = None, None
    without_containers = runs_without_containers(root)
    if without_containers:
        release = installed_phlo(root)
        not_possible = (
            "It runs without containers, so an upgrade is a backup, new packages and a restart."
        )
    else:
        try:
            release = locked_release(root)
        except UpgradeError as exc:
            said = (str(exc), getattr(exc, "hint", None))
            not_possible = " ".join(_sentence(part) for part in said if part)
    history = upgrade_history(root)
    plan = None if not_possible else _open_plan(root, history)
    return {
        "release": release,
        "not_possible": not_possible,
        "command": _WITHOUT_CONTAINERS if without_containers else None,
        "looked": _looked(root),
        "plan": {
            **_what_changes(plan),
            "not_answering": _not_answering(plan, stack),
            "whats_new": _whats_new(root, plan.token),
        }
        if plan
        else None,
        "newer": planned_packages(root) if without_containers else None,
        "upgrades": _past(root, history)[:_SHOWN],
    }


def _sentence(text: str) -> str:
    return f"{text[0].upper()}{text[1:].rstrip('.')}."


def _looked(root: Path) -> dict[str, str] | None:
    try:
        seen = json.loads((root / UPGRADES_DIR / _LOOKED).read_text(encoding="utf-8"))
        return {"at": str(seen["at"]), "newest": str(seen["newest"])}
    except (OSError, ValueError, KeyError, TypeError):
        return None


def _open_plan(root: Path, history: list[dict[str, Any]]) -> UpgradePlan | None:
    """The newest plan, if it was not used and still fits the project."""
    if not history or history[-1]["state"] != "planned":
        return None
    try:
        plan = load_plan(root, history[-1]["token"])
    except UpgradeError:
        return None
    return None if has_changed_since(root, plan) else plan


def _what_changes(plan: UpgradePlan) -> dict[str, Any]:
    return {
        "token": plan.token,
        "created_at": plan.created_at,
        "from": plan.from_version,
        "to": plan.to_version,
        "packages": [
            {"name": name, "before": plan.current.get(name), "after": plan.target.get(name)}
            for name in sorted({*plan.current, *plan.target})
            if plan.current.get(name) != plan.target.get(name)
        ],
        "images": [
            {"name": name, "before": before, "after": after}
            for name, (before, after) in plan.images.items()
            if before != after
        ],
        "reloaded": [{"name": name, **majors} for name, majors in plan.major_changes.items()],
        "settings": [*plan.config.get("changes", []), *_code_moved(plan.domains)],
        "files": [
            {"path": change["path"], "state": change["state"]} for change in plan.stack_changes
        ],
        "records": plan.migrations,
        "services": plan.running_services,
        "blockers": plan.blockers,
    }


def _code_moved(domains: Mapping[str, Any]) -> list[str]:
    if not domains:
        return []
    count = len(domains["moves"])
    return [f"The project's code moves into a folder for each domain, in domains/ ({count} files)"]


def _not_answering(plan: UpgradePlan, stack: Stack | None) -> list[str]:
    """Services that are down already. The upgrade does not wait for them, or mend them."""
    from phlo.upgrade.engine import ComposeStack, broken_services, subprocess_runner

    try:
        stack = stack or ComposeStack(Path(plan.project_root), subprocess_runner)
        return broken_services(stack)
    except (UpgradeError, StackError, OSError):
        return []


def _past(root: Path, history: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """How each upgrade went, newest first. Only the last one still in place can be undone."""
    past: list[dict[str, Any]] = []
    started = in_place = False
    for item in reversed(history):
        state = item["state"]
        # One that failed is over once another was started after it.
        open_to_undo = state == "applied" or (state in _CAN_GO_BACK and not started)
        past.append(_how_it_went(root, item, can_go_back=open_to_undo and not in_place))
        started = started or state not in {"planned", "aborted"}
        in_place = in_place or open_to_undo
    return past


def _how_it_went(root: Path, item: dict[str, Any], *, can_go_back: bool) -> dict[str, Any]:
    journal = load_journal(root, item["token"]) or UpgradeJournal(token=item["token"])
    return {
        **item,
        "started_at": journal.steps[0]["at"] if journal.steps else None,
        "finished_at": journal.steps[-1]["at"] if journal.steps else None,
        "error": journal.error,
        "not_started": journal.not_started,
        "tables_checked": len(journal.table_counts) if journal.table_counts else None,
        "can_go_back": can_go_back,
    }
