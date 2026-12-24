"""Which release this lakehouse runs, what upgrading it would change, and how past upgrades went."""

from __future__ import annotations

import json
import re
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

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

_LOOKED = "looked.json"
_WITHOUT_CONTAINERS = (
    "uv run phlo services stop",
    "uv lock --upgrade",
    "uv sync",
    "uv run phlo services start",
)
_SHOWN = 20
_HUNK = re.compile(r"^@@ -(\d+)(?:,(\d+))? ")
# An upgrade in one of these states changed the lakehouse, so it can be undone.
_CAN_GO_BACK = frozenset({"applied", "failed", "interrupted", "rollback_failed"})


def note_newest(root: Path, version: str) -> None:
    """Remember what the newest release was when someone last asked."""
    folder = Path(root) / UPGRADES_DIR
    folder.mkdir(parents=True, exist_ok=True, mode=0o700)
    seen = {"at": datetime.now(UTC).isoformat(), "newest": version}
    (folder / _LOOKED).write_text(json.dumps(seen), encoding="utf-8")


def overview(project_dir: Path, stack: Stack | None = None) -> dict[str, Any]:
    """Everything someone needs to know before they upgrade, or go back. Asks nobody outside."""
    root = Path(project_dir).resolve()
    release, not_possible = None, None
    without_containers = runs_without_containers(root)
    if without_containers:
        not_possible = (
            "It runs without containers, so an upgrade is new packages and a restart. "
            "Run these in the project's folder."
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
        "by_hand": list(_WITHOUT_CONTAINERS) if without_containers else [],
        "looked": _looked(root),
        "plan": {**_what_changes(plan), "not_answering": _not_answering(plan, stack)}
        if plan
        else None,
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
        "settings": _settings(plan),
        "files": [
            {"path": change["path"], "state": change["state"]} for change in plan.stack_changes
        ],
        "records": plan.migrations,
        "services": plan.running_services,
        "blockers": plan.blockers,
    }


def _settings(plan: UpgradePlan) -> dict[str, Any] | None:
    """phlo.yaml as it is, and as the upgrade writes it."""
    if not plan.config:
        return None
    before = (Path(plan.project_root) / "phlo.yaml").read_text(encoding="utf-8")
    return {"before": before, "after": _with_diff(before, plan.config["diff"])}


def _with_diff(text: str, diff: str) -> str:
    """``text`` with a unified diff made from it put in."""
    lines, done, result = text.splitlines(), 0, []
    for line in diff.splitlines():
        if hunk := _HUNK.match(line):
            start = int(hunk[1]) - (hunk[2] != "0")
            result += lines[done:start]
            done = start
        elif not line.startswith(("--- ", "+++ ", "\\")):
            if line[:1] != "-":
                result.append(line[1:])
            if line[:1] != "+":
                done += 1
    return "\n".join([*result, *lines[done:]]) + "\n"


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
