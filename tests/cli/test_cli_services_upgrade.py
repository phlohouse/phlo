"""Generated-stack upgrades preserve project state and require exact review."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from copy import deepcopy
from pathlib import Path
from types import SimpleNamespace

import pytest
import yaml
from click.testing import CliRunner

from phlo.cli.commands.services import upgrade as upgrade_module
from phlo.cli.commands.services.init import init_cmd
from phlo.cli.commands.services.upgrade import build_plan, upgrade_cmd
from phlo.infrastructure import container_backend as container_backend_module
from phlo.infrastructure.container_backend import PodmanBackend
from phlo.operations.generated_stack import (
    BASELINE,
    REWRITES,
    GeneratedStackPlan,
    digest,
    generation_baseline,
    rewrite_record,
)
from phlo.plugins.discovery.services import ServiceDefinition, ServiceDiscovery

pytestmark = pytest.mark.usefixtures("installed_once")


@pytest.fixture(autouse=True)
def _compose_validation(request, monkeypatch):
    # These disposable projects use generated credentials, not inherited CI
    # passwords. An empty shell value overrides even a populated Compose env file.
    for name in ("POSTGRES_PASSWORD", "MINIO_ROOT_PASSWORD", "SUPERSET_ADMIN_PASSWORD"):
        monkeypatch.delenv(name, raising=False)
    # Portable planner contracts do not claim real Compose acceptance.
    # reason: `compose_says` stands in for Docker so that the real validation runs.
    if "compose_says" not in request.fixturenames and not request.node.get_closest_marker(
        "integration"
    ):
        monkeypatch.setattr(upgrade_module, "_validate_compose", lambda *args, **kwargs: None)


def _init(tmp_path: Path, monkeypatch, *options: str, release: str = "") -> Path:
    """Give ``tmp_path`` its own copy of a project that init generates once per worker.

    ``release`` keeps apart projects generated while a test stands in for an older Phlo.
    """
    # pytest makes every test's folder under one base folder per worker.
    generated = tmp_path.parent / f"generated{release}{''.join(options)}" / "project"
    if not generated.exists():
        generated.mkdir(parents=True)
        monkeypatch.chdir(generated)
        # Real installed provider discovery and templates, not fake service files.
        result = CliRunner().invoke(init_cmd, ["--no-dev", *options])
        if result.exit_code != 0:
            shutil.rmtree(generated)  # Or the next tests would copy half a project.
        assert result.exit_code == 0, result.output
    shutil.copytree(generated, tmp_path, dirs_exist_ok=True)
    monkeypatch.chdir(tmp_path)
    return tmp_path


def _init_before_local_sign_in(tmp_path: Path, monkeypatch) -> None:
    """An API stack as generated before init set up the local sign-in by itself."""
    monkeypatch.setattr(
        "phlo.cli.commands.services.init._wants_local_observatory", lambda *_args: False
    )
    _init(tmp_path, monkeypatch, "--profile", "api", release="-before-sign-in")


def _review(root: Path, *flags: str) -> GeneratedStackPlan:
    result = CliRunner().invoke(
        upgrade_cmd, ["--dry-run", "--output", str(root / "review.json"), *flags]
    )
    assert result.exit_code == 0, result.output
    return GeneratedStackPlan.model_validate_json((root / "review.json").read_text())


def _apply(root: Path, plan: GeneratedStackPlan, *flags: str):
    return CliRunner().invoke(
        upgrade_cmd, ["--apply", str(root / "review.json"), "--confirm", plan.token(), *flags]
    )


def test_reviewed_plan_is_stable_between_cli_processes(tmp_path, monkeypatch):
    """--apply runs in another process, so set and hash order must not reach the token."""
    root = _init(tmp_path, monkeypatch)
    # Real processes are the only way to vary the hash seed; they run side by side.
    processes = [
        subprocess.Popen(
            [
                sys.executable,
                "-c",
                "from phlo.cli.commands.services.upgrade import upgrade_cmd; upgrade_cmd()",
                "--dry-run",
                "--output",
                str(root / f"review-{seed}.json"),
            ],
            cwd=root,
            env={**os.environ, "PYTHONHASHSEED": seed},
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        for seed in ("1", "2", "3")
    ]
    for process in processes:
        stdout, stderr = process.communicate(timeout=120)
        assert process.returncode == 0, stderr
        assert "Plan token:" in stdout
        assert "Go through with it: phlo services upgrade --apply" in stdout
    plans = {(root / f"review-{seed}.json").read_bytes() for seed in ("1", "2", "3")}
    assert len(plans) == 1


@pytest.mark.parametrize("encrypted", [False, True])
def test_upgrade_preserves_secrets_custom_files_and_volumes(tmp_path, monkeypatch, encrypted):
    root = _init(tmp_path, monkeypatch, *(["--encrypt-secrets"] if encrypted else []))
    # The upgrade must leave the secrets alone, encrypted or not.
    secrets = root / (".phlo/secrets.sops.env" if encrypted else ".phlo/secrets/.env")
    original_secrets = secrets.read_bytes()
    unrelated = root / ".phlo/trino/catalog/custom.properties"
    unrelated.parent.mkdir(parents=True, exist_ok=True)
    unrelated.write_text("connector.name=memory\n")
    data = root / ".phlo/volumes/existing-object"
    data.write_bytes(b"retained object data")
    before = {p: p.read_bytes() for p in root.rglob("*") if p.is_file()}
    plan = _review(root)
    assert plan.distributions["phlo"]
    assert not plan.migrations
    assert all(p.read_bytes() == content for p, content in before.items())
    unconfirmed = CliRunner().invoke(
        upgrade_cmd, ["--apply", str(root / "review.json"), "--confirm", "0" * 64]
    )
    assert unconfirmed.exit_code != 0 and "--confirm must match" in unconfirmed.output
    assert not (root / ".phlo/upgrade-backups").exists()
    result = _apply(root, plan)
    assert result.exit_code == 0, result.output
    assert secrets.read_bytes() == original_secrets
    assert unrelated.read_text() == "connector.name=memory\n"
    assert data.read_bytes() == b"retained object data"
    backup = root / ".phlo/upgrade-backups" / plan.token()
    assert (backup / "receipt.json").is_file()
    if os.name == "posix":
        assert all(p.stat().st_mode & 0o777 == 0o600 for p in backup.rglob("*") if p.is_file())
    assert not (root / ".phlo/upgrade.lock").exists()  # Or the next upgrade would be refused.
    repeat = _apply(root, plan)
    assert repeat.exit_code == 0, repeat.output
    # Applied before, but the stack is no longer what was reviewed.
    generated = root / ".phlo/trino/jvm.config"
    reviewed = generated.read_text()
    generated.write_text(reviewed + "# edited since\n")
    edited = _apply(root, plan)
    assert edited.exit_code != 0 and "changed inputs or outputs" in edited.output
    generated.write_text(reviewed)
    from phlo.config.project_secrets import update_project_secrets

    update_project_secrets(root / ".phlo", {"AFTER_REVIEW": "changed"})
    assert _apply(root, plan).exit_code != 0


def test_upgrade_refuses_direct_edits_and_stale_review(tmp_path, monkeypatch):
    root = _init(tmp_path, monkeypatch)
    target = root / ".phlo/docker-compose.yml"
    content = yaml.safe_load(target.read_text())
    content["services"]["trino"]["environment"]["LOCAL_CUSTOMIZATION"] = "retain-me"
    target.write_text(yaml.safe_dump(content))
    plan = _review(root)
    assert next(c for c in plan.files if c.path == ".phlo/docker-compose.yml").state == "conflict"
    result = _apply(root, plan)
    assert result.exit_code != 0 and "conflicts" in result.output
    assert (
        yaml.safe_load(target.read_text())["services"]["trino"]["environment"][
            "LOCAL_CUSTOMIZATION"
        ]
        == "retain-me"
    )
    (root / "phlo.yaml").write_text((root / "phlo.yaml").read_text() + "\n# changed after review\n")
    result = _apply(root, plan)
    assert result.exit_code != 0 and "stale" in result.output
    assert not (root / ".phlo/upgrade-backups").exists()


@pytest.mark.parametrize("name", [".phlo/docker-compose.yml", ".phlo/trino/jvm.config"])
def test_an_edit_made_while_an_upgrade_is_checked_is_not_overwritten(tmp_path, monkeypatch, name):
    root = _init(tmp_path, monkeypatch)
    plan = _review(root)
    target = root / name
    edited = target.read_text() + "# written by someone else\n"
    # Compose takes seconds to check the candidate, after the plan was compared.
    monkeypatch.setattr(
        upgrade_module, "_validate_compose", lambda *_args, **_kwargs: target.write_text(edited)
    )
    result = _apply(root, plan)
    assert result.exit_code != 0 and "Upgrade failed" in result.output
    assert target.read_text() == edited
    assert not (root / ".phlo/upgrade-backups" / plan.token()).exists()


def test_upgrade_delegates_minio_storage_migration(tmp_path, monkeypatch):
    root = _init(tmp_path, monkeypatch)
    target = root / ".phlo/docker-compose.yml"
    content = yaml.safe_load(target.read_text())
    content["services"]["minio"]["image"] = "previous/minio:old"
    content["services"]["minio"]["command"] = ["server", "/bitnami/minio/data"]
    content["services"]["minio"]["volumes"] = ["minio_data:/bitnami/minio/data"]
    target.write_text(yaml.safe_dump(content))
    (root / ".phlo" / BASELINE).write_text(generation_baseline(root, [".phlo/docker-compose.yml"]))
    plan = _review(root)
    assert any("phlo minio migrate-image" in migration for migration in plan.migrations)
    result = _apply(root, plan)
    assert result.exit_code != 0 and "provider migrations" in result.output
    assert target.read_text() == yaml.safe_dump(content)


@pytest.mark.parametrize("baseline", ["recorded", "previous-generated"])
def test_recorded_provider_rewrite_keeps_compose_replaceable(tmp_path, monkeypatch, baseline):
    """#1293: after `phlo minio migrate-image`, a replan replaces Compose instead of conflicting."""
    root = _init(tmp_path, monkeypatch)
    target = root / ".phlo/docker-compose.yml"
    # Output generated by a previous release, with its older MinIO image.
    generated = yaml.safe_load(target.read_text())
    generated["services"]["minio"]["image"] = "ghcr.io/phlohouse/phlo-minio:0.0.1"
    target.write_text(yaml.safe_dump(generated, sort_keys=False))
    (root / ".phlo" / BASELINE).write_text(generation_baseline(root, [".phlo/docker-compose.yml"]))
    previous = None
    if baseline == "previous-generated":
        previous = tmp_path.parent / f"{tmp_path.name}-previous"
        shutil.copytree(root, previous)
        (root / ".phlo" / BASELINE).unlink()
    before = target.read_bytes()
    content = yaml.safe_load(before)
    content["services"]["minio"]["image"] = "ghcr.io/phlohouse/phlo-minio:0.0.2"
    target.write_text(yaml.safe_dump(content, sort_keys=False))
    assert _plan_state(root, previous) == "conflict"
    (root / ".phlo" / REWRITES).write_text(
        rewrite_record(
            root / ".phlo", ".phlo/docker-compose.yml", before, target.read_bytes(), "test"
        )
    )
    assert _plan_state(root, previous) == "replace"
    # A later local edit is still the operator's, not the provider's.
    target.write_text(target.read_text() + "# local edit\n")
    assert _plan_state(root, previous) == "conflict"


