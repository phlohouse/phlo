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
        ({"state_paths": ".engine"}, "tuple of paths"),
        ({"state_paths": ("/var/engine",)}, "relative directory"),
        ({"state_paths": ("../engine",)}, "relative directory"),
        ({"state_paths": (".",)}, "relative directory"),
        ({"state_paths": ("a,b",)}, "relative directory"),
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
    assert ("image" in config) is not extended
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


def test_contributed_state_paths_become_the_backup_state_label(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    _install(
        monkeypatch,
        used=lambda root: _contribution(state_paths=(".phlo/engine", "ws/.phlo/engine")),
    )
    service = _service(tmp_path)
    output = tmp_path / "project/.phlo"
    output.mkdir(parents=True)

    compose = yaml.safe_load(
        ComposeGenerator(ServiceDiscovery()).generate_compose([service], output)
    )

    labels = compose["services"]["svc"]["labels"]
    assert labels["phlo.backup.state"] == ".phlo/engine,ws/.phlo/engine"


def test_no_state_label_without_state_paths(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    _install(monkeypatch, used=lambda root: _contribution())
    service = _service(tmp_path)
    output = tmp_path / "project/.phlo"
    output.mkdir(parents=True)

    compose = yaml.safe_load(
        ComposeGenerator(ServiceDiscovery()).generate_compose([service], output)
    )

    assert "phlo.backup.state" not in (compose["services"]["svc"].get("labels") or {})


def test_compose_and_backup_agree_on_the_state_label() -> None:
    from phlo.backup.capabilities import STATE_LABEL as BACKUP_LABEL
    from phlo.plugins.base.image_build import STATE_LABEL

    assert STATE_LABEL == BACKUP_LABEL == "phlo.backup.state"
