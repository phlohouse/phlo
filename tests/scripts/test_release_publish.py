"""Publishing resumes a partial release and fails closed on any public difference."""

import hashlib
import importlib
import json
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))
bom_module = importlib.import_module("release_candidate_bom")
publish = importlib.import_module("release_publish")

SHA = "a" * 40
IMAGE = "ghcr.io/phlohouse/phlo-api"
IMAGE_DIGEST = "sha256:" + "e" * 64
FILES = {"phlo-0.19.1.tar.gz": b"sdist", "phlo-0.19.1-py3-none-any.whl": b"wheel"}


def digest(payload: bytes) -> str:
    return hashlib.sha256(payload).hexdigest()


def candidate(tmp_path: Path, *, rehearsal: bool = False) -> Path:
    root = tmp_path / "candidate"
    (root / "distributions").mkdir(parents=True)
    for name, payload in FILES.items():
        (root / "distributions" / name).write_bytes(payload)
    artifacts = [
        {
            "kind": "source",
            "name": "phlohouse/phlo",
            "version": "0.19.1",
            "digest": SHA,
            "source": "git",
        },
        {
            "kind": "support-manifest",
            "name": "registry/support/v1.json",
            "version": "0.19.1",
            "digest": "d" * 64,
            "source": "git:registry/support/v1.json",
        },
        {
            "kind": "sdist",
            "name": "phlo",
            "version": "0.19.1",
            "digest": digest(b"sdist"),
            "source": "local-build",
        },
        {
            "kind": "wheel",
            "name": "phlo",
            "version": "0.19.1",
            "digest": digest(b"wheel"),
            "source": "local-build",
        },
        {
            "kind": "first-party-image",
            "name": IMAGE,
            "version": "0.19.1",
            "digest": IMAGE_DIGEST,
            "source": "service.yaml",
        },
        {
            "kind": "provider-image",
            "name": "postgres",
            "version": "18",
            "digest": "sha256:" + "f" * 64,
            "source": "service.yaml",
        },
    ]
    (root / "bom.json").write_text(json.dumps(bom_module.make_bom(artifacts, SHA, SHA)))
    (root / "provenance.json").write_text(
        json.dumps({"candidate_sha": SHA, "rehearsal": rehearsal})
    )
    return root


@pytest.fixture(autouse=True)
def known_pypi_projects(monkeypatch) -> None:
    monkeypatch.setattr(publish, "pypi_project_exists", lambda project: True)
    monkeypatch.setattr(publish, "own_environment_projects", list)


@pytest.fixture(autouse=True)
def no_retry_waits(monkeypatch) -> None:
    """Read-after-write retries never really sleep in tests."""
    monkeypatch.setattr(publish, "_sleep", lambda seconds: None)


class Recorder:
    """Fake command runner: records commands and answers the reads publishing makes."""

    def __init__(self, *, remote_tag: str = "", release: dict | None = None) -> None:
        self.commands: list[list[str]] = []
        self.remote_tag = remote_tag
        self.release = release

    def __call__(self, command: list[str]) -> str:
        self.commands.append(command)
        if command[:2] == ["git", "ls-remote"]:
            return f"{self.remote_tag}\trefs/tags/v0.19.1\n" if self.remote_tag else ""
        if command[:2] == ["gh", "api"]:
            return json.dumps([[self.release]] if self.release else [[]])
        if command[:3] == ["gh", "release", "create"]:
            self.release = {"tag_name": "v0.19.1", "draft": True, "assets": []}
        if command[:3] == ["gh", "release", "upload"]:
            path = Path(command[4])
            self.release["assets"].append(
                {"name": path.name, "digest": f"sha256:{digest(path.read_bytes())}"}
            )
        return ""

    def ran(self, *prefix: str) -> list[list[str]]:
        return [command for command in self.commands if command[: len(prefix)] == list(prefix)]


def test_refuses_a_rehearsal_bom(tmp_path: Path) -> None:
    with pytest.raises(publish.PublishError, match="rehearsal"):
        publish.Release(candidate(tmp_path, rehearsal=True))


def test_refuses_provenance_commit_mismatch_and_tampered_distribution(tmp_path: Path) -> None:
    root = candidate(tmp_path)
    (root / "provenance.json").write_text(
        json.dumps({"candidate_sha": "b" * 40, "rehearsal": False})
    )
    with pytest.raises(publish.PublishError, match="different commits"):
        publish.Release(root)

    tampered = candidate(tmp_path / "tampered")
    (tampered / "distributions" / "phlo-0.19.1.tar.gz").write_bytes(b"tampered")
    with pytest.raises(bom_module.BomError):
        publish.Release(tampered)