def _plan_state(root: Path, previous: Path | None) -> str:
    plan, _ = build_plan(root, previous, False)
    return next(c for c in plan.files if c.path == ".phlo/docker-compose.yml").state


def test_apply_folds_recorded_rewrites_into_the_new_baseline(tmp_path, monkeypatch):
    root = _init(tmp_path, monkeypatch)
    target = root / ".phlo/docker-compose.yml"
    before = target.read_bytes()
    target.write_text(target.read_text() + "# provider rewrite\n")
    (root / ".phlo" / REWRITES).write_text(
        rewrite_record(
            root / ".phlo", ".phlo/docker-compose.yml", before, target.read_bytes(), "test"
        )
    )
    plan = _review(root)
    result = _apply(root, plan)
    assert result.exit_code == 0, result.output
    assert not (root / ".phlo" / REWRITES).exists()
    recorded = json.loads((root / ".phlo" / BASELINE).read_text())["files"]
    assert recorded[".phlo/docker-compose.yml"] == digest(target.read_bytes())


@pytest.mark.parametrize(
    "relative", [".phlo/docker-compose.yml", ".phlo/secrets/.env", ".phlo/secrets.sops.env"]
)
def test_upgrade_refuses_symlinked_inputs(tmp_path, monkeypatch, relative):
    options = ["--encrypt-secrets"] if relative.endswith(".sops.env") else []
    root = _init(tmp_path, monkeypatch, *options)
    target = root / relative
    outside = root / "outside"
    outside.write_bytes(target.read_bytes())
    target.unlink()
    target.symlink_to(outside)
    with pytest.raises(ValueError, match="symlink"):
        build_plan(root, None, False)


