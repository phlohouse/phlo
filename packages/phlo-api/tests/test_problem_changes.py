"""What people changed in the code of a table before something went wrong with it."""

from __future__ import annotations

import subprocess
from datetime import UTC, datetime, timedelta
from pathlib import Path

from phlo_api.problems.changes import changes_before, changes_since, lines_of

BEGAN = datetime(2026, 12, 30, 9, tzinfo=UTC)


def _commit(root: Path, file: str, text: str, *, days_before: float, about: str) -> None:
    path = root / file
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    when = (BEGAN - timedelta(days=days_before)).isoformat()
    git = ["git", "-c", "user.name=Sam Ortiz", "-c", "user.email=sam@shop.test"]
    subprocess.run(["git", "add", "-A"], cwd=root, check=True)
    subprocess.run(
        [*git, "commit", "-qm", about],
        cwd=root,
        check=True,
        env={"PATH": "/usr/bin:/bin", "GIT_AUTHOR_DATE": when, "GIT_COMMITTER_DATE": when},
    )


def test_only_the_code_of_its_tables_from_the_week_before_counts(tmp_path) -> None:
    subprocess.run(["git", "init", "-q", tmp_path], check=True)
    # A project can be a folder of a larger repository.
    root = tmp_path / "shop"
    sales, orders = "transform/daily_sales.sql", "ingest/shop.py"
    _commit(tmp_path, f"shop/{sales}", "select 1", days_before=20, about="Start it")
    _commit(tmp_path, f"shop/{orders}", "def dlt_orders(): ...", days_before=3, about="Load orders")
    _commit(tmp_path, "shop/transform/customers.sql", "select 1", days_before=2, about="Others")
    _commit(tmp_path, f"shop/{sales}", "select 2", days_before=1, about="Take refunds off")
    _commit(tmp_path, f"shop/{sales}", "select 3", days_before=-1, about="After it began")

    found = changes_before(root, ["gold/daily_sales", "dlt_orders"], BEGAN)

    assert [(one.about, one.path, one.asset_id, one.by) for one in found] == [
        ("Take refunds off", sales, "gold/daily_sales", "Sam Ortiz"),
        ("Load orders", orders, "dlt_orders", "Sam Ortiz"),
    ]
    assert found[0].at == BEGAN - timedelta(days=1)
    assert lines_of(root, found[0]).splitlines()[1::2] == ["-select 1", "+select 2"]
    [after] = changes_since(root, ["gold/daily_sales"], BEGAN)
    assert after.about == "After it began"


def test_a_project_without_git_has_no_changes_to_show(tmp_path) -> None:
    (tmp_path / "daily_sales.sql").write_text("select 1")

    assert changes_before(tmp_path, ["daily_sales"], BEGAN) == []