def test_tag_is_created_once_and_must_name_the_release_commit(tmp_path: Path) -> None:
    release = publish.Release(candidate(tmp_path))
    fresh = Recorder()
    publish.publish_tag(release, fresh)
    assert fresh.ran("git", "tag") == [["git", "tag", "v0.19.1", SHA]]
    again = Recorder(remote_tag=SHA)
    publish.publish_tag(release, again)
    assert not again.ran("git", "push")
    with pytest.raises(publish.PublishError, match="names"):
        publish.publish_tag(release, Recorder(remote_tag="b" * 40))


def test_the_tag_command_checks_the_tag_and_the_changelog_before_any_upload(
    tmp_path: Path, monkeypatch, capsys
) -> None:
    changelog = tmp_path / "CHANGELOG.md"
    changelog.write_text("## [phlo 0.19.0](x)\n")
    command = ["tag", "--candidate", str(candidate(tmp_path)), "--changelog", str(changelog)]
    runner = Recorder()
    monkeypatch.setattr(publish, "run", runner)
    assert publish.main(command) == 1
    assert "no section for 0.19.1" in capsys.readouterr().err
    assert not runner.ran("git", "push")
    changelog.write_text("## [phlo 0.19.1](x)\n\n### Fixed\n- fix\n")
    assert publish.main(command) == 0
    assert len(runner.ran("git", "push")) == 1
    monkeypatch.setattr(publish, "run", Recorder(remote_tag="b" * 40))
    assert publish.main(command) == 1
    assert "not release commit" in capsys.readouterr().err


def test_annotated_tag_peels_to_commit_sha(tmp_path: Path) -> None:
    release = publish.Release(candidate(tmp_path))
    tag_obj = "c" * 40
    commands: list[list[str]] = []

    def annotated(commit: str):
        def _run(command: list[str]) -> str:
            commands.append(command)
            return f"{tag_obj}\trefs/tags/v0.19.1\n{commit}\trefs/tags/v0.19.1^{{}}\n"

        return _run

    publish.publish_tag(release, annotated(SHA))
    assert all(cmd[:2] != ["git", "tag"] for cmd in commands)
    with pytest.raises(publish.PublishError, match="names"):
        publish.publish_tag(release, annotated("d" * 40))


@pytest.mark.parametrize("already", [set(), {"phlo-0.19.1.tar.gz"}, set(FILES)])
def test_pypi_uploads_only_missing_files_attested_and_waits_for_them(
    tmp_path: Path, monkeypatch, already: set[str]
) -> None:
    release = publish.Release(candidate(tmp_path))
    public = {name: (digest(FILES[name]), "url") for name in already}
    runner = Recorder()
    tool = publish.PYPI_ATTESTATIONS

    def upload(command: list[str]) -> str:
        runner(command)
        if command[:2] == ["uv", "publish"]:
            dists = [Path(path) for path in command[6:] if not path.endswith(".attestation")]
            public.update({path.name: (digest(path.read_bytes()), "url") for path in dists})
        return ""

    monkeypatch.delenv("UV_PUBLISH_TOKEN", raising=False)
    monkeypatch.setenv("ACTIONS_ID_TOKEN_REQUEST_URL", "https://token.example")
    publish.publish_pypi(release, upload, lambda *_: dict(public))
    missing = sorted(set(FILES) - already)
    staged = [str(release.upload_dir / name) for name in missing]
    if missing:
        steps = [
            command[len(tool) : len(tool) + 2] if command[0] == "uvx" else command[:2]
            for command in runner.commands
        ]
        assert steps[0][0] == "sign"
        assert steps[1:3] == [["verify", "attestation"], ["uv", "publish"]]
        assert steps[3:] == [["verify", "pypi"]] * len(missing)
        assert sorted(runner.ran(*tool, "sign")[0][len(tool) + 1 :]) == staged
        assert runner.ran(*tool, "verify", "attestation")[0][len(tool) + 2 : len(tool) + 4] == [
            "--identity",
            publish.SIGNING_IDENTITY,
        ]
        uploads = runner.ran("uv", "publish")
        assert uploads[0][:6] == [
            "uv",
            "publish",
            "--trusted-publishing",
            "always",
            "--check-url",
            publish.PYPI_SIMPLE,
        ]
        assert sorted(uploads[0][6:]) == sorted(
            staged + [f"{path}.publish.attestation" for path in staged]
        )
        assert sorted(command[-1] for command in runner.ran(*tool, "verify", "pypi")) == [
            f"pypi:{name}" for name in missing
        ]
        assert all(
            command[len(tool) + 2 : len(tool) + 4] == ["--repository", publish.REPOSITORY_URL]
            for command in runner.ran(*tool, "verify", "pypi")
        )
        assert sorted(path.name for path in release.upload_dir.iterdir()) == missing
    else:
        assert runner.commands == []
    assert set(public) == set(FILES)
    # Attestations never land in the candidate, which must hold only BOM files.
    publish.Release(tmp_path / "candidate")


