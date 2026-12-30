"""Tests for putting a version live and going back, on real git repositories."""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

from phlo.config.layout import SHARED_LAYOUT_MARKER
from phlo.deploy import engine
from phlo.deploy.engine import DeployError, Deployment
from phlo.deploy.hold import (
    DeployUnderWay,
    current_hold,
    only_deploy,
    place_hold,
    running_commands,
    starting_runs,
)

if TYPE_CHECKING:
    from pathlib import Path

    from tests.deploy.conftest import Orchestrator, Repository, Services


def _deploy(deployment: Deployment, version: str) -> None:
    plan = engine.plan_deploy(deployment, version)
    assert plan is not None
    engine.put_live(deployment, plan)


def _back(deployment: Deployment) -> None:
    engine.put_live(deployment, engine.plan_back(deployment))


def _nothing_left(root: Path) -> bool:
    return current_hold(root) is None and engine.unfinished(root) is None


def test_a_version_is_loaded_in_a_copy_before_anything_changes(
    repository: Repository, services: Services, deployment: Deployment
) -> None:
    deployment.orchestrator.metadata.name = "dagster"
    repository.write(".phlo/.env.local", "SECRET=x\n")
    plan = engine.plan_deploy(deployment, "v1")
    assert plan is not None
    assert (plan.target.label, plan.current.label, plan.assets) == ("v1", "v2", 1)
    assert plan.changed == (("changed", "domains/orders.py"),)
    assert not plan.packages and not plan.settings

    repository.version("broken", domains__orders="import nothing_here\n")
    repository.git("checkout", "--quiet", "v2")
    with pytest.raises(
        DeployError, match=r"broken does not load, so nothing was changed(.|\n)*nothing_here"
    ):
        engine.plan_deploy(deployment, "broken")
    assert repository.here == "v2" and services.did == []
    assert not (repository.root / ".phlo/deploy/check").exists()
    # The copy was linked to the project's secrets; removing it left them alone.
    assert (repository.root / ".phlo/.env.local").read_text(encoding="utf-8") == "SECRET=x\n"
    assert repository.git("worktree", "list").count("\n") == 0


@pytest.mark.usefixtures("loads")
def test_a_deploy_changes_the_folder_between_runs_and_back(
    repository: Repository,
    services: Services,
    orchestrator: Orchestrator,
    deployment: Deployment,
    said: list[str],
) -> None:
    orchestrator.going = [["orders (run 1)"], ["orders (run 1)"]]
    repository.git("checkout", "--quiet", "--detach", "v1")
    _deploy(deployment, "v2")

    assert repository.here == "v2"
    assert "Waiting for orders (run 1)" in said
    # What starts runs stops first and comes back last, after the code was loaded.
    assert services.did == ["stop worker", "stop web", "start web", "start worker"]
    assert orchestrator.loaded == ["v2"] and orchestrator.released == 1
    assert _nothing_left(repository.root)
    versions = engine.read_versions(repository.root)
    assert versions.live is not None and versions.live.by == "ana"
    assert [item.label for item in versions.before] == ["v1"]

    _back(deployment)
    versions = engine.read_versions(repository.root)
    assert repository.here == "v1" and versions.live is not None and versions.live.name == "v1"
    assert versions.before == []
    assert [entry["back"] for entry in versions.log] == [False, True]
    with pytest.raises(DeployError, match="no version to go back to"):
        engine.plan_back(deployment)
    assert repository.git("status", "--porcelain") == ""


@pytest.mark.usefixtures("loads")
def test_readable_secrets_make_room_for_encrypted_ones_and_come_back(
    repository: Repository, deployment: Deployment
) -> None:
    ignored = repository.root / ".phlo/.gitignore"
    repository.write(".phlo/.gitignore", f"{SHARED_LAYOUT_MARKER}\n{ignored.read_text()}")
    repository.version("plain")
    readable = repository.root / ".phlo/secrets/.env"
    repository.write(".phlo/secrets/.env", "KEY=before\n")
    repository.write(".phlo/secrets.sops.env", "KEY=ENC[x]\n")
    repository.git("add", "--force", ".phlo/secrets.sops.env")
    repository.git("commit", "--quiet", "--message", "encrypted")
    repository.git("tag", "encrypted")
    repository.git("checkout", "--quiet", "plain")

    _deploy(deployment, "encrypted")
    assert not readable.exists()
    _back(deployment)
    assert readable.read_text(encoding="utf-8") == "KEY=before\n"
    assert repository.git("status", "--porcelain", "--untracked-files=no") == ""


