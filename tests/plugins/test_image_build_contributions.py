"""Packages extend service images through one generic contract, never by name in core."""

from __future__ import annotations

from pathlib import Path

import pytest
import yaml

from phlo.plugins.base.image_build import (
    RUNTIME_MARKER,
    STAGES_MARKER,
    ImageBuildContribution,
)
from phlo.plugins.compose import git_source
from phlo.plugins.compose import image_build as image_build_module
from phlo.plugins.compose.generator import ComposeGenerator
from phlo.plugins.compose.image_build import (
    contributed_build_args,
    image_build_contributions,
    render_dockerfile,
)
from phlo.plugins.compose.service_files import prepare_service_files
from phlo.plugins.discovery import ServiceDefinition, ServiceDiscovery

PACKAGES = Path(__file__).resolve().parents[2] / "packages"
EXTENSIBLE_IMAGES = {
    PACKAGES / "phlo-dagster/src/phlo_dagster/Dockerfile": (
        PACKAGES / "phlo-dagster/src/phlo_dagster/service.yaml",
        PACKAGES / "phlo-dagster/src/phlo_dagster/dagster-code.yaml",
        PACKAGES / "phlo-dagster/src/phlo_dagster/dagster-daemon.yaml",
    ),
    PACKAGES / "phlo-api/src/phlo_api/Dockerfile": (
        PACKAGES / "phlo-api/src/phlo_api/service.yaml",
    ),
}
DOCKERFILE = f"""FROM base@sha256:{"0" * 64} AS phlo-runtime-base
{STAGES_MARKER}

FROM phlo-runtime-base AS runtime
RUN echo core
{RUNTIME_MARKER}
USER app
"""


def _contribution(**changes: object) -> ImageBuildContribution:
    values: dict = {
        "name": "engine",
        "extension_points": ("phlo-runtime",),
        "stages": "FROM phlo-runtime-base AS engine-build\nRUN make engine",
        "runtime": "COPY --from=engine-build /engine /usr/local/bin/",
        "build_args": {"ENGINE_REF": "abc123"},
    }
    values.update(changes)
    return ImageBuildContribution(**values)


class _EntryPoint:
    def __init__(self, name: str, contributor) -> None:
        self.name = name
        self.value = f"pkg:{name}"
        self.contributor = contributor

    def load(self):
        return self.contributor


def _install(monkeypatch: pytest.MonkeyPatch, **contributors) -> None:
    monkeypatch.setattr(
        image_build_module,
        "entry_points",
        lambda group: [_EntryPoint(name, item) for name, item in contributors.items()],
    )


@pytest.mark.parametrize("dockerfile", sorted(EXTENSIBLE_IMAGES))
def test_published_images_name_no_package_and_offer_the_markers(dockerfile: Path) -> None:
    text = dockerfile.read_text()
    assert [line.strip() for line in text.splitlines()].count(STAGES_MARKER) == 1
    assert [line.strip() for line in text.splitlines()].count(RUNTIME_MARKER) == 1
    assert "AS phlo-runtime-base" in text and "AS phlo-build-context" in text
    assert "transform" not in text.lower()
    for manifest in EXTENSIBLE_IMAGES[dockerfile]:
        build = yaml.safe_load(manifest.read_text())["build"]
        assert build["extension_point"] == "phlo-runtime", manifest
        assert "local_args" not in build, manifest
        assert not [arg for arg in build.get("args", {}) if "TRANSFORM" in arg], manifest


def test_without_contributions_the_markers_leave_nothing() -> None:
    assert render_dockerfile(DOCKERFILE, []) == DOCKERFILE


def test_contributions_land_before_and_inside_the_runtime_stage() -> None:
    rendered = render_dockerfile(DOCKERFILE, [_contribution()])
    assert rendered.index("AS engine-build") < rendered.index("AS runtime")
    assert (
        rendered.index("RUN echo core")
        < rendered.index("COPY --from=engine-build")
        < rendered.index("USER app")
    )
    assert "# Contributed by engine." in rendered


def test_a_dockerfile_without_its_markers_is_refused() -> None:
    with pytest.raises(ValueError, match="phlo:image-build-runtime"):
        render_dockerfile(DOCKERFILE.replace(RUNTIME_MARKER, ""), [_contribution()])