def test_pypi_stops_before_uploading_when_an_attestation_does_not_verify(
    tmp_path: Path, monkeypatch
) -> None:
    release = publish.Release(candidate(tmp_path))
    runner = Recorder()

    def run(command: list[str]) -> str:
        runner(command)
        if "attestation" in command:
            raise publish.PublishError("attestation identity mismatch")
        return ""

    monkeypatch.delenv("UV_PUBLISH_TOKEN", raising=False)
    monkeypatch.setenv("ACTIONS_ID_TOKEN_REQUEST_URL", "https://token.example")
    with pytest.raises(publish.PublishError, match="identity mismatch"):
        publish.publish_pypi(release, run, lambda *_: {})
    assert runner.ran("uv", "publish") == []


def test_pypi_fails_closed_when_pypi_serves_no_provenance(tmp_path: Path, monkeypatch) -> None:
    release = publish.Release(candidate(tmp_path))
    public: dict[str, tuple[str, str]] = {}

    def run(command: list[str]) -> str:
        if command[:2] == ["uv", "publish"]:
            public.update({name: (digest(data), "url") for name, data in FILES.items()})
        if "pypi" in command[len(publish.PYPI_ATTESTATIONS) + 1 :][:1]:
            raise publish.PublishError("provenance was not found")
        return ""

    monkeypatch.delenv("UV_PUBLISH_TOKEN", raising=False)
    monkeypatch.setenv("ACTIONS_ID_TOKEN_REQUEST_URL", "https://token.example")
    with pytest.raises(publish.PublishError, match="provenance"):
        publish.publish_pypi(release, run, lambda *_: dict(public))


def test_pypi_stops_before_uploading_when_a_public_file_differs(tmp_path: Path) -> None:
    release = publish.Release(candidate(tmp_path))
    runner = Recorder()
    with pytest.raises(publish.PublishError, match="differs"):
        publish.publish_pypi(release, runner, lambda *_: {"phlo-0.19.1.tar.gz": ("0" * 64, "url")})
    assert runner.commands == []


def test_pypi_refuses_to_upload_without_the_workflow_oidc_token(
    tmp_path: Path, monkeypatch
) -> None:
    monkeypatch.delenv("ACTIONS_ID_TOKEN_REQUEST_URL", raising=False)
    runner = Recorder()
    with pytest.raises(publish.PublishError, match="OIDC"):
        publish.publish_pypi(publish.Release(candidate(tmp_path)), runner, lambda *_: {})
    assert runner.commands == []


@pytest.mark.parametrize(
    "var", ["UV_PUBLISH_TOKEN", "UV_PUBLISH_USERNAME", "UV_PUBLISH_PASSWORD", "PYPI_API_TOKEN"]
)
def test_pypi_refuses_token_credentials(tmp_path: Path, monkeypatch, var: str) -> None:
    for name in publish.TOKEN_VARIABLES:
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv(var, "pypi-secret")
    runner = Recorder()
    with pytest.raises(publish.PublishError, match="trusted publishing"):
        publish.publish_pypi(publish.Release(candidate(tmp_path)), runner, lambda *_: {})
    assert runner.commands == []


def test_pypi_read_after_write_is_retried_then_fails_closed(tmp_path: Path) -> None:
    release = publish.Release(candidate(tmp_path))
    answers = iter([{}, {}, {name: (digest(data), "url") for name, data in FILES.items()}])
    sleeps: list[float] = []
    publish.verify_pypi(release, lambda *_: next(answers), attempts=3, delay=1, sleep=sleeps.append)
    assert sleeps == [1, 1]
    with pytest.raises(publish.PublishError, match="still does not list"):
        publish.verify_pypi(release, lambda *_: {}, attempts=2, delay=0, sleep=lambda _: None)