def test_legacy_stack_without_baseline_conflicts_instead_of_adopting(tmp_path, monkeypatch):
    root = _init(tmp_path, monkeypatch)
    (root / ".phlo" / BASELINE).unlink()
    plan = _review(root)
    assert any(change.state == "conflict" for change in plan.files)
    assert _apply(root, plan).exit_code != 0
    assert json.loads((root / "review.json").read_text())["project"] == str(root)


def test_template_upgrade_keeps_declared_overrides_and_introduces_companion(tmp_path, monkeypatch):
    root = _init(tmp_path, monkeypatch)
    (root / "custom-jvm.config").write_text("-Xmx768M\n-Dcustom=true\n")
    (root / "custom-dagster.yaml").write_text("telemetry:\n  enabled: false\n")
    for name in ("custom-jvm.config", ".phlo/trino/jvm.config"):
        (root / name).chmod(0o644)
    config = yaml.safe_load((root / "phlo.yaml").read_text())
    config["infrastructure"] = {
        "services": {
            "trino": {
                "files": {"trino/jvm.config": {"source": "custom-jvm.config", "mode": "replace"}}
            },
            "dagster": {
                "files": {
                    "dagster/dagster.yaml": {"source": "custom-dagster.yaml", "mode": "merge"}
                }
            },
        }
    }
    (root / "phlo.yaml").write_text(yaml.safe_dump(config))
    discovery = ServiceDiscovery()
    definitions = deepcopy(discovery.discover())
    definitions["dagster"].image = "ghcr.io/phlohouse/phlo-dagster:next"
    definitions["release-setup"] = ServiceDefinition(
        name="release-setup",
        description="Synthetic newly introduced companion",
        category="core",
        depends_on=["dagster"],
        image="example/setup:1",
        compose={"restart": "no"},
    )
    monkeypatch.setattr(discovery, "discover", lambda: definitions)
    monkeypatch.setattr(discovery, "get_service", lambda name: definitions.get(name))
    monkeypatch.setattr(upgrade_module, "ServiceDiscovery", lambda: discovery)
    plan = _review(root)
    assert "release-setup" in plan.new_companions
    assert plan.restart_order.index("dagster") < plan.restart_order.index("release-setup")
    result = _apply(root, plan)
    assert result.exit_code == 0, result.output
    assert (root / ".phlo/trino/jvm.config").read_text() == "-Xmx768M\n-Dcustom=true\n"
    # Trino reads it as another user, inside its container.
    assert (root / ".phlo/trino/jvm.config").stat().st_mode & 0o777 == 0o644
    assert (
        yaml.safe_load((root / ".phlo/dagster/dagster.yaml").read_text())["telemetry"]["enabled"]
        is False
    )
    assert yaml.safe_load((root / ".phlo/docker-compose.yml").read_text())["services"]["dagster"][
        "image"
    ].endswith(":next")


def _project_files(root: Path) -> dict[str, tuple[bytes, int]]:
    """Every file of the project with its mode, without the upgrade's own records."""
    records = (".phlo/upgrade-backups/", ".phlo/upgrade.lock/", ".phlo/audit/")
    return {
        name: (path.read_bytes(), path.stat().st_mode & 0o777)
        for path in root.rglob("*")
        if path.is_file()
        and (name := path.relative_to(root).as_posix()) != "review.json"
        and not name.startswith(records)
    }


def test_failed_file_replacement_restores_originals(tmp_path, monkeypatch):
    """A failure after the last file was written puts back content, modes and absences."""
    _init_before_local_sign_in(tmp_path, monkeypatch)
    (tmp_path / "phlo.yaml").chmod(0o640)
    plan = _review(tmp_path)
    assert {change.state for change in plan.files} >= {"create", "replace"}
    before = _project_files(tmp_path)
    write = upgrade_module.write_sensitive_file
    failed = False

    def fail_receipt(path, content, **kwargs):
        nonlocal failed
        if Path(path).name == "receipt.json" and not failed:
            failed = True
            raise OSError("synthetic disk failure")
        write(path, content, **kwargs)

    monkeypatch.setattr(upgrade_module, "write_sensitive_file", fail_receipt)
    result = _apply(tmp_path, plan)
    assert result.exit_code != 0 and "Upgrade failed (OSError)" in result.output
    assert _project_files(tmp_path) == before
    backup = tmp_path / ".phlo/upgrade-backups" / plan.token()
    for change in plan.files:
        if change.state == "replace":
            assert (backup / change.path).read_bytes() == before[change.path][0]
    assert not (backup / "receipt.json").exists()
    assert (tmp_path / ".phlo/upgrade.lock").is_dir()


@pytest.fixture
def compose_says(monkeypatch):
    """Answer `docker compose config` with a chosen exit code and API/UI bindings."""
    answer = {"returncode": 0, "service": {}}

    def run(command, **_kwargs):
        services = dict.fromkeys(("phlo-api", "observatory"), answer["service"])
        return subprocess.CompletedProcess(
            command,
            answer["returncode"],
            json.dumps({"services": services}).encode(),
            b"expanded password: never-print-this",
        )

    monkeypatch.setattr(upgrade_module, "select_project_container_backend", PodmanBackend)
    monkeypatch.setattr(upgrade_module, "subprocess", SimpleNamespace(run=run))
    # Building the Compose command exports these; note their absence so that it is restored.
    for name in ("PHLO_PROJECT_SECRETS", "PHLO_SECRETS_REVISION"):
        monkeypatch.setenv(name, "")
        monkeypatch.delenv(name)
    return answer


