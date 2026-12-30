"""What jobs are called: by phlo when nobody says, and by the project's own files."""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

from phlo.capabilities.orchestrator_reads import OrchestratorAsset
from phlo.descriptions import plan_job_words, project_jobs, read_descriptions
from phlo.exceptions import PhloConfigError
from phlo.orchestrators.job_names import schedule_about, schedule_name, watch_about, watch_name

if TYPE_CHECKING:
    from pathlib import Path

DAILY = "schedule_0_6_*_*_*"


def _asset(key: str, table: str | None = None, group: str | None = None) -> OrchestratorAsset:
    metadata = {"phlo/relation": table} if table else {}
    return OrchestratorAsset(key=tuple(key.split("/")), group=group, metadata=metadata)


def test_a_schedule_is_called_after_what_it_builds_and_when() -> None:
    orders = _asset("dlt_orders", "raw.orders")
    # The name of the table, and not that of the tool that loads it.
    assert schedule_name("0 6 * * *", [orders]) == "orders, every day at 06:00"
    assert schedule_name("0 6 * * *", [_asset("shop/b"), _asset("a")]) == (
        "a and b, every day at 06:00"
    )
    # Two tables with one name in two layers.
    assert schedule_name("0 6 * * *", [orders, _asset("orders", "silver.orders")]) == (
        "dlt_orders and orders, every day at 06:00"
    )
    shop = [_asset(key, group="shop") for key in "abc"]
    assert schedule_name("0 * * * *", shop) == "3 shop tables, every hour"
    assert schedule_name("0 * * * *", [*shop, orders]) == "4 tables, every hour"
    assert schedule_name("1 2 3 4 *", [orders]) == "orders, 1 2 3 4 *"
    assert schedule_about("0 6 * * *", [orders], "UTC") == (
        "Builds orders every day at 06:00 (UTC)."
    )
    assert watch_name(orders) == "orders, when its source changes"
    assert watch_about(orders, shop[:2]) == "Builds a and b when the source of orders changes."


def _say(root: Path, job: str, **words: str) -> str:
    (planned,) = plan_job_words(root, job, **words)
    path = root / planned.path
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(planned.content, encoding="utf-8")
    return planned.path


def test_the_project_says_what_a_job_is_called(tmp_path: Path) -> None:
    assert plan_job_words(tmp_path, DAILY, name="") == []
    path = _say(tmp_path, DAILY, name="Nightly load")
    assert (tmp_path / path).read_text() == f"job: {DAILY}\nname: Nightly load\n"

    # A comment of the person who looks after the file stays.
    (tmp_path / path).write_text(f"# Ask Ana.\njob: {DAILY}\nname: Nightly load\n")
    assert _say(tmp_path, DAILY, description="Loads it.") == path
    assert (tmp_path / path).read_text().startswith("# Ask Ana.\n")
    said = project_jobs(tmp_path)[DAILY]
    assert (said.name, said.description) == ("Nightly load", "Loads it.")

    _say(tmp_path, DAILY, name="")
    said = project_jobs(tmp_path)[DAILY]
    assert (said.name, said.description) == (None, "Loads it.")
    assert read_descriptions(tmp_path) == {}


def test_two_jobs_whose_ids_look_alike_get_a_file_each(tmp_path: Path) -> None:
    first = _say(tmp_path, "schedule_0_6_*_*_*", name="Daily")
    second = _say(tmp_path, "schedule_0_6_?_*_*", name="Other")
    assert first != second
    assert {job.name for job in project_jobs(tmp_path).values()} == {"Daily", "Other"}


@pytest.mark.parametrize(
    ("content", "why"),
    [
        ("job: a\nname: [x]\n", "is not right"),
        ("job: a\nowner: me\n", "is not right"),
        ("job: other\n", "described in two files"),
    ],
)
def test_a_file_about_a_job_that_is_wrong_is_named(tmp_path: Path, content: str, why: str) -> None:
    folder = tmp_path / "descriptions"
    folder.mkdir()
    (folder / "a.yml").write_text("job: other\nname: One\n")
    (folder / "b.yml").write_text(content)
    with pytest.raises(PhloConfigError, match=why):
        read_descriptions(tmp_path)
    # The others still count.
    assert project_jobs(tmp_path)["other"].name == "One"