@pytest.mark.parametrize("existing", [None, IMAGE_DIGEST])
@pytest.mark.parametrize("signed", [False, True])
def test_images_are_tagged_from_the_tested_digest_then_signed_once(
    tmp_path: Path, existing: str | None, signed: bool
) -> None:
    release = publish.Release(candidate(tmp_path))
    runner = Recorder()
    state = {"digest": existing, "signed": signed}

    def resolve(_: str) -> str | None:
        return state["digest"]

    def run(command: list[str]) -> str:
        runner(command)
        if command[:3] == ["docker", "buildx", "imagetools"]:
            state["digest"] = IMAGE_DIGEST
        if command[:2] == ["cosign", "sign"]:
            state["signed"] = True
        if command[:2] == ["cosign", "verify"] and not state["signed"]:
            raise publish.PublishError("no signatures found")
        return ""

    publish.publish_images(release, run, resolve)
    assert bool(runner.ran("docker", "buildx", "imagetools", "create")) is (existing is None)
    expected_sign = [] if signed else [["cosign", "sign", "--yes", f"{IMAGE}@{IMAGE_DIGEST}"]]
    assert runner.ran("cosign", "sign") == expected_sign
    assert publish.SIGNING_IDENTITY in runner.ran("cosign", "verify")[-1]
    assert state["signed"]


def test_dry_run_reads_public_state_and_changes_nothing(
    tmp_path: Path, monkeypatch, capsys
) -> None:
    release = publish.Release(candidate(tmp_path))
    executed: list[list[str]] = []

    def read_only(command: list[str]) -> str:
        executed.append(command)
        return "[[]]" if command[:2] == ["gh", "api"] else ""

    monkeypatch.setattr(publish, "run", read_only)
    dry = publish.DryRun()
    publish.publish_tag(release, dry)
    publish.publish_pypi(release, dry, lambda *_: {})
    publish.publish_images(release, dry, lambda _: None)
    publish.publish_github_release(release, dry, tmp_path / "notes.md")
    assert {tuple(command[:2]) for command in executed} == {("git", "ls-remote"), ("gh", "api")}
    planned = capsys.readouterr().out
    for action in (
        "git tag",
        "uvx --from pypi-attestations==0.0.31 pypi-attestations sign",
        "uv publish",
        "docker buildx imagetools create",
        "cosign sign --yes",
        "gh release create",
    ):
        assert f"would run: {action}" in planned
    assert "needs a pending publisher" not in planned


def test_dry_run_plans_a_rehearsal_set_but_publishing_refuses_it(
    tmp_path: Path, monkeypatch, capsys
) -> None:
    root = candidate(tmp_path, rehearsal=True)
    changelog = tmp_path / "CHANGELOG.md"
    changelog.write_text("## [phlo 0.19.1] - 2026-12-08\n\n- fix\n")
    executed: list[list[str]] = []

    def fake_run(command: list[str]) -> str:
        executed.append(command)
        return "[[]]" if command[0] == "gh" else ""

    def missing_remote_image(_reference: str) -> str:
        raise bom_module.BomError("manifest unknown")

    monkeypatch.setattr(publish, "run", fake_run)
    monkeypatch.setattr(publish, "pypi_files", lambda _project, _version: {})
    monkeypatch.setattr(bom_module, "resolve_image_digest", missing_remote_image)
    publish.publish(root, changelog, dry_run=True)
    planned = capsys.readouterr().out
    assert "would run: uv publish" in planned
    assert "would run: docker buildx imagetools create" in planned
    assert "would run: cosign sign --yes" in planned
    assert "would run: gh release create" in planned
    executed.clear()
    with pytest.raises(publish.PublishError, match="rehearsal"):
        publish.publish(root, changelog)
    assert executed == []


def test_dry_run_names_projects_that_need_a_pending_publisher(
    tmp_path: Path, monkeypatch, capsys
) -> None:
    monkeypatch.setattr(publish, "pypi_project_exists", lambda project: False)
    monkeypatch.setattr(publish, "run", lambda command: "")
    publish.publish_pypi(publish.Release(candidate(tmp_path)), publish.DryRun(), lambda *_: {})
    assert (
        "needs a pending publisher (see docs/contributing/releasing.md) before release: phlo"
        in (capsys.readouterr().out)
    )