@pytest.mark.parametrize(
    ("returncode", "service", "refusal"),
    [
        (1, {}, "Candidate Compose validation failed"),
        (0, {"ports": [{"host_ip": "0.0.0.0"}]}, "requires loopback API/UI bindings"),
        (0, {"ports": [{"published": "3000"}]}, "requires loopback API/UI bindings"),
        (0, {"network_mode": "host"}, "requires loopback API/UI bindings"),
        (0, {"ports": [{"host_ip": "127.0.0.1"}]}, None),
    ],
)
def test_apply_turns_on_sign_in_only_for_a_stack_compose_accepts(
    tmp_path, monkeypatch, compose_says, returncode, service, refusal
):
    """A refused stack is left as it was: the development sign-in must not reach the network."""
    _init_before_local_sign_in(tmp_path, monkeypatch)
    plan = _review(tmp_path)
    compose_says.update(returncode=returncode, service=service)
    before = _project_files(tmp_path)

    result = _apply(tmp_path, plan)

    assert "never-print-this" not in result.output
    if refusal:
        assert result.exit_code != 0 and refusal in result.output
        assert _project_files(tmp_path) == before
    else:
        assert result.exit_code == 0, result.output
        config = yaml.safe_load((tmp_path / "phlo.yaml").read_text())
        assert config["authentication"]["provider"] == "static"


def test_invalid_private_plan_does_not_print_embedded_credentials(tmp_path, monkeypatch):
    root = _init(tmp_path, monkeypatch)
    plan = _review(root)
    document = plan.model_dump(mode="json")
    document["candidate_files"] = {"bad": {"private-password": "never-print-this"}}
    (root / "review.json").write_text(json.dumps(document))
    result = _apply(root, plan)
    assert result.exit_code != 0 and "Invalid upgrade plan" in result.output
    assert "never-print-this" not in result.output


@pytest.mark.parametrize("shared", [False, pytest.param(True, marks=pytest.mark.integration)])
def test_legacy_development_activation_is_reviewed_idempotent_and_preserves_custom_auth(
    tmp_path, monkeypatch, shared
):
    _init_before_local_sign_in(tmp_path, monkeypatch)
    runner = CliRunner()
    config_file = tmp_path / "phlo.yaml"
    config = yaml.safe_load(config_file.read_text())
    config["environments"] = {
        "training": {"dagster_location": "actual_location", "nessie_ref": "main"}
    }
    config["default_environment"] = "training"
    config_file.write_text(yaml.safe_dump(config))
    if shared:
        (tmp_path / ".phlo/overrides/compose.yaml").write_text(
            "services:\n  phlo-api:\n    network_mode: host\n"
        )
    before = {
        p: p.read_bytes()
        for p in tmp_path.rglob("*")
        if p.is_file() and p.parent.name != "audit"  # It also keeps what was refused.
    }
    options = ["--observatory-dev", "--auth", "--output", str(tmp_path / "review.json")]
    result = runner.invoke(upgrade_cmd, [*options, "--dry-run"])
    assert result.exit_code == 0, result.output
    assert all(p.read_bytes() == content for p, content in before.items())
    plan = GeneratedStackPlan.model_validate_json((tmp_path / "review.json").read_text())
    assert next(change for change in plan.files if change.path == "phlo.yaml").state == "replace"
    for _ in range(2):
        result = runner.invoke(
            upgrade_cmd,
            [
                "--observatory-dev",
                "--auth",
                "--apply",
                str(tmp_path / "review.json"),
                "--confirm",
                plan.token(),
            ],
        )
        if shared:
            assert result.exit_code != 0 and "loopback" in result.output
            assert "--publish-all-interfaces" in result.output
            assert all(p.read_bytes() == content for p, content in before.items())
            # The explicit opt-out proceeds with a warning instead of refusing.
            result = runner.invoke(
                upgrade_cmd,
                [
                    "--observatory-dev",
                    "--auth",
                    "--publish-all-interfaces",
                    "--apply",
                    str(tmp_path / "review.json"),
                    "--confirm",
                    plan.token(),
                ],
            )
            assert result.exit_code == 0, result.output
            assert "non-loopback" in result.output
            return
        assert result.exit_code == 0, result.output
    active = yaml.safe_load(config_file.read_text())
    assert active["environments"] == config["environments"]
    assert active["authentication"] == {"provider": "jwt"}
    policy = tmp_path / "access/policies.yaml"
    policy.write_text(policy.read_text() + "\n# reviewed separately\n")
    result = runner.invoke(upgrade_cmd, ["--observatory-dev", "--dry-run"])
    assert result.exit_code != 0 and "manual review" in result.output
    assert policy.read_text().endswith("# reviewed separately\n")


def _stage(root: Path) -> None:
    config_file = root / "phlo.yaml"
    config = yaml.safe_load(config_file.read_text()) or {}
    config.pop("authentication", None)
    config.setdefault("env", {})["PHLO_ENVIRONMENT"] = "staging"
    config_file.write_text(yaml.safe_dump(config))


def test_upgrade_automatic_sign_in_still_skips_a_non_development_environment(tmp_path, monkeypatch):
    root = _init(tmp_path, monkeypatch)
    _stage(root)
    result = CliRunner().invoke(upgrade_cmd, ["--dry-run"])
    assert result.exit_code == 0, result.output
    assert "Warning" not in result.output
    assert "authentication" not in yaml.safe_load((root / "phlo.yaml").read_text())


def test_upgrade_observatory_dev_in_a_non_development_environment_warns_and_proceeds(
    tmp_path, monkeypatch
):
    monkeypatch.setattr(
        "phlo.cli.commands.services.init._wants_local_observatory", lambda *_args: False
    )
    root = _init(tmp_path, monkeypatch, release="-before-sign-in")
    _stage(root)
    result = CliRunner().invoke(upgrade_cmd, ["--observatory-dev", "--dry-run"])
    assert result.exit_code == 0, result.output
    assert "--observatory-dev in environment 'staging'" in result.output