@pytest.mark.usefixtures("loads")
def test_going_back_returns_to_the_branch_it_came_from(
    repository: Repository, deployment: Deployment
) -> None:
    _deploy(deployment, "v1")
    assert repository.git("branch", "--show-current") == ""
    _back(deployment)
    assert repository.git("branch", "--show-current") == "main"


@pytest.mark.usefixtures("loads")
def test_a_version_that_fails_where_it_runs_is_undone(
    repository: Repository,
    services: Services,
    orchestrator: Orchestrator,
    deployment: Deployment,
) -> None:
    orchestrator.broken = {"v1"}
    with pytest.raises(DeployError, match=r"v2 is live again(.|\n)*cannot reach the lakehouse"):
        _deploy(deployment, "v1")
    assert repository.here == "v2" and services.up == {"web", "worker", "database"}
    assert engine.read_versions(repository.root).live is None
    assert _nothing_left(repository.root)

    services.fail_apply = 1
    with pytest.raises(DeployError, match=r"v2 is live again(.|\n)*not healthy"):
        _deploy(deployment, "v1")
    assert repository.here == "v2" and services.up == {"web", "worker", "database"}


@pytest.mark.usefixtures("loads")
def test_nothing_starts_when_going_back_fails_too_until_it_works(
    repository: Repository, services: Services, deployment: Deployment
) -> None:
    services.fail_apply = 2
    with pytest.raises(DeployError, match=r"failed as well, so no run starts now"):
        _deploy(deployment, "v1")
    assert "worker" not in services.up
    with (
        pytest.raises(DeployUnderWay, match="stopped half-way"),
        starting_runs(repository.root, "x"),
    ):
        pass
    with pytest.raises(DeployError, match="stopped half-way"):
        engine.plan_deploy(deployment, "v1")

    assert engine.finish_back(deployment).label == "v2"
    assert repository.here == "v2" and services.up == {"web", "worker", "database"}
    assert _nothing_left(repository.root)


@pytest.mark.usefixtures("loads")
def test_giving_up_on_a_long_run_changes_nothing(
    repository: Repository, services: Services, orchestrator: Orchestrator, deployment: Deployment
) -> None:
    orchestrator.going = [["orders (run 1)"]] * 100
    deployment.wait_seconds = 0.02
    with pytest.raises(DeployError, match=r"Still running(.|\n)*orders \(run 1\)"):
        _deploy(deployment, "v1")
    assert repository.here == "v2" and services.did == ["stop worker", "start worker"]
    assert orchestrator.released == 1 and _nothing_left(repository.root)


@pytest.mark.usefixtures("loads")
def test_a_project_that_is_not_running_only_changes_its_folder(
    repository: Repository, services: Services, orchestrator: Orchestrator, deployment: Deployment
) -> None:
    services.up = set()
    _deploy(deployment, "v1")
    assert repository.here == "v1"
    assert [line for line in services.did if line.split()[1:]] == [] and orchestrator.loaded == []
    assert services.up == set()


@pytest.mark.usefixtures("loads")
def test_services_come_and_go_with_the_version_that_has_them(
    repository: Repository, services: Services, deployment: Deployment
) -> None:
    services.versions[repository.git("rev-parse", "v2")] = {"web", "worker", "database"}
    repository.write(".phlo/docker-compose.yml", "services: {}\n")
    services.versions[repository.version("v3")] = {"web", "worker", "search"}
    repository.git("checkout", "--quiet", "v2")

    _deploy(deployment, "v3")
    assert services.up == {"web", "worker", "search"}
    _back(deployment)
    assert services.up == {"web", "worker", "database"}


@pytest.mark.usefixtures("loads")
def test_what_a_deploy_would_lose_or_cannot_do_is_refused(
    repository: Repository, deployment: Deployment, tmp_path: Path
) -> None:
    repository.write("domains/new.py", "")
    with pytest.raises(DeployError, match=r"uncommitted changes(.|\n)*domains/new.py"):
        engine.plan_deploy(deployment, "v1")
    (repository.root / "domains/new.py").unlink()
    for version in ("v9", "--force"):
        with pytest.raises(DeployError, match="There is no version"):
            engine.plan_deploy(deployment, version)

    inside = tmp_path / "domains"
    with pytest.raises(DeployError, match="inside the git repository"):
        engine.plan_deploy(Deployment(inside, deployment.services, deployment.orchestrator), "v1")
    plan = engine.plan_deploy(deployment, "v1")
    assert plan is not None
    with only_deploy(repository.root) as alone:
        assert alone
        with pytest.raises(DeployError, match="Another deploy is under way"):
            engine.plan_deploy(deployment, "v1")
        with pytest.raises(DeployError, match="Another deploy is under way"):
            engine.put_live(deployment, plan)


