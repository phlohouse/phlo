"""Which schedules an incident itself paused, and starting those again once it is over.

A pause names every schedule that it is for. Only one that phlo really stopped for it is
marked ``held``: one that was stopped already is somebody else's. The mark goes when somebody
starts or stops the schedule by hand, since from then on its state is their choice.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from typing import Any

from fastapi import HTTPException

from phlo_api.v1_contract import Environment

Target = dict[str, Any]


def _lock(cur: Any, env: Environment) -> None:
    """Let one change at a time decide who holds a schedule, until its transaction ends."""
    cur.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s,0))", (f"incident-pauses:{env}",))


def _same(one: Target, other: Target) -> bool:
    return all(
        one.get(key) == other.get(key) for key in ("location", "repository_name", "schedule_id")
    )


def _mark(cur: Any, effect_id: str, held: bool, which: Callable[[Target], bool]) -> None:
    cur.execute(
        "SELECT payload->'targets' FROM phlo.incident_effect WHERE effect_id=%s FOR UPDATE",
        (effect_id,),
    )
    row = cur.fetchone()
    if row is None or row[0] is None:
        return
    targets = [{**target, "held": held} if which(target) else target for target in row[0]]
    cur.execute(
        """UPDATE phlo.incident_effect SET payload=jsonb_set(payload,'{targets}',%s::jsonb)
           WHERE effect_id=%s""",
        (json.dumps(targets), effect_id),
    )


def hold(cur: Any, env: Environment, effect_id: str, target: Target) -> None:
    """Remember that phlo stopped this schedule for the incident."""
    _lock(cur, env)
    _mark(cur, effect_id, True, lambda item: _same(item, target))


def let_go(cur: Any, env: Environment, schedule_id: str) -> None:
    """Somebody started or stopped the schedule by hand, so no incident starts it again."""
    _lock(cur, env)
    cur.execute(
        """SELECT effect_id FROM phlo.incident_effect
           WHERE env=%s AND kind='pause' AND payload @> %s::jsonb""",
        (env, json.dumps({"targets": [{"schedule_id": schedule_id, "held": True}]})),
    )
    for (effect_id,) in cur.fetchall():
        _mark(cur, effect_id, False, lambda item: item.get("schedule_id") == schedule_id)


def _held(cur: Any, env: Environment, incident_id: str) -> list[tuple[str, Target]]:
    cur.execute(
        """SELECT effect_id,payload->'targets' FROM phlo.incident_effect
           WHERE env=%s AND incident_id=%s AND kind='pause'
             AND payload @> '{"targets":[{"held":true}]}' ORDER BY updated_at,effect_id""",
        (env, incident_id),
    )
    return [
        (effect_id, target)
        for effect_id, targets in cur.fetchall()
        for target in targets
        if target.get("held")
    ]


def refuse_while_pausing(cur: Any, env: Environment, incident_id: str) -> None:
    """What a pause at work has stopped is not known yet, so it can't be started again either."""
    cur.execute(
        """SELECT 1 FROM phlo.incident_effect WHERE env=%s AND incident_id=%s AND kind='pause'
           AND status='delivering' AND updated_at >= now()-interval '5 minutes'""",
        (env, incident_id),
    )
    if cur.fetchone() is not None:
        raise HTTPException(
            status_code=409,
            detail="phlo is still pausing schedules for this incident. Try again in a moment.",
        )


def to_restart(cur: Any, env: Environment, incident_id: str) -> list[Target]:
    """What the incident still holds, unless starting that was asked for already."""
    _lock(cur, env)
    cur.execute(
        """SELECT 1 FROM phlo.incident_effect WHERE env=%s AND incident_id=%s
           AND kind='resume' AND status<>'delivered' AND NOT (payload ? 'refused')""",
        (env, incident_id),
    )
    if cur.fetchone() is not None:
        return []
    return [target for _, target in _held(cur, env, incident_id)]


def was_refused(cur: Any, env: Environment, incident_id: str) -> bool:
    """Whether somebody without the right to start the schedules asked for it already."""
    cur.execute(
        """SELECT 1 FROM phlo.incident_effect WHERE env=%s AND incident_id=%s
           AND kind='resume' AND payload ? 'refused'""",
        (env, incident_id),
    )
    return cur.fetchone() is not None


def forget_refusal(cur: Any, env: Environment, incident_id: str) -> None:
    """Somebody who may start the schedules does it now."""
    cur.execute(
        """DELETE FROM phlo.incident_effect WHERE env=%s AND incident_id=%s
           AND kind='resume' AND payload ? 'refused'""",
        (env, incident_id),
    )


def _hand_over(
    cur: Any, env: Environment, incident_id: str, effect_id: str, target: Target
) -> bool:
    """Leave a schedule stopped for another incident that still wants it so."""
    cur.execute(
        """SELECT e.effect_id,e.payload->'targets' FROM phlo.incident_effect e
           JOIN phlo.incident i ON i.env=e.env AND i.incident_id=e.incident_id
           WHERE e.env=%s AND e.incident_id<>%s AND e.kind='pause'
             AND i.pause_downstream AND i.status<>'resolved' AND e.payload @> %s::jsonb
           ORDER BY e.updated_at,e.effect_id""",
        (env, incident_id, json.dumps({"targets": [{"schedule_id": target["schedule_id"]}]})),
    )
    for other, targets in cur.fetchall():
        if any(_same(item, target) for item in targets):
            _mark(cur, other, True, lambda item: _same(item, target))
            _mark(cur, effect_id, False, lambda item: _same(item, target))
            return True
    return False


def take(cur: Any, env: Environment, incident_id: str) -> list[tuple[str, Target]]:
    """What to start now, each with its pause, after leaving other incidents what they need."""
    _lock(cur, env)
    return [
        (pause_id, target)
        for pause_id, target in _held(cur, env, incident_id)
        if not _hand_over(cur, env, incident_id, pause_id, target)
    ]


def finish(
    cur: Any,
    env: Environment,
    effect_id: str,
    outcomes: list[tuple[tuple[str, Target], str]],
) -> list[str]:
    """Write down how starting them went, and return the schedules started so far."""
    _lock(cur, env)
    for (pause_id, target), outcome in outcomes:
        if outcome != "failed":
            _mark(cur, pause_id, False, lambda item, target=target: _same(item, target))
    started = [
        {"schedule_id": target["schedule_id"]}
        for (_, target), outcome in outcomes
        if outcome == "started"
    ]
    cur.execute(
        """UPDATE phlo.incident_effect
           SET payload=payload || jsonb_build_object(
               'started', COALESCE(payload->'started','[]') || %s::jsonb)
           WHERE effect_id=%s RETURNING payload->'started'""",
        (json.dumps(started), effect_id),
    )
    return [item["schedule_id"] for item in cur.fetchone()[0]]