@pytest.mark.integration
def test_upgrade_validates_resolved_personal_layers_before_mutation(tmp_path, monkeypatch):
    root = _init(tmp_path, monkeypatch)
    overlay = root / ".phlo/overrides/compose.yaml"
    overlay.parent.mkdir(exist_ok=True)
    overlay.write_text("services:\n  trino:\n    depends_on: [not-installed]\n")
    before = (root / ".phlo/docker-compose.yml").read_bytes()
    plan = _review(root)
    result = _apply(root, plan)
    assert result.exit_code != 0 and "Compose validation failed" in result.output
    assert (root / ".phlo/docker-compose.yml").read_bytes() == before
    assert not (root / ".phlo/upgrade-backups").exists()
    assert not (root / ".phlo/upgrade.lock").exists()


@pytest.mark.skipif(sys.platform != "linux", reason="Linux API host identity boundary")
def test_unwritable_api_bind_requires_review_without_changing_custom_data(tmp_path, monkeypatch):
    # The ownership repair applies to rootful Docker, where the host UID is used as-is.
    monkeypatch.setattr(
        container_backend_module,
        "container_host_identity",
        lambda backend_name: (os.getuid(), os.getgid()),
    )
    monkeypatch.chdir(tmp_path)
    assert CliRunner().invoke(init_cmd, ["--no-dev", "--profile", "api"]).exit_code == 0
    audit = tmp_path / ".phlo/audit"
    retained = audit / "retained.jsonl"
    retained.write_text('{"retained":true}\n')
    audit.chmod(0o500)
    try:
        plan = _review(tmp_path)
        assert any("--repair-empty-api-binds" in migration for migration in plan.migrations)
        assert _apply(tmp_path, plan).exit_code != 0
        document = yaml.safe_load((tmp_path / ".phlo/docker-compose.yml").read_text())
        document["services"]["phlo-api"]["user"] = f"{os.getuid()}:{os.getgid()}"
        monkeypatch.setattr(upgrade_module, "_validate_compose", lambda *args, **kwargs: document)
        result = CliRunner().invoke(upgrade_cmd, ["--repair-empty-api-binds", "--dry-run"])
        assert result.exit_code != 0 and "retain custom data" in result.output
        assert retained.read_text() == '{"retained":true}\n'
        assert audit.stat().st_mode & 0o777 == 0o500
        assert not (tmp_path / ".phlo/upgrade-backups").exists()
        monkeypatch.setattr(upgrade_module, "select_project_container_backend", PodmanBackend)
        result = CliRunner().invoke(upgrade_cmd, ["--repair-empty-api-binds", "--dry-run"])
        assert result.exit_code != 0 and "requires the Docker backend" in result.output
    finally:
        audit.chmod(0o700)


@pytest.mark.integration
@pytest.mark.skipif(sys.platform != "linux" or os.getuid() == 0, reason="Non-root Linux operator")
def test_reviewed_empty_api_bind_repair_and_failure_recovery(tmp_path, monkeypatch):
    """Real Docker ownership changes; not an installed-candidate qualification."""
    monkeypatch.chdir(tmp_path)
    runner = CliRunner()
    assert runner.invoke(init_cmd, ["--no-dev", "--profile", "api"]).exit_code == 0
    image = (
        "python:3.12-alpine@sha256:1b668429b3511ab407d8e00648891631b0b1a4d7e15e3ca70f38ab5b91ad4ab4"
    )
    (tmp_path / ".phlo/compose.local.yaml").write_text(
        yaml.safe_dump({"services": {"phlo-api": {"image": image}}})
    )
    subprocess.run(
        [
            "docker",
            "run",
            "--rm",
            "--network=none",
            "--user=0:0",
            "--entrypoint=python",
            "--mount",
            f"type=bind,source={tmp_path / '.phlo'},target=/state",
            image,
            "-c",
            # Docker makes an empty directory; init has since logged itself in this one.
            "import os; [os.remove(e.path) for e in os.scandir('/state/audit')]; "
            "os.chown('/state/audit',0,0); os.chmod('/state/audit',0o755)",
        ],
        capture_output=True,
        check=True,
    )
    audit = tmp_path / ".phlo/audit"
    identity = (audit.stat().st_dev, audit.stat().st_ino)
    default = _review(tmp_path)
    assert any("ownership review" in migration for migration in default.migrations)
    options = ["--repair-empty-api-binds"]
    result = runner.invoke(upgrade_cmd, [*options, "--dry-run", "--output", "repair.json"])
    assert result.exit_code == 0, result.output
    plan = GeneratedStackPlan.model_validate_json((tmp_path / "repair.json").read_text())
    assert [change.name for change in plan.api_runtime_ownership] == ["audit"]
    assert audit.stat().st_uid == 0
    command = [*options, "--apply", "repair.json", "--confirm", plan.token()]
    write = upgrade_module.write_sensitive_file

    def fail_receipt(path, content, **kwargs):
        if Path(path).name == "receipt.json":
            raise OSError("synthetic disk failure")
        write(path, content, **kwargs)

    monkeypatch.setattr(upgrade_module, "write_sensitive_file", fail_receipt)
    result = runner.invoke(upgrade_cmd, command)
    assert result.exit_code != 0 and "Upgrade failed (OSError)" in result.output
    assert audit.stat().st_uid == 0 and (audit.stat().st_dev, audit.stat().st_ino) == identity
    backup = tmp_path / ".phlo/upgrade-backups" / plan.token()
    assert (backup / "plan.json").stat().st_mode & 0o777 == 0o600
    assert not (backup / "receipt.json").exists()
    # Recovery is explicit: verified original ownership, then clear only this
    # test's lock and failed backup, before creating a newly reviewed plan.
    shutil.rmtree(backup)
    (tmp_path / ".phlo/upgrade.lock").rmdir()
    monkeypatch.setattr(upgrade_module, "write_sensitive_file", write)
    result = runner.invoke(upgrade_cmd, command)
    assert result.exit_code == 0, result.output
    assert (audit.stat().st_uid, audit.stat().st_gid) == (os.getuid(), os.getgid())
    assert (audit.stat().st_dev, audit.stat().st_ino) == identity
    assert audit.stat().st_mode & 0o777 == 0o755
    (audit / "retained.jsonl").write_text("preserve after restart\n")
    assert runner.invoke(upgrade_cmd, command).exit_code == 0
    assert (audit / "retained.jsonl").read_text() == "preserve after restart\n"
    saved = audit.with_name("audit-retained")
    audit.rename(saved)
    audit.mkdir(mode=0o755)
    result = runner.invoke(upgrade_cmd, command)
    assert result.exit_code != 0 and "changed after review" in result.output
    shutil.rmtree(audit)  # The refused command is in its log.
    audit.symlink_to(saved)
    result = runner.invoke(upgrade_cmd, command)
    assert result.exit_code != 0 and "symlink" in result.output
    assert (saved / "retained.jsonl").read_text() == "preserve after restart\n"


