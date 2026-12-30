"""One setting in phlo.yaml says when a day starts, for every orchestrator."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING

import pytest
from pydantic import ValidationError

from phlo.capabilities.specs import PartitionSpec
from phlo.config.project import project_timezone
from phlo.config_schema import ProjectConfig
from phlo.helpers.partitions import timestamp_partition_key
from phlo.orchestrators.partition_keys import last_daily_partition_key
from phlo.orchestrators.partition_windows import partition_interval, scheduled_partition_key
from phlo.orchestrators.read_model_support import daily_partition_keys
from phlo.plugins.observatory_settings import operational_schedule_slot

if TYPE_CHECKING:
    from pathlib import Path

DAILY = PartitionSpec(kind="daily")
# 21:00 on 10 March in New York, where the 10th is not over yet.
EVENING = datetime(2026, 3, 11, 1, 0, tzinfo=UTC)


@pytest.fixture
def new_york(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    (tmp_path / "phlo.yaml").write_text("name: shop\ntimezone: America/New_York\n")
    monkeypatch.chdir(tmp_path)


def test_a_project_that_does_not_say_uses_utc(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    assert project_timezone().key == "UTC"
    assert last_daily_partition_key(EVENING) == "2026-03-10"
    interval = partition_interval(DAILY, "2026-07-01")
    assert interval is not None
    assert interval.start == datetime(2026, 7, 1, tzinfo=UTC)


@pytest.mark.usefixtures("new_york")
def test_days_start_at_midnight_in_the_projects_time_zone() -> None:
    assert last_daily_partition_key(EVENING) == "2026-03-09"
    assert scheduled_partition_key(DAILY, EVENING) == "2026-03-09"
    assert daily_partition_keys({}, EVENING)[0] == "2026-03-09"
    assert timestamp_partition_key(EVENING) == "2026-03-10"


@pytest.mark.usefixtures("new_york")
@pytest.mark.parametrize(
    ("day", "start", "hours"), [("2026-03-07", 5, 24), ("2026-03-08", 5, 23), ("2026-11-01", 4, 25)]
)
def test_a_day_is_whole_when_the_clocks_change(day: str, start: int, hours: int) -> None:
    interval = partition_interval(DAILY, day)
    assert interval is not None
    assert interval.start == datetime.fromisoformat(day).replace(hour=start, tzinfo=UTC)
    assert (interval.end - interval.start).total_seconds() == hours * 3600


@pytest.mark.usefixtures("new_york")
def test_an_asset_can_have_a_time_zone_of_its_own() -> None:
    tokyo = PartitionSpec(kind="daily", timezone="Asia/Tokyo")
    assert scheduled_partition_key(tokyo, EVENING) == "2026-03-10"


@pytest.mark.usefixtures("new_york")
def test_observatorys_own_times_go_by_the_project_too() -> None:
    assert operational_schedule_slot("Daily at 22:00", EVENING) is None
    slot = operational_schedule_slot("Daily at 20:00", EVENING)
    assert slot is not None
    assert slot.astimezone(UTC) == datetime(2026, 3, 11, 0, 0, tzinfo=UTC)
    assert slot.date().isoformat() == "2026-03-10"


@pytest.mark.usefixtures("new_york")
@pytest.mark.parametrize(
    ("schedule", "before", "slot"),
    [
        # 02:30 does not exist on 8 March, and 01:30 comes twice on 1 November.
        ("Daily at 02:30", "2026-03-08T06:59", "2026-03-08T07:00"),
        ("Sundays at 01:30", "2026-11-01T05:45", "2026-11-01T06:30"),
    ],
)
def test_observatorys_own_times_come_once_when_the_clocks_change(
    schedule: str, before: str, slot: str
) -> None:
    due = datetime.fromisoformat(slot + "Z")
    assert operational_schedule_slot(schedule, datetime.fromisoformat(before + "Z")) is None
    for later in (due, due + timedelta(hours=2)):
        found = operational_schedule_slot(schedule, later)
        assert found is not None and found.astimezone(UTC) == due


@pytest.mark.parametrize(
    ("name", "hint"),
    [
        ("Europe/Lodnon", "did you mean Europe/London"),
        # Some machines find these and others do not.
        ("europe/london", "did you mean Europe/London"),
        ("localtime", "not the name of a time zone"),
        ("", "such as Europe/Paris"),
    ],
)
def test_a_name_that_is_not_a_time_zone_is_refused(name: str, hint: str) -> None:
    with pytest.raises(ValidationError, match=hint):
        ProjectConfig.model_validate({"timezone": name})
