"""The run database's records and the locks that say who is alive."""

from __future__ import annotations

import subprocess
import sys

from phlo_dbos.locks import FileLocks, is_free
from phlo_dbos.store import Store


def test_the_same_launch_is_recorded_once(shop, asset):
    shop.add(asset("a"))
    launch = shop.plan("a")
    plan = shop.store.launch(launch)["plan"]
    assert shop.store.add_launch(launch, plan, origin="cli") is False


def test_a_launch_given_up_on_fails_everything_left(shop, asset):
    shop.add(asset("a"), asset("b", ("a",)))
    launch = shop.plan("a", "b")
    shop.store.start_launch(launch, host="here", pid=1)
    shop.store.fail_launch(launch, "its process died")
    assert shop.states(launch) == {"a": "failed", "b": "failed"}
    assert shop.store.launch(launch)["error"] == "its process died"
    assert shop.store.unfinished() == []


def test_a_cancelled_launch_leaves_nothing_unfinished(shop, asset):
    shop.add(asset("a"))
    launch = shop.plan("a")
    shop.store.finish_launch(launch, "cancelled")
    assert shop.states(launch) == {"a": "cancelled"}


def test_each_project_has_its_own_schema():
    names = {
        Store("sqlite://", project).schema for project in ("shop", "Shop", "my shop", "my-shop")
    }
    assert len(names) == 4
    assert "phlo_dbos_shop" in names


def test_a_lock_ends_with_the_process_that_holds_it(tmp_path):
    holder = subprocess.Popen(
        [
            sys.executable,
            "-c",
            "import sys, time; from pathlib import Path; from phlo_dbos.locks import FileLocks;"
            f"assert FileLocks(Path({str(tmp_path)!r})).acquire('x');"
            "print('held', flush=True); time.sleep(60)",
        ],
        stdout=subprocess.PIPE,
        text=True,
    )
    locks = FileLocks(tmp_path)
    try:
        assert holder.stdout is not None and holder.stdout.readline() == "held\n"
        assert not is_free(locks, "x")
    finally:
        holder.kill()
        holder.wait()
        if holder.stdout is not None:
            holder.stdout.close()
    assert is_free(locks, "x")