def test_upgrade_sets_up_the_local_observatory_a_development_stack_lacks(tmp_path, monkeypatch):
    """Verify a stack from before automatic onboarding gets it, without sign-in, once."""
    _init_before_local_sign_in(tmp_path, monkeypatch)
    assert "authentication" not in yaml.safe_load((tmp_path / "phlo.yaml").read_text())
    plan = _review(tmp_path)
    assert next(change for change in plan.files if change.path == "phlo.yaml").state == "replace"
    for _ in range(2):
        result = _apply(tmp_path, plan)
        assert result.exit_code == 0, result.output
    config = yaml.safe_load((tmp_path / "phlo.yaml").read_text())
    assert config["authentication"]["provider"] == "static"
    assert not {"oauth2-proxy", "dex", "gateway"} & set(config["services"])
    assert all(change.state == "unchanged" for change in _review(tmp_path).files)


def test_upgrade_leaves_an_operators_own_sign_in_alone(tmp_path, monkeypatch):
    """Verify configured authentication is never replaced by the local sign-in."""
    _init_before_local_sign_in(tmp_path, monkeypatch)
    config_file = tmp_path / "phlo.yaml"
    config = yaml.safe_load(config_file.read_text())
    config["authentication"] = {"provider": "jwt"}
    config_file.write_text(yaml.safe_dump(config))
    plan = _review(tmp_path)
    assert all(change.path != "phlo.yaml" for change in plan.files)


@pytest.mark.parametrize("folder", ["access", ".phlo/authorization"])
def test_upgrade_leaves_hand_written_authorization_alone(tmp_path, monkeypatch, folder):
    """Verify existing roles stop the automatic sign-in instead of failing the upgrade."""
    _init_before_local_sign_in(tmp_path, monkeypatch)
    roles = tmp_path / folder / "roles.yaml"
    roles.parent.mkdir(parents=True, exist_ok=True)
    roles.write_text("roles:\n  analyst: {}\n")
    plan = _review(tmp_path)
    assert all(change.path != "phlo.yaml" for change in plan.files)
    assert roles.read_text() == "roles:\n  analyst: {}\n"


def test_retained_storage_entrypoint_still_loads_secret_env() -> None:
    """Upgrades keep a storage service's old entrypoint, but it must still run
    behind the credential loader or Nessie starts without its database password."""
    from phlo.plugins.compose.secret_env import wrap_entrypoint, wrapped_entrypoint_target

    image = "ghcr.io/projectnessie/nessie:1"
    desired = {
        "image": image,
        "entrypoint": wrap_entrypoint(["/opt/run-java.sh"]),
        "command": [],
        "healthcheck": {"test": ["CMD", "true"]},
    }
    candidate = {"services": {"nessie": deepcopy(desired)}}
    upgrade_module._retain_storage({"services": {"nessie": {"image": image}}}, candidate)
    nessie = candidate["services"]["nessie"]
    assert wrapped_entrypoint_target(nessie["entrypoint"]) == ["/opt/run-java.sh"]
    assert "command" not in nessie

    candidate = {"services": {"nessie": deepcopy(desired)}}
    old = {"services": {"nessie": {"image": image, "entrypoint": "/custom.sh --flag"}}}
    upgrade_module._retain_storage(old, candidate)
    entrypoint = candidate["services"]["nessie"]["entrypoint"]
    assert wrapped_entrypoint_target(entrypoint) == ["/custom.sh", "--flag"]

    # An entrypoint wrapped by an older loader is re-wrapped, not nested.
    stale = ["/bin/sh", "-c", "old loader", "phlo-secret-env", "/opt/run-java.sh"]
    candidate = {"services": {"nessie": deepcopy(desired)}}
    upgrade_module._retain_storage(
        {"services": {"nessie": {"image": image, "entrypoint": stale}}}, candidate
    )
    assert candidate["services"]["nessie"]["entrypoint"] == desired["entrypoint"]

    # Re-planning an applied upgrade renders byte-identical output.
    first = {"services": {"nessie": deepcopy(desired)}}
    upgrade_module._retain_storage({"services": {"nessie": {"image": image}}}, first)
    second = {"services": {"nessie": deepcopy(desired)}}
    upgrade_module._retain_storage(deepcopy(first), second)
    assert yaml.safe_dump(first, sort_keys=False) == yaml.safe_dump(second, sort_keys=False)


@pytest.mark.parametrize("folder", ["access", ".phlo/authorization"])
def test_upgrade_with_auth_moves_a_no_login_stack_to_the_local_sign_in(
    tmp_path, monkeypatch, folder
):
    """Verify --auth moves the generated dev_user identity to the local account, keeping its rights."""
    from phlo.infrastructure.sign_in import LOCAL_SIGN_IN_SERVICES, local_subject

    _init_before_local_sign_in(tmp_path, monkeypatch)
    # A stack without sign-in: every request is dev_user.
    config_file = tmp_path / "phlo.yaml"
    config = yaml.safe_load(config_file.read_text())
    config["authentication"] = {"provider": "static", "static": {"enabled": True, "dev_mode": True}}
    config.setdefault("services", {})["phlo-api"] = {"enabled": True}
    config["services"]["observatory"] = {"enabled": True}
    config_file.write_text(yaml.safe_dump(config))
    # Releases up to 0.21 had them in .phlo.
    authorization = tmp_path / folder
    authorization.mkdir(parents=True, exist_ok=True)
    (authorization / "roles.yaml").write_text(
        yaml.safe_dump({"subjects": {"users": {"dev_user": ["admin"]}}})
    )
    policies = "policies:\n  - id: observatory-dev-admin\n    roles: [admin]\n"
    (authorization / "policies.yaml").write_text(policies)
    baseline = tmp_path / ".phlo" / BASELINE
    owned = [
        *json.loads(baseline.read_text())["files"],
        "phlo.yaml",
        f"{folder}/roles.yaml",
        f"{folder}/policies.yaml",
    ]
    baseline.write_text(generation_baseline(tmp_path, sorted(set(owned))))

    # Without --auth the stack keeps running without sign-in.
    for options in ([], ["--observatory-dev"]):
        states = {change.path: change.state for change in _review(tmp_path, *options).files}
        assert states["phlo.yaml"] == "unchanged"
        assert states["access/roles.yaml"] == ("unchanged" if folder == "access" else "create")
    plan = _review(tmp_path, "--auth")
    assert next(change for change in plan.files if change.path == "phlo.yaml").state == "replace"
    result = _apply(tmp_path, plan, "--auth")
    assert result.exit_code == 0, result.output

    active = yaml.safe_load(config_file.read_text())
    assert active["authentication"] == {"provider": "jwt"}
    assert all(active["services"][name]["enabled"] for name in LOCAL_SIGN_IN_SERVICES)
    roles = yaml.safe_load((tmp_path / "access" / "roles.yaml").read_text())
    assert roles["subjects"]["users"] == {local_subject(): ["admin"]}
    assert (tmp_path / "access" / "policies.yaml").read_text() == policies
    compose = yaml.safe_load((tmp_path / ".phlo/docker-compose.yml").read_text())
    assert set(LOCAL_SIGN_IN_SERVICES) <= set(compose["services"])
    # The UIs are published by the gateway only.
    assert "ports" not in compose["services"]["observatory"]
    assert all(change.state == "unchanged" for change in _review(tmp_path, "--auth").files)


