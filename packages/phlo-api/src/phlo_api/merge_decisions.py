"""Which side's columns a merge takes for a table that both branches changed.

A decision is for exactly two versions of the branches. Once either branch moves on, it no
longer counts, because the columns that somebody looked at may have changed since.
"""

from __future__ import annotations

import json
from datetime import datetime
from typing import Any, Literal
from uuid import uuid4

from pydantic import Field, field_validator

from phlo_api.database import transaction
from phlo_api.v1_contract import Environment, WireModel

Side = Literal["source", "target"]
_COLUMNS = (
    "decision_id,env,source_ref,target_ref,source_hash,target_hash,table_key,columns,actor,"
    "coalesce((SELECT name FROM phlo.person WHERE subject=actor),actor),justification,created_at"
)


class MergeDecisionInput(WireModel):
    target: str = Field(min_length=1, max_length=256)
    source_hash: str = Field(min_length=1, max_length=256)
    target_hash: str = Field(min_length=1, max_length=256)
    table_key: str = Field(min_length=1, max_length=512)
    columns: dict[str, Side] = Field(min_length=1, max_length=500)
    justification: str = Field(min_length=1, max_length=4000)

    @field_validator("target", "source_hash", "target_hash", "table_key", "justification")
    @classmethod
    def _not_blank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("value cannot be blank")
        return value

    @field_validator("columns")
    @classmethod
    def _names(cls, value: dict[str, Side]) -> dict[str, Side]:
        if any(not name.strip() or len(name) > 512 for name in value):
            raise ValueError("column names must contain 1 to 512 non-blank characters")
        return value


class MergeDecision(WireModel):
    id: str
    env: Environment
    source_ref: str
    target_ref: str
    source_hash: str
    target_hash: str
    table_key: str
    columns: dict[str, Side]
    # The id of who decided, and what they are called where phlo knows.
    actor: str
    actor_name: str
    justification: str
    created_at: datetime


class MergeDecisionPage(WireModel):
    env: Environment
    items: list[MergeDecision]


def _decision(row: tuple[Any, ...]) -> MergeDecision:
    return MergeDecision(**dict(zip(MergeDecision.model_fields, row, strict=True)))


def load(
    env: Environment, source_ref: str, target_ref: str, source_hash: str, target_hash: str
) -> list[MergeDecision]:
    """What was decided for exactly these versions of the two branches."""
    with transaction() as connection, connection.cursor() as cur:
        cur.execute(
            f"SELECT {_COLUMNS} FROM phlo.merge_decision WHERE env=%s AND source_ref=%s"
            " AND target_ref=%s AND source_hash=%s AND target_hash=%s ORDER BY table_key",
            (env, source_ref, target_ref, source_hash, target_hash),
        )
        return [_decision(row) for row in cur.fetchall()]


def decide(
    cur: Any, env: Environment, source_ref: str, given: MergeDecisionInput, actor: str
) -> MergeDecision:
    """Write down a decision. A later one about the same table takes its place."""
    cur.execute(
        "INSERT INTO phlo.merge_decision(decision_id,env,source_ref,target_ref,source_hash,"
        "target_hash,table_key,columns,actor,justification)"
        " VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)"
        " ON CONFLICT (env,source_ref,target_ref,source_hash,target_hash,table_key) DO UPDATE"
        " SET decision_id=EXCLUDED.decision_id,columns=EXCLUDED.columns,actor=EXCLUDED.actor,"
        f"justification=EXCLUDED.justification,created_at=now() RETURNING {_COLUMNS}",
        (
            uuid4().hex,
            env,
            source_ref,
            given.target,
            given.source_hash,
            given.target_hash,
            given.table_key,
            json.dumps(given.columns),
            actor,
            given.justification,
        ),
    )
    return _decision(cur.fetchone())