@pytest.mark.parametrize(
    ("changes", "message"),
    [
        ({"name": "Engine"}, "kebab-case"),
        ({"extension_points": ()}, "no extension points"),
        ({"extension_points": "phlo-runtime"}, "no extension points"),
        ({"stages": "", "runtime": " "}, "adds nothing"),
        ({"runtime": RUNTIME_MARKER}, "markers"),
        ({"build_args": {"lower": "x"}}, "upper-case"),
        ({"build_args": {"REF": "${OTHER}"}}, "plain text"),
    ],
)
def test_contributions_are_validated(changes: dict, message: str) -> None:
    with pytest.raises(ValueError, match=message):
        _contribution(**changes)


def test_build_args_default_to_the_contribution_and_env_wins() -> None:
    assert contributed_build_args([_contribution()]) == {"ENGINE_REF": "${ENGINE_REF:-abc123}"}
    with pytest.raises(ValueError, match="ENGINE_REF"):
        contributed_build_args([_contribution(), _contribution(name="other")])


def test_discovery_skips_unused_and_fails_closed(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    seen: list[Path] = []

    def used(root: Path) -> ImageBuildContribution:
        seen.append(root)
        return _contribution()

    _install(monkeypatch, used=used, unused=lambda root: None)
    assert [item.name for item in image_build_contributions(tmp_path)] == ["engine"]
    assert seen == [tmp_path]

    def broken(root: Path) -> None:
        raise RuntimeError("boom")

    _install(monkeypatch, broken=broken)
    with pytest.raises(ValueError, match="'broken'.*boom"):
        image_build_contributions(tmp_path)
    _install(monkeypatch, wrong=lambda root: {"stages": "x"})
    with pytest.raises(ValueError, match="not ImageBuildContribution"):
        image_build_contributions(tmp_path)


def _service(tmp_path: Path, point: str | None = "phlo-runtime") -> ServiceDefinition:
    source = tmp_path / "pkg"
    source.mkdir(exist_ok=True)
    (source / "Dockerfile").write_text(DOCKERFILE)
    build: dict = {"context": ".", "dockerfile": "svc/Dockerfile", "args": {"KEEP": "1"}}
    if point:
        build["extension_point"] = point
    return ServiceDefinition(
        name="svc",
        description="test",
        image="ghcr.io/example/svc:1",
        build=build,
        files=[{"source": "Dockerfile", "dest": "svc/Dockerfile"}],
        source_path=source,
    )


@pytest.mark.parametrize(
    ("point", "contributors", "extended"),
    [
        ("phlo-runtime", {"used": lambda root: _contribution()}, True),
        ("phlo-runtime", {"unused": lambda root: None}, False),
        ("other-image", {"used": lambda root: _contribution()}, False),
        (None, {"used": lambda root: _contribution()}, False),
    ],
)
def test_only_an_extended_image_changes(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    point: str | None,
    contributors: dict,
    extended: bool,
) -> None:
    _install(monkeypatch, **contributors)
    service = _service(tmp_path, point)
    output = tmp_path / "project/.phlo"
    output.mkdir(parents=True)

    plan = prepare_service_files([service], output)
    plan.write()
    dockerfile = (output / "svc/Dockerfile").read_text()
    assert ("AS engine-build" in dockerfile) is extended
    assert (dockerfile == DOCKERFILE) is not extended

    compose = yaml.safe_load(
        ComposeGenerator(ServiceDiscovery()).generate_compose([service], output)
    )
    config = compose["services"]["svc"]
    # An extended image is built here: the published one lacks the contribution.
    assert (config["image"] == "ghcr.io/example/svc:1") is not extended
    assert (config.get("pull_policy") == "never") is extended
    expected = {"KEEP": "1", **({"ENGINE_REF": "${ENGINE_REF:-abc123}"} if extended else {})}
    assert config["build"]["args"] == expected
    assert "extension_point" not in config["build"]


def test_a_project_dockerfile_override_is_left_as_written(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    _install(monkeypatch, used=lambda root: _contribution())
    root = tmp_path / "project"
    (root / ".phlo").mkdir(parents=True)
    (root / "Dockerfile.mine").write_text("FROM scratch\n")
    plan = prepare_service_files(
        [_service(tmp_path)],
        root / ".phlo",
        user_overrides={
            "svc": {"files": {"svc/Dockerfile": {"source": "Dockerfile.mine", "mode": "replace"}}}
        },
    )
    assert plan.files["svc/Dockerfile"][1] == b"FROM scratch\n"


def _generated(service: ServiceDefinition, output: Path, env: dict[str, str]) -> dict:
    output.mkdir(parents=True, exist_ok=True)
    compose = ComposeGenerator(ServiceDiscovery()).generate_compose(
        [service], output, env_values=env
    )
    return yaml.safe_load(compose)["services"]["svc"]


def test_a_phlo_from_git_builds_its_images_and_pulls_none(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    _install(monkeypatch)
    service = _service(tmp_path)
    service.build["holds_phlo"] = True
    output = tmp_path / "project/.phlo"

    release = _generated(service, output, {})
    assert release["image"] == "ghcr.io/example/svc:1"
    assert "pull_policy" not in release

    env = {"PHLO_GIT_COMMIT": "abc"}
    first = _generated(service, output, env)
    assert first["image"].startswith("${COMPOSE_PROJECT_NAME:-phlo}/svc:${PHLO_GIT_COMMIT}-")
    assert first["pull_policy"] == "never"
    assert first["build"]["dockerfile"] == "svc/Dockerfile"
    assert "holds_phlo" not in first["build"]

    # What goes into the image names it, so a change builds it again.
    assert _generated(service, output, {**env, "OTHER": "2"})["image"] == first["image"]
    assert _generated(service, output, {**env, "KEEP": "2"})["image"] != first["image"]
    _install(monkeypatch, used=lambda root: _contribution())
    assert _generated(service, output, env)["image"] != first["image"]


def test_an_extended_image_of_a_release_is_built_again_when_something_is_added(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    service, output = _service(tmp_path), tmp_path / "project/.phlo"
    _install(monkeypatch, used=lambda root: _contribution())
    one = _generated(service, output, {})
    more = _contribution(name="more", build_args={}, runtime="RUN install more")
    _install(monkeypatch, used=lambda root: _contribution(), more=lambda root: more)
    two = _generated(service, output, {})
    assert one["image"].startswith("${COMPOSE_PROJECT_NAME:-phlo}/svc:")
    # Compose builds only an image that it does not have, so the name has to change.
    assert one["image"] != two["image"]
    # A setting that a package reads in its build changes what is built too.
    assert _generated(service, output, {"ENGINE_REF": "def456"})["image"] != two["image"]


def test_an_image_without_phlo_is_pulled_whatever_phlo_is(tmp_path: Path) -> None:
    config = _generated(_service(tmp_path), tmp_path / "project/.phlo", {"PHLO_GIT_COMMIT": "abc"})
    assert config["image"] == "ghcr.io/example/svc:1"


@pytest.mark.integration
def test_every_image_that_offers_the_runtime_point_holds_phlo() -> None:
    services = ServiceDiscovery().discover().values()
    offered = {s.name for s in services if (s.build or {}).get("extension_point")}
    marked = {s.name for s in services if (s.build or {}).get("holds_phlo")}
    assert offered <= marked
    assert {"phlo-api", "dagster", "observatory"} <= marked


@pytest.mark.parametrize(
    ("record", "expected"),
    [
        (None, {}),
        ('{"url": "file:///src/phlo", "dir_info": {"editable": true}}', {}),
        (
            '{"url": "https://example.com/phlo", '
            '"vcs_info": {"vcs": "git", "commit_id": "abc", "requested_revision": "main"}}',
            {
                "PHLO_GIT_SOURCE": "git+https://example.com/phlo@abc",
                "PHLO_GIT_COMMIT": "abc",
            },
        ),
    ],
)
def test_the_build_source_is_the_commit_that_phlo_came_from(
    monkeypatch: pytest.MonkeyPatch, record: str | None, expected: dict[str, str]
) -> None:
    class Installed:
        def read_text(self, name: str) -> str | None:
            assert name == "direct_url.json"
            return record

    monkeypatch.setattr(git_source.metadata, "distribution", lambda _name: Installed())
    assert git_source.git_source_env() == expected


def test_settings_of_a_backup_name_the_installed_phlo_again(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    now = {"PHLO_GIT_COMMIT": "bbb", "PHLO_GIT_SOURCE": "git+https://x@bbb"}
    monkeypatch.setattr(git_source, "git_source_env", lambda: now)
    defaults = tmp_path / "overrides/.env"
    defaults.parent.mkdir()
    defaults.write_text("PORT=1\nPHLO_GIT_COMMIT=aaa\n")
    (tmp_path / "docker-compose.yml").write_text("image: x:${PHLO_GIT_COMMIT}\n")
    git_source.use_installed_phlo(tmp_path)
    assert defaults.read_text() == "PORT=1\nPHLO_GIT_COMMIT=bbb\n"
