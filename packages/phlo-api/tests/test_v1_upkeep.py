"""An administrator sees what phlo does by itself, and whether phlo has an update."""

from datetime import UTC, datetime

from phlo.config.project import clear_config_cache
from phlo.hostjobs import store
from phlo.hostjobs.upkeep import Clock
from security_test_support import authenticated_client


def test_the_jobs_their_times_and_what_the_last_look_found(monkeypatch, tmp_path):
    monkeypatch.setenv("PHLO_PROJECT_PATH", str(tmp_path))
    (tmp_path / "phlo.yaml").write_text("name: shop\ntimezone: Europe/Paris\n")
    clear_config_cache()
    now = datetime.now(UTC)
    state = store.HelperState(seen_at=now, version="0.20.0", process=1)
    store.write_private(tmp_path / store.RECORDS / "helper.json", state.model_dump_json())
    done = store.Job(
        id="a" * 32,
        kind="upgrades.check",
        details={},
        asked_by="phlo",
        asked_at=now,
        state="done",
        finished_at=now,
        version="0.20.0",
        result={"newer": True, "now": "0.20.0", "newest": "0.21.0"},
    )
    Clock(tmp_path).finished(done)

    found = authenticated_client("admin").get("/api/v1/upkeep")

    assert found.status_code == 200, found.text
    answer = found.json()
    assert (answer["running"], answer["enabled"], answer["timezone"]) == (
        True,
        True,
        "Europe/Paris",
    )
    assert answer["update"] == {"now": "0.20.0", "newest": "0.21.0"}
    updates, backups = answer["jobs"][:2]
    assert updates["last"]["said"] == "There is a newer phlo: 0.21.0."
    assert updates["next_at"] is not None
    assert (backups["cron"], backups["next_at"], backups["last"]) == (None, None, None)


def test_only_an_administrator_sees_them(monkeypatch, tmp_path):
    monkeypatch.setenv("PHLO_PROJECT_PATH", str(tmp_path))
    assert authenticated_client("viewer").get("/api/v1/upkeep").status_code == 403