REHEARSAL_IDENTITY = (
    "https://github.com/phlohouse/phlo/.github/workflows/release-rehearsal.yml@refs/heads/main"
)


def test_signing_rehearsal_signs_every_file_and_image_as_the_rehearsal(
    tmp_path: Path, monkeypatch
) -> None:
    monkeypatch.setenv("ACTIONS_ID_TOKEN_REQUEST_URL", "https://token")
    runner = Recorder()
    signed: set[str] = set()

    def run(command: list[str]) -> str:
        runner(command)
        if command[:2] == ["cosign", "sign"]:
            signed.add(command[-1])
        if command[:2] == ["cosign", "verify"] and command[-1] not in signed:
            raise publish.PublishError("no signatures found")
        return ""

    publish.rehearse_signing(candidate(tmp_path, rehearsal=True), REHEARSAL_IDENTITY, run)
    sign = runner.ran(*publish.PYPI_ATTESTATIONS, "sign")
    assert sorted(Path(path).name for path in sign[0][len(publish.PYPI_ATTESTATIONS) + 1 :]) == (
        sorted(FILES)
    )
    verify = runner.ran(*publish.PYPI_ATTESTATIONS, "verify", "attestation")
    assert verify[0][verify[0].index("--identity") + 1] == REHEARSAL_IDENTITY
    assert runner.ran("cosign", "sign") == [["cosign", "sign", "--yes", f"{IMAGE}@{IMAGE_DIGEST}"]]
    assert REHEARSAL_IDENTITY in runner.ran("cosign", "verify")[-1]
    assert not runner.ran("uv", "publish")
    assert not runner.ran("docker")


@pytest.mark.parametrize(
    ("rehearsal", "identity", "message"),
    [
        (True, publish.SIGNING_IDENTITY, "must run as release-rehearsal.yml"),
        (False, REHEARSAL_IDENTITY, "needs a rehearsal BOM"),
    ],
)
def test_signing_rehearsal_never_signs_as_or_for_a_release(
    tmp_path: Path, monkeypatch, rehearsal: bool, identity: str, message: str
) -> None:
    monkeypatch.setenv("ACTIONS_ID_TOKEN_REQUEST_URL", "https://token")
    runner = Recorder()
    with pytest.raises(publish.PublishError, match=message):
        publish.rehearse_signing(candidate(tmp_path, rehearsal=rehearsal), identity, runner)
    assert not runner.commands