def test_upgrade_keeps_a_no_auth_stack_without_sign_in(tmp_path, monkeypatch):
    """Verify `phlo services init --no-auth` stays without sign-in across upgrades."""
    from phlo.infrastructure.sign_in import LOCAL_SIGN_IN_SERVICES, is_no_auth

    monkeypatch.chdir(tmp_path)
    result = CliRunner().invoke(init_cmd, ["--no-dev", "--no-auth"])
    assert result.exit_code == 0, result.output
    config_file = tmp_path / "phlo.yaml"
    before = config_file.read_text()

    plan = _review(tmp_path)
    assert all(change.path != "phlo.yaml" or change.state == "unchanged" for change in plan.files)
    result = _apply(tmp_path, plan)
    assert result.exit_code == 0, result.output

    assert config_file.read_text() == before
    assert is_no_auth(yaml.safe_load(before))
    compose = yaml.safe_load((tmp_path / ".phlo/docker-compose.yml").read_text())
    assert not set(LOCAL_SIGN_IN_SERVICES) & set(compose["services"])
    assert compose["services"]["observatory"]["ports"]


PG18 = "postgres:18.4-alpine3.24@sha256:" + "a" * 64
PG19 = "postgres:19.0-alpine3.24"
NESSIE = "ghcr.io/projectnessie/nessie:{}"


def _image_blockers(name: str, before: str, after: str, by_upgrade: bool = False):
    old = {"services": {name: {"image": before}}}
    candidate = {"services": {name: {"image": after}}}
    return upgrade_module._retain_storage(old, candidate, by_upgrade)


def test_a_postgres_minor_release_is_a_plain_image_change() -> None:
    assert _image_blockers("postgres", PG18, "postgres:18.5-alpine3.24") == ()


def test_a_postgres_major_upgrade_is_left_to_phlo_upgrade() -> None:
    (blocker,) = _image_blockers("postgres", PG18, PG19)
    assert "PostgreSQL 18 -> 19" in blocker and "phlo upgrade" in blocker
    assert _image_blockers("postgres", PG18, PG19, by_upgrade=True) == ()


@pytest.mark.parametrize(
    "after", ["postgres:17.6-alpine", "postgres:latest", "postgres@sha256:" + "b" * 64]
)
def test_a_postgres_downgrade_or_unknown_major_is_refused_even_for_phlo_upgrade(after) -> None:
    (blocker,) = _image_blockers("postgres", PG18, after, by_upgrade=True)
    assert "postgres:" in blocker


def test_nessie_upgrades_in_place_from_the_releases_that_support_it() -> None:
    assert _image_blockers("nessie", NESSIE.format("0.108.3"), NESSIE.format("0.110.1")) == ()
    assert _image_blockers("nessie", NESSIE.format("0.61"), NESSIE.format("0.61.0")) == ()
    for before, after in (("0.60.0", "0.108.3"), ("0.108.3", "0.107.0"), ("0.108.3", "latest")):
        (blocker,) = _image_blockers("nessie", NESSIE.format(before), NESSIE.format(after))
        assert blocker.startswith("nessie:")


def test_postgres_major_versions_come_from_the_image_tag() -> None:
    from phlo.backup.postgres import image_major

    assert image_major(PG18) == 18
    assert image_major("registry.example:5000/postgres:16") == 16
    assert image_major("registry.example:5000/postgres") is None
    assert image_major("postgres:latest") is None
    assert image_major(None) is None


def test_any_service_declaring_retained_storage_keeps_its_state() -> None:
    """Upgrade rules come from each service's declaration, not from names known here."""
    from phlo.plugins.discovery._service_definition import ServiceUpgradePolicy

    old = {"services": {"vault": {"image": "vault:1", "volumes": ["vault-data:/data"]}}}
    candidate = {"services": {"vault": {"image": "vault:2", "volumes": ["/tmp:/data"]}}}
    policies = {"vault": ServiceUpgradePolicy(retain_storage=True, label="Vault")}

    (blocker,) = upgrade_module._retain_storage(old, candidate, policies=policies)

    assert blocker.startswith("vault: Vault image change needs a provider-owned backup")
    assert candidate["services"]["vault"]["volumes"] == ["vault-data:/data"]
    # Undeclared services keep the volumes rendered from the template.
    fresh = {"services": {"vault": {"image": "vault:2", "volumes": ["/tmp:/data"]}}}
    assert upgrade_module._retain_storage(old, fresh, policies={}) == ()
    assert fresh["services"]["vault"]["volumes"] == ["/tmp:/data"]


def test_rustfs_keeps_its_objects_like_minio() -> None:
    old = {"services": {"rustfs": {"image": "rustfs/rustfs:1", "volumes": ["rustfs-data:/d"]}}}
    candidate = {"services": {"rustfs": {"image": "rustfs/rustfs:1", "volumes": ["x:/d"]}}}
    assert upgrade_module._retain_storage(old, candidate) == ()
    assert candidate["services"]["rustfs"]["volumes"] == ["rustfs-data:/d"]


