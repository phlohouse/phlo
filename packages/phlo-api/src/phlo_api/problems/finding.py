"""What is wrong now, as phlo sees it, and whether what was wrong before is over."""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta
from typing import Any, Literal

from phlo_api.activity import OVER, Scene, failure_reasons
from phlo_api.problems.checks import CheckState, CheckStates

Kind = Literal["load", "check", "late", "report"]
_RULE_LENGTH = 60


@dataclass(frozen=True, slots=True)
class Found:
    """Something that is wrong now."""

    kind: Kind
    # What makes it the same thing the next time.
    about: str
    title: str
    says: str
    began_at: datetime
    last_at: datetime
    assets: tuple[str, ...]
    run_id: str | None = None
    facts: dict[str, Any] = field(default_factory=dict)
    # Each time that it was seen, the latest first, where that is known.
    seen_at: tuple[datetime, ...] = ()

    def since(self, moment: datetime) -> Found:
        """The same without what was seen before ``moment``, when it was over for a while."""
        seen = tuple(at for at in self.seen_at if at > moment)
        return replace(self, seen_at=seen, began_at=seen[-1]) if seen else self

    def facts_from(self, began_at: datetime) -> dict[str, Any]:
        """Its facts, with how often it was seen since it began."""
        if not self.seen_at:
            return self.facts
        return {**self.facts, "times": sum(at >= began_at for at in self.seen_at)}


@dataclass(frozen=True, slots=True)
class Known:
    """A problem that phlo noted earlier and that was not over then."""

    problem_id: str
    kind: Kind
    about: str
    last_at: datetime
    assets: tuple[str, ...]


def short(asset: str) -> str:
    return asset.rsplit("/", 1)[-1]


def about_check(asset: str, name: str) -> str:
    return f"{asset}:{name}"


def in_words(name: str) -> str:
    """The name of a check, as people would write it."""
    words = " ".join(name.replace("_", " ").replace(".", " ").split())
    return words[:1].upper() + words[1:]


def check_title(name: str, description: str | None, rows: int | None) -> str:
    """What fails, in the words of its check: a short rule says more than the name."""
    says = (description or "").strip()
    is_rule = says and len(says) <= _RULE_LENGTH and not says.endswith(".")
    words = says if is_rule and not says.startswith("The test ") else in_words(name)
    if not rows:
        return f"“{words}” fails"
    return f"{rows:,} {'row fails' if rows == 1 else 'rows fail'} “{words}”"


def _check(state: CheckState) -> Found:
    rows = state.failed_rows
    return Found(
        kind="check",
        about=about_check(state.asset, state.name),
        title=check_title(state.name, state.description, rows),
        says=state.description or "",
        began_at=state.failed_at[-1],
        last_at=state.at,
        assets=(state.asset,),
        run_id=state.run_id,
        facts={
            "check": state.name,
            "failed_rows": rows,
            "all_rows": state.all_rows,
        },
        seen_at=state.failed_at,
    )


def problems_now(scene: Scene, checks: CheckStates) -> list[Found]:
    """Everything that is wrong now, apart from what people reported."""
    found = [
        Found(
            kind="load",
            about=reason.id,
            title=reason.title,
            says=reason.detail,
            began_at=scene.began.get(reason.id, reason.first_failed_at),
            last_at=reason.last_failed_at,
            assets=tuple(sorted(asset for asset, stop in stops.items() if stop.state not in OVER)),
            run_id=reason.latest_run_id,
            facts={
                "jobs": [job.job_id for job in reason.jobs if job.state not in OVER],
                "runs": reason.run_count,
            },
        )
        for reason, stops in failure_reasons(scene)
        if scene.stands(reason.id)
    ]
    for asset, table in scene.only_tables().items():
        updated, limit = scene.updated_at(asset), table.late_after_seconds
        if scene.standing(asset) != "late" or updated is None or limit is None:
            continue
        due = updated + timedelta(seconds=limit)
        found.append(
            Found(
                kind="late",
                about=asset,
                title=f"{short(asset)} is late",
                says="",
                began_at=due,
                last_at=due,
                assets=(asset,),
                facts={"due_at": due.isoformat(), "updated_at": updated.isoformat()},
            )
        )
    found.extend(
        _check(state)
        for state in checks.states
        # A check that stops the load is what the load failed for.
        if not state.passed and scene.standing(state.asset) != "stopped"
    )
    return found


def is_over(problem: Known, scene: Scene, checks: CheckStates) -> bool:
    """Whether a problem that is not among those of now is over, or only out of sight."""
    if problem.kind == "report":
        return False
    standing = [
        asset
        for asset in problem.assets
        if asset in scene.tables and not scene.tables[asset].turned_off
    ]
    if problem.kind == "late":
        return True
    if problem.kind == "check":
        return not standing or _check_over(problem, scene, checks)
    if problem.about in scene.parts or (scene.complete and problem.last_at >= scene.since):
        return True
    # It failed before the runs that are looked at. It goes on until its tables load.
    return all(
        (loaded := scene.updated_at(asset)) is not None and loaded > problem.last_at
        for asset in standing
    )


def _check_over(problem: Known, scene: Scene, checks: CheckStates) -> bool:
    asset = problem.assets[0]
    if asset not in checks.known:
        return False
    state = next(
        (one for one in checks.states if about_check(one.asset, one.name) == problem.about), None
    )
    # One that nobody runs any more was taken out of the project.
    return state is None or state.passed or scene.standing(asset) == "stopped"


def ended_at(problem: Known, scene: Scene) -> datetime:
    """When it was over: the last load that it waited for, and otherwise now."""
    loads = [scene.updated_at(asset) for asset in problem.assets if asset in scene.tables]
    done = max((at for at in loads if at is not None), default=None)
    return done if done is not None and done > problem.last_at else scene.observed_at