def test_signing_rehearsal_needs_the_workflow_oidc_token(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.delenv("ACTIONS_ID_TOKEN_REQUEST_URL", raising=False)
    with pytest.raises(publish.PublishError, match="OIDC"):
        publish.rehearse_signing(
            candidate(tmp_path, rehearsal=True), REHEARSAL_IDENTITY, Recorder()
        )


def _own_version_release(tmp_path: Path) -> publish.Release:
    release = publish.Release(candidate(tmp_path))
    release.images[0]["version"] = "0.2.0"
    return release


def test_an_image_gets_the_version_that_its_service_files_ask_for(tmp_path: Path) -> None:
    tags: dict[str, str] = {}

    def run(command: list[str]) -> str:
        if "imagetools" in command:
            tags[command[command.index("-t") + 1]] = command[-1].partition("@")[2]
        return ""

    publish.publish_images(_own_version_release(tmp_path), run, tags.get)
    assert tags == {f"{IMAGE}:0.19.1": IMAGE_DIGEST, f"{IMAGE}:0.2.0": IMAGE_DIGEST}


def test_an_image_version_of_an_earlier_release_stays_as_it_is(tmp_path: Path, capsys) -> None:
    runner = Recorder()
    earlier = "sha256:" + "0" * 64
    tags = {f"{IMAGE}:0.19.1": IMAGE_DIGEST, f"{IMAGE}:0.2.0": earlier}
    publish.publish_images(_own_version_release(tmp_path), runner, tags.get)
    assert not runner.ran("docker")
    assert f"{IMAGE}:0.2.0 stays at {earlier}" in capsys.readouterr().out
    assert runner.ran("cosign", "verify")[0][-1] == f"{IMAGE}@{earlier}"


def test_an_image_version_that_no_release_signed_stops_the_release(tmp_path: Path) -> None:
    unknown = "sha256:" + "0" * 64

    def run(command: list[str]) -> str:
        if command[-1].endswith(unknown):
            raise publish.PublishError("no matching signatures")
        return ""

    tags = {f"{IMAGE}:0.19.1": IMAGE_DIGEST, f"{IMAGE}:0.2.0": unknown}
    with pytest.raises(publish.PublishError, match="no matching signatures"):
        publish.publish_images(_own_version_release(tmp_path), run, tags.get)


def test_an_image_tag_with_another_digest_stops_the_release(tmp_path: Path) -> None:
    runner = Recorder()
    with pytest.raises(publish.PublishError, match="not the tested"):
        publish.publish_images(
            publish.Release(candidate(tmp_path)), runner, lambda _: "sha256:" + "0" * 64
        )
    assert not runner.ran("cosign")


def test_image_tag_resolving_to_wrong_digest_after_create_stops_before_signing(
    tmp_path: Path,
) -> None:
    runner = Recorder()
    answers = iter([None, "sha256:" + "0" * 64])
    with pytest.raises(publish.PublishError, match="not the tested"):
        publish.publish_images(
            publish.Release(candidate(tmp_path)), runner, lambda _: next(answers)
        )
    assert len(runner.ran("docker", "buildx", "imagetools", "create")) == 1
    assert not runner.ran("cosign")


def test_github_release_uploads_missing_assets_then_publishes(tmp_path: Path) -> None:
    root = candidate(tmp_path)
    release = publish.Release(root)
    notes = tmp_path / "notes.md"
    notes.write_text("notes\n")
    partial = {
        "tag_name": "v0.19.1",
        "draft": True,
        "assets": [
            {"name": "bom.json", "digest": f"sha256:{bom_module.file_sha256(root / 'bom.json')}"}
        ],
    }
    runner = Recorder(release=partial)
    publish.publish_github_release(release, runner, notes)
    assert not runner.ran("gh", "release", "create")
    assert sorted(
        Path(command[4]).name for command in runner.ran("gh", "release", "upload")
    ) == sorted(FILES)
    assert runner.ran("gh", "release", "edit")


def test_github_release_asset_with_other_bytes_stops_the_release(tmp_path: Path) -> None:
    release = publish.Release(candidate(tmp_path))
    notes = tmp_path / "notes.md"
    notes.write_text("notes\n")
    wrong = {
        "tag_name": "v0.19.1",
        "draft": True,
        "assets": [{"name": "phlo-0.19.1.tar.gz", "digest": "sha256:" + "0" * 64}],
    }
    runner = Recorder(release=wrong)
    with pytest.raises(publish.PublishError, match="differs"):
        publish.publish_github_release(release, runner, notes)
    assert not runner.ran("gh", "release", "edit")


def test_a_new_release_that_lists_late_is_waited_for(tmp_path: Path, monkeypatch) -> None:
    release = publish.Release(candidate(tmp_path))
    notes = tmp_path / "notes.md"
    notes.write_text("notes\n")
    sleeps: list[float] = []
    monkeypatch.setattr(publish, "_sleep", sleeps.append)
    runner = Recorder()
    hidden_reads = iter([True, True])  # the lookup before create, then one stale read after it

    def lagging(command: list[str]) -> str:
        if command[:2] == ["gh", "api"] and next(hidden_reads, False):
            runner.commands.append(command)
            return json.dumps([[]])
        return runner(command)

    publish.publish_github_release(release, lagging, notes)
    assert len(runner.ran("gh", "release", "create")) == 1
    assert sleeps == [publish.READ_AFTER_WRITE_DELAY_SECONDS]
    assert runner.ran("gh", "release", "edit")


def test_a_release_that_never_appears_fails_after_waiting(tmp_path: Path, monkeypatch) -> None:
    release = publish.Release(candidate(tmp_path))
    notes = tmp_path / "notes.md"
    notes.write_text("notes\n")
    sleeps: list[float] = []
    monkeypatch.setattr(publish, "_sleep", sleeps.append)
    runner = Recorder()

    def never_listed(command: list[str]) -> str:
        if command[:2] == ["gh", "api"]:
            runner.commands.append(command)
            return json.dumps([[]])
        return runner(command)

    with pytest.raises(publish.PublishError, match="not visible"):
        publish.publish_github_release(release, never_listed, notes)
    assert len(sleeps) == publish.READ_AFTER_WRITE_ATTEMPTS - 1
    assert not runner.ran("gh", "release", "upload")


def test_pypi_provenance_that_lags_the_upload_is_waited_for(tmp_path: Path, monkeypatch) -> None:
    release = publish.Release(candidate(tmp_path))
    public: dict[str, tuple[str, str]] = {}
    sleeps: list[float] = []
    monkeypatch.setattr(publish, "_sleep", sleeps.append)
    monkeypatch.delenv("UV_PUBLISH_TOKEN", raising=False)
    monkeypatch.setenv("ACTIONS_ID_TOKEN_REQUEST_URL", "https://token.example")
    runner = Recorder()
    first_check = [True]

    def upload(command: list[str]) -> str:
        runner(command)
        if command[:2] == ["uv", "publish"]:
            dists = [Path(path) for path in command[6:] if not path.endswith(".attestation")]
            public.update({path.name: (digest(path.read_bytes()), "url") for path in dists})
        if "pypi" in command and "verify" in command and first_check[0]:
            first_check[0] = False
            raise publish.PublishError("Could not find the artifact on PyPI")
        return ""

    publish.publish_pypi(release, upload, lambda *_: dict(public))
    tool = publish.PYPI_ATTESTATIONS
    assert len(runner.ran(*tool, "verify", "pypi")) == len(FILES) + 1
    assert sleeps == [publish.READ_AFTER_WRITE_DELAY_SECONDS]


def test_release_notes_come_from_the_version_changelog_section(tmp_path: Path) -> None:
    release = publish.Release(candidate(tmp_path))
    changelog = tmp_path / "CHANGELOG.md"
    changelog.write_text(
        "## [phlo 0.19.10 + 1 packages] - 2026-12-01\n\nlater\n\n"
        "## [phlo 0.19.1 + 39 packages] - 2026-11-21\n\n### Bug Fixes\n\n- fix\n\n"
        "## [phlo 0.19.0 + 39 packages] - 2026-11-15\n\nolder\n"
    )
    notes = publish.release_notes(release, changelog, tmp_path / "notes.md")
    assert notes.read_text() == "### Bug Fixes\n\n- fix\n"
    changelog.write_text("## [phlo 0.19.0 + 39 packages] - 2026-11-15\n")
    with pytest.raises(publish.PublishError, match="no section"):
        publish.release_notes(release, changelog, tmp_path / "notes.md")


def test_release_notes_too_long_for_github_end_after_a_whole_entry(tmp_path: Path) -> None:
    release = publish.Release(candidate(tmp_path))
    changelog = tmp_path / "CHANGELOG.md"
    entries = [f"- change {number} " + "x" * 300 for number in range(1000)]
    changelog.write_text(
        "## [phlo 0.19.1 + 39 packages] - 2026-11-21\n\n### Fixed\n" + "\n".join(entries) + "\n"
    )
    notes = publish.release_notes(release, changelog, tmp_path / "notes.md").read_text()
    assert len(notes) <= publish.GITHUB_RELEASE_NOTES_LIMIT
    assert "/phlohouse/phlo/blob/v0.19.1/CHANGELOG.md" in notes.splitlines()[0]
    kept = [line for line in notes.splitlines() if line.startswith("- ")]
    assert len(kept) > 300
    assert kept == entries[: len(kept)]


def test_select_requires_a_release_merge_on_manual_dispatch(monkeypatch, capsys) -> None:
    monkeypatch.setattr(publish.github, "merged_release_pr", lambda sha: None)
    assert publish.main(["select", "--sha", SHA]) == 0
    assert capsys.readouterr().out == "release=false\n"
    assert publish.main(["select", "--sha", SHA, "--require"]) == 1
    monkeypatch.setattr(publish.github, "merged_release_pr", lambda sha: {"number": 1})
    assert publish.main(["select", "--sha", SHA, "--require"]) == 0
    assert capsys.readouterr().out == "release=true\n"
    assert publish.main(["select", "--sha", "main"]) == 1


def test_run_returns_output_and_reports_the_failing_command(monkeypatch) -> None:
    results = iter(
        [
            SimpleNamespace(returncode=0, stdout="ok\n", stderr=""),
            SimpleNamespace(returncode=3, stdout="", stderr="denied\n"),
        ]
    )
    monkeypatch.setattr(publish.subprocess, "run", lambda *a, **k: next(results))
    assert publish.run(["gh", "api", "x"]) == "ok\n"
    with pytest.raises(publish.PublishError, match=r"gh failed \(3\): denied"):
        publish.run(["gh", "api", "x"])


@pytest.mark.parametrize(
    ("error", "expected"),
    [("MANIFEST_UNKNOWN: manifest unknown", None), ("404 Not Found", None)],
)
def test_a_missing_image_tag_reads_as_absent(monkeypatch, error, expected) -> None:
    def resolve(_):
        raise bom_module.BomError(error)

    monkeypatch.setattr(bom_module, "resolve_image_digest", resolve)
    assert publish._remote_digest(f"{IMAGE}:0.19.1") is expected


def test_other_registry_errors_stop_the_release(monkeypatch) -> None:
    def resolve(_):
        raise bom_module.BomError("unauthorized")

    monkeypatch.setattr(bom_module, "resolve_image_digest", resolve)
    with pytest.raises(bom_module.BomError, match="unauthorized"):
        publish._remote_digest(f"{IMAGE}:0.19.1")


def test_publish_runs_every_step_in_order_and_summarises(tmp_path: Path, monkeypatch) -> None:
    root = candidate(tmp_path)
    changelog = tmp_path / "CHANGELOG.md"
    changelog.write_text("## [phlo 0.19.1](x) (2026-11-20)\n\n- fix\n")
    steps = []
    for name in ("publish_tag", "publish_images"):
        monkeypatch.setattr(publish, name, lambda release, runner, n=name: steps.append(n))
    monkeypatch.setattr(
        publish, "publish_pypi", lambda release, runner, files: steps.append("publish_pypi")
    )
    monkeypatch.setattr(
        publish,
        "publish_github_release",
        lambda release, runner, notes: steps.append(notes.read_text()),
    )
    summary = tmp_path / "summary"
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(summary))
    assert publish.main(["publish", "--candidate", str(root), "--changelog", str(changelog)]) == 0
    assert steps == ["publish_tag", "publish_pypi", "publish_images", "- fix\n"]
    assert summary.read_text() == "Published v0.19.1: 2 distributions, 1 signed images.\n"