def test_a_version_of_another_orchestrator_or_phlo_is_refused(
    repository: Repository, deployment: Deployment
) -> None:
    with pytest.raises(DeployError, match="runs its jobs with dagster and this project with fake"):
        engine.plan_deploy(deployment, "v1")

    lock = '[[package]]\nname = "phlo"\nversion = "{}"\n'
    repository.write("uv.lock", lock.format("1.0"))
    repository.version("v3")
    repository.write("uv.lock", lock.format("1.1"))
    repository.version("v4")
    with pytest.raises(DeployError, match=r"v3 uses phlo 1.0 and this project runs 1.1"):
        engine.plan_deploy(deployment, "v3")


@pytest.mark.usefixtures("loads")
def test_without_containers_a_deploy_may_change_the_release_but_not_go_back_to_it(
    repository: Repository, deployment: Deployment, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("phlo.config.project.runs_without_containers", lambda _root: True)
    lock = '[[package]]\nname = "phlo"\nversion = "{}"\n'
    for tag, release in (("v3", "1.0"), ("v4", "1.1")):
        repository.write("uv.lock", lock.format(release))
        repository.version(tag)
    repository.git("checkout", "--quiet", "v3")
    monkeypatch.setattr(engine, "_wanted_packages", lambda _root, _commit: ())
    plan = engine.plan_deploy(deployment, "v4")
    assert plan is not None and plan.release == ("phlo", "1.0", "1.1")
    assert plan.to_dict()["changes_phlo"] == {"package": "phlo", "from": "1.0", "to": "1.1"}
    engine.put_live(deployment, plan)
    with pytest.raises(DeployError, match="may not read what the newer one wrote"):
        engine.plan_back(deployment)


def test_the_first_version_is_recorded_as_live(repository: Repository) -> None:
    live = engine.record_first(repository.root, by="ana")
    versions = engine.read_versions(repository.root)
    assert versions.live == live and (live.name, live.by) == ("v2", "ana")
    assert versions.before == [] and engine.version_before(repository.root, versions) is None


@pytest.mark.usefixtures("loads")
def test_only_a_change_of_dependencies_installs_packages(
    repository: Repository, deployment: Deployment
) -> None:
    text = (repository.root / "pyproject.toml").read_text(encoding="utf-8")
    repository.write("pyproject.toml", text + "[tool.ruff]\nline-length = 90\n")
    repository.version("v3")
    repository.write("pyproject.toml", text.replace("[]", '["httpx"]'))
    repository.version("v4")
    repository.git("checkout", "--quiet", "v2")
    plans = [engine.plan_deploy(deployment, version) for version in ("v3", "v4")]
    assert [plan.packages for plan in plans if plan] == [False, True]


@pytest.mark.usefixtures("loads")
def test_a_folder_git_already_changed_is_put_live_too(
    repository: Repository, services: Services, deployment: Deployment
) -> None:
    repository.git("checkout", "--quiet", "v1")
    _deploy(deployment, "v2")
    repository.git("checkout", "--quiet", "v1")
    _deploy(deployment, "v1")
    versions = engine.read_versions(repository.root)
    assert versions.live is not None and versions.live.name == "v1"
    assert versions.before[-1].name == "v2"
    assert engine.plan_deploy(deployment, "v1") is None


def test_the_hold_of_a_killed_deploy_is_dropped(
    repository: Repository, services: Services, orchestrator: Orchestrator, deployment: Deployment
) -> None:
    place_hold(repository.root, "v1")
    services.up -= {"worker"}
    assert engine.drop_stale_hold(deployment)
    assert current_hold(repository.root) is None and "worker" in services.up
    assert not engine.drop_stale_hold(deployment)


def test_commands_and_deploys_wait_for_each_other(repository: Repository) -> None:
    root = repository.root
    with starting_runs(root, "phlo run orders"):
        assert running_commands(root) == ["phlo run orders"]
        with starting_runs(root, "phlo backfill"):  # Part of the first, so not one more.
            assert len(running_commands(root)) == 1
    assert running_commands(root) == []
    place_hold(root, "v1")
    with (
        only_deploy(root),
        pytest.raises(DeployUnderWay, match="is being put live"),
        starting_runs(root, "phlo run orders"),
    ):
        pass


def test_tables_written_since_a_version_went_live(
    repository: Repository, monkeypatch: pytest.MonkeyPatch
) -> None:
    from phlo.runs import journal

    runs = [
        journal.RunSummary(run_id=run, started_at=at, assets=assets)
        for run, at, assets in (
            ("1", "2026-12-23T08:00:00Z", ["orders"]),
            ("2", "2026-12-23T10:00:00Z", ["orders", "daily"]),
            ("3", "2026-12-23T11:00:00Z", ["orders"]),
        )
    ]
    monkeypatch.setattr(journal, "journal_root", lambda _root: repository.root)
    monkeypatch.setattr(journal, "list_runs", lambda _root, **_options: runs)
    written = engine.written_since(repository.root, "2026-12-23T09:00:00+00:00")
    assert [(item.asset, item.runs) for item in written] == [("daily", 1), ("orders", 2)]
    assert written[1].last_at == "2026-12-23T11:00:00Z"


def test_status_names_the_version_that_going_back_returns_to(
    repository: Repository, services: Services, deployment: Deployment
) -> None:
    live = engine.LiveVersion(repository.git("rev-parse", "v1"), "v1", "", None)
    versions = engine.Versions(live=live, before=[], log=[])
    target = engine.version_before(repository.root, versions)
    assert target is not None and target.name == "v1"


def test_a_copy_finds_the_packages_beside_the_project(tmp_path: Path) -> None:
    lock = tmp_path / "copy" / "uv.lock"
    lock.parent.mkdir()
    lock.write_text(
        'source = { editable = "../shared" }\nsource = { directory = "vendor/x" }\n', "utf-8"
    )
    engine._point_at_neighbours(tmp_path / "shop", lock)
    assert lock.read_text("utf-8") == (
        f'source = {{ editable = "{(tmp_path / "shared").as_posix()}" }}\n'
        'source = { directory = "vendor/x" }\n'
    )


ROLES = "access/roles.yaml"


def _with_roles(repository: Repository) -> None:
    repository.write(ROLES, "ana: admin\n")
    repository.version("v3", domains__orders="THREE = 3\n")
    repository.version("v4", domains__orders="FOUR = 4\n")
    repository.write(ROLES, "ana: admin\n")
    repository.write("access/policies.yaml", "p: 1\n")
    repository.version("v5", domains__orders="FIVE = 5\n")
    repository.write(ROLES, "ana: admin\nbob: viewer\n")
    repository.version("v6", domains__orders="SIX = 6\n")
    repository.git("checkout", "--quiet", "--detach", "v3")


@pytest.mark.usefixtures("loads")
def test_roles_that_people_were_given_stay_when_another_version_goes_live(
    repository: Repository, orchestrator: Orchestrator, deployment: Deployment
) -> None:
    _with_roles(repository)
    roles = repository.root / ROLES
    given = "ana: admin\nzoë: viewer\n"
    repository.write(ROLES, given)
    _deploy(deployment, "v4")
    assert repository.here == "v4" and roles.read_text("utf-8") == given
    # Also when the version fails after the folder has changed, or adds the other file.
    orchestrator.broken = {"v5"}
    with pytest.raises(DeployError, match="v4 is live again"):
        _deploy(deployment, "v5")
    assert repository.here == "v4" and roles.read_text("utf-8") == given
    assert not (repository.root / "access/policies.yaml").exists()
    orchestrator.broken = set()
    _deploy(deployment, "v5")
    assert repository.here == "v5" and roles.read_text("utf-8") == given
    assert (repository.root / "access/policies.yaml").read_text("utf-8") == "p: 1\n"
    assert not (repository.root / ".phlo/deploy/roles-kept.json").exists()


@pytest.mark.usefixtures("loads")
def test_a_version_with_other_roles_waits_for_a_person(
    repository: Repository, deployment: Deployment
) -> None:
    _with_roles(repository)
    roles = repository.root / ROLES
    # The same as the version has: nothing is lost.
    repository.write(ROLES, "ana: admin\nbob: viewer\n")
    _deploy(deployment, "v6")
    assert repository.git("status", "--porcelain") == ""

    repository.write(ROLES, "ana: admin\nzoe: viewer\n")
    with pytest.raises(DeployError, match=r"access/roles.yaml changed .* v3 too"):
        engine.plan_deploy(deployment, "v3")
    deployment.replace_roles = True
    _deploy(deployment, "v3")
    assert roles.read_text("utf-8") == "ana: admin\n"
    # Anything else that is not in git is still refused.
    repository.write("access/notes.txt", "x")
    with pytest.raises(DeployError, match="uncommitted changes"):
        engine.plan_deploy(deployment, "v4")