def test_rustfs_takes_a_newer_release_of_the_same_major_in_place() -> None:
    old = {"services": {"rustfs": {"image": "rustfs/rustfs:1.0.0-beta.11@sha256:a"}}}
    candidate = {"services": {"rustfs": {"image": "rustfs/rustfs:1.1.0@sha256:b"}}}
    assert upgrade_module._retain_storage(old, candidate) == ()


@pytest.mark.parametrize(
    ("service", "before", "after", "allowed"),
    [
        ("rustfs", "1.1.0", "1.0.0-beta.11", False),
        ("rustfs", "1.0.0", "1.0.0-beta.11", False),
        ("rustfs", "1.0.0-beta.11", "1.0.0-beta.9", False),
        ("rustfs", "1.0.0-beta.9", "1.0.0-beta.11", True),
        ("rustfs", "1.0.0-rc.1", "1.0.0", True),
        ("postgres", "18.4-alpine3.24", "18.3-alpine3.24", False),
        ("postgres", "18.4-alpine3.24", "18.4-alpine3.23", True),
        # As elsewhere, a two-part tag means patch 0.
        ("postgres", "18.4.1", "18.4", False),
        ("postgres", "18.4", "18.4.1", True),
        # A floating tag names no exact release, so it is not known to be older.
        ("postgres", "18.4", "18", True),
    ],
)
def test_a_same_major_change_never_goes_back_to_an_older_release(
    service: str, before: str, after: str, allowed: bool
) -> None:
    old = {"services": {service: {"image": f"repo/{service}:{before}@sha256:a"}}}
    candidate = {"services": {service: {"image": f"repo/{service}:{after}@sha256:b"}}}
    blockers = upgrade_module._retain_storage(old, candidate, True)
    assert (blockers == ()) == allowed
    assert all("goes back to an older" in blocker for blocker in blockers)


@pytest.mark.parametrize("by_upgrade", [False, True])
def test_rustfs_refuses_a_new_major_even_under_phlo_upgrade(by_upgrade: bool) -> None:
    # Nothing reloads RustFS objects across a major version, unlike PostgreSQL.
    old = {"services": {"rustfs": {"image": "rustfs/rustfs:1.1.0"}}}
    candidate = {"services": {"rustfs": {"image": "rustfs/rustfs:2.0.0"}}}
    (blocker,) = upgrade_module._retain_storage(old, candidate, by_upgrade)
    assert blocker.startswith("rustfs: RustFS 1 -> 2 changes its on-disk format")


@pytest.mark.parametrize(
    "value",
    [
        {"image_change": "sometimes"},
        {"retain_storage": "yes"},
        {"unknown": True},
        ["retain_storage"],
    ],
)
def test_upgrade_policies_are_validated(value) -> None:
    from phlo.plugins.discovery._service_definition import ServiceUpgradePolicy

    with pytest.raises(ValueError, match="svc: upgrade"):
        ServiceUpgradePolicy.parse("svc", value)


def test_upgrade_adds_new_services_to_older_host_overrides(tmp_path, monkeypatch):
    # Host identity overrides are generated on Linux hosts only.
    monkeypatch.setattr("platform.system", lambda: "Linux")
    # Host overrides from a release without dagster-code, rewritten since the
    # baseline was recorded (as `phlo services add` does), plus a personal value.
    root = _init(tmp_path, monkeypatch, release="-linux")
    host = root / ".phlo/overrides/compose.host.yaml"
    data = yaml.safe_load(host.read_text())
    expected = data["services"]["dagster-code"]
    del data["services"]["dagster-code"]
    data["services"]["dagster"]["environment"]["PERSONAL"] = "kept"
    host.write_text(yaml.safe_dump(data))
    plan = _review(root)
    change = next(c for c in plan.files if c.path == ".phlo/overrides/compose.host.yaml")
    assert change.state != "conflict"
    result = _apply(root, plan)
    assert result.exit_code == 0, result.output
    services = yaml.safe_load(host.read_text())["services"]
    assert services["dagster-code"] == expected
    assert services["dagster"]["environment"]["PERSONAL"] == "kept"


def test_roles_and_rules_of_an_older_release_move_to_access(tmp_path, monkeypatch):
    """Releases up to 0.21 kept them in .phlo, where nothing reads them any more."""
    root = _init(tmp_path, monkeypatch)
    old = root / ".phlo" / "authorization"
    shutil.rmtree(root / "access")
    old.mkdir()
    rules = {"roles.yaml": "roles:\n  analyst: {}\n", "policies.yaml": "policies: []\n"}
    for name, text in rules.items():
        (old / name).write_text(text)

    plan = _review(root)

    states = {change.path: change.state for change in plan.files}
    assert (states["access/roles.yaml"], states["access/policies.yaml"]) == ("create", "create")
    for _again in range(2):
        result = _apply(root, plan)
        assert result.exit_code == 0, result.output
    assert {name: (root / "access" / name).read_text() for name in rules} == rules

    # From then on the new files are the project's own.
    (root / "access" / "roles.yaml").write_text("roles:\n  steward: {}\n")
    again = {change.path: change.state for change in _review(root).files}
    assert again["access/roles.yaml"] == "unchanged"


def test_signing_in_is_set_up_in_the_files_that_have_the_settings(tmp_path, monkeypatch):
    root = _init(tmp_path, monkeypatch, "--no-observatory-dev", "--profile", "api")
    config = yaml.safe_load((root / "phlo.yaml").read_text())
    services = config.pop("services")
    (root / "phlo.yaml").write_text(yaml.safe_dump({**config, "include": ["more.yaml"]}))
    (root / "more.yaml").write_text("# Ours\n" + yaml.safe_dump({"services": services}))

    result = _apply(root, _review(root, "--observatory-dev"), "--observatory-dev")

    assert result.exit_code == 0, result.output
    more = (root / "more.yaml").read_text()
    assert (
        more.startswith("# Ours\n") and yaml.safe_load(more)["services"]["observatory"]["enabled"]
    )
    assert "authentication" in yaml.safe_load((root / "phlo.yaml").read_text())