def test_publish_reports_a_missing_changelog_section(tmp_path: Path, capsys) -> None:
    changelog = tmp_path / "CHANGELOG.md"
    changelog.write_text("## [phlo 0.19.0](x)\n")
    root = candidate(tmp_path)
    assert publish.main(["publish", "--candidate", str(root), "--changelog", str(changelog)]) == 1
    assert "no section for 0.19.1" in capsys.readouterr().err


def test_a_project_with_its_own_environment_uploads_apart_from_the_rest(
    tmp_path: Path, monkeypatch
) -> None:
    monkeypatch.setenv("ACTIONS_ID_TOKEN_REQUEST_URL", "https://token")
    release = publish.Release(candidate(tmp_path))
    public: dict[str, tuple[str, str]] = {}
    runner = Recorder()

    def run(command: list[str]) -> str:
        if command[:2] == ["uv", "publish"]:
            public.update({name: (digest(data), "") for name, data in FILES.items()})
        return runner(command)

    with pytest.raises(publish.PublishError, match="not in pypi-own-environments.json"):
        publish.publish_project(release, "phlo", run, lambda *_: public)
    monkeypatch.setattr(publish, "own_environment_projects", lambda: ["phlo"])
    with pytest.raises(publish.PublishError, match="not on PyPI from their own environments: phlo"):
        publish.publish_pypi(release, run, lambda *_: public)
    assert not runner.ran("uv", "publish")

    monkeypatch.setattr(publish, "pypi_project_exists", lambda project: bool(public))
    publish.publish_project(release, "phlo", run, lambda *_: public)
    assert len(runner.ran("uv", "publish")) == 1
    publish.publish_project(release, "phlo", run, lambda *_: public)
    publish.publish_pypi(release, run, lambda *_: public)
    assert len(runner.ran("uv", "publish")) == 1


def test_a_new_project_without_its_own_environment_stops_before_any_upload(
    tmp_path: Path, monkeypatch
) -> None:
    monkeypatch.setenv("ACTIONS_ID_TOKEN_REQUEST_URL", "https://token")
    monkeypatch.setattr(publish, "pypi_project_exists", lambda project: False)
    runner = Recorder()
    with pytest.raises(publish.PublishError, match=r"new to PyPI but not in .*: phlo$"):
        publish.publish_pypi(publish.Release(candidate(tmp_path)), runner, lambda *_: {})
    assert not runner.commands
