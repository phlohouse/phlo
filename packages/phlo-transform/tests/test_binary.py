"""Binary discovery, invocation, and verified installation."""

from __future__ import annotations

from pathlib import Path

import pytest
from phlo.cache_folders import is_cache
from phlo.exceptions import PhloCapabilitySetupError

from phlo_transform import binary as binary_module
from phlo_transform.binary import (
    binary_name,
    downloaded_binary,
    find_binary,
    install_binary,
    require_binary,
    run_cli,
)
from phlo_transform.settings import TransformSettings

ELF = b"\x7fELF\x02\x01\x01\x00"
MACH_O = b"\xcf\xfa\xed\xfe\x07\x00\x00\x01"


def test_find_binary_precedence(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("PHLO_TRANSFORM_BIN", raising=False)
    monkeypatch.setattr(binary_module.platform, "system", lambda: "Linux")
    installed = downloaded_binary(tmp_path)
    installed.parent.mkdir(parents=True)
    installed.write_bytes(ELF)
    # What an older phlo installed under a name without a revision is left alone.
    (installed.parent / binary_name()).write_bytes(ELF)

    assert find_binary(tmp_path, TransformSettings(_project_root=tmp_path)) == installed
    assert is_cache(installed.parent)  # So that no backup copies it.

    configured = tmp_path / "custom-bin"
    configured.write_text("#!/bin/sh\n")
    monkeypatch.setenv("PHLO_TRANSFORM_BIN", str(configured))
    assert find_binary(tmp_path, TransformSettings(_project_root=tmp_path)) == configured


def test_find_binary_falls_back_to_path(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("PHLO_TRANSFORM_BIN", raising=False)
    on_path = tmp_path / "path-bin"
    on_path.write_bytes(ELF)
    monkeypatch.setattr(binary_module.platform, "system", lambda: "Linux")
    monkeypatch.setattr(binary_module.shutil, "which", lambda name: str(on_path))

    assert find_binary(tmp_path, TransformSettings(_project_root=tmp_path)) == on_path


def test_a_host_binary_for_another_os_does_not_shadow_the_image_engine(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A macOS .phlo/bin seen through the project mount in a Linux container is skipped."""
    monkeypatch.delenv("PHLO_TRANSFORM_BIN", raising=False)
    host = tmp_path / ".phlo" / "bin" / binary_name()
    host.parent.mkdir(parents=True)
    host.write_bytes(MACH_O)
    image = tmp_path / "usr-local-bin"
    image.write_bytes(ELF)
    monkeypatch.setattr(binary_module.platform, "system", lambda: "Linux")
    monkeypatch.setattr(binary_module.shutil, "which", lambda name: str(image))

    assert find_binary(tmp_path, TransformSettings(_project_root=tmp_path)) == image


def test_install_from_source_needs_cargo(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(binary_module.shutil, "which", lambda name: None)
    with pytest.raises(PhloCapabilitySetupError, match="needs Rust's cargo"):
        binary_module.install_from_source(tmp_path, TransformSettings(_project_root=tmp_path))


def test_install_from_source_builds_the_pinned_revision(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    seen: list[list[str]] = []

    def fake_run(command, check):
        seen.append(command)
        root = Path(command[command.index("--root") + 1])
        (root / "bin").mkdir(parents=True)
        (root / "bin" / binary_name()).write_bytes(ELF)
        return binary_module.subprocess.CompletedProcess(command, 0)

    monkeypatch.setattr(binary_module.shutil, "which", lambda name: "/usr/bin/cargo")
    monkeypatch.setattr(binary_module.subprocess, "run", fake_run)

    built = binary_module.install_from_source(tmp_path, TransformSettings(_project_root=tmp_path))

    assert built == downloaded_binary(tmp_path)
    assert built.read_bytes() == ELF
    assert seen[0][seen[0].index("--rev") + 1] == binary_module.ENGINE_REVISION
    assert seen[0][seen[0].index("--git") + 1] == binary_module.SOURCE_REPOSITORY


def _nothing_installed(monkeypatch: pytest.MonkeyPatch, *, container: bool) -> list[Path]:
    """Hide every engine and record where one would be downloaded to."""
    targets: list[Path] = []

    def download(repository: str, digest: str, executable: str, target: Path) -> Path:
        targets.append(target)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(ELF)
        return target

    monkeypatch.delenv("PHLO_TRANSFORM_BIN", raising=False)
    monkeypatch.setattr(binary_module.platform, "system", lambda: "Linux")
    monkeypatch.setattr(binary_module.shutil, "which", lambda name: None)
    monkeypatch.setattr(binary_module, "inside_container", lambda: container)
    monkeypatch.setattr(binary_module, "download_engine", download)
    return targets


def test_the_first_use_downloads_the_pinned_engine_once(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    targets = _nothing_installed(monkeypatch, container=False)
    settings = TransformSettings(_project_root=tmp_path)

    first = require_binary(tmp_path, settings)

    assert first == downloaded_binary(tmp_path)
    assert binary_module.ENGINE_REVISION[:12] in first.name
    assert require_binary(tmp_path, settings) == first
    assert install_binary(tmp_path) == first
    assert targets == [first]
    install_binary(tmp_path, force=True)
    assert targets == [first, first]


@pytest.mark.parametrize("configured", [True, False])
def test_a_missing_engine_is_an_error_in_the_stack_or_when_configured(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, configured: bool
) -> None:
    targets = _nothing_installed(monkeypatch, container=not configured)
    if configured:
        monkeypatch.setenv("PHLO_TRANSFORM_BIN", str(tmp_path / "nowhere"))

    with pytest.raises(PhloCapabilitySetupError, match="executable is missing") as error:
        require_binary(tmp_path, TransformSettings(_project_root=tmp_path))

    assert targets == []
    assert any(
        "phlo transform install" in suggestion for suggestion in error.value.suggestions or []
    )


def test_run_cli_reports_missing_executable(tmp_path: Path) -> None:
    settings = TransformSettings(_project_root=tmp_path)
    missing = tmp_path / "missing-binary"

    with pytest.raises(PhloCapabilitySetupError, match="executable not found"):
        run_cli(missing, ["check"], settings=settings, root=tmp_path)


def test_private_credentials_reach_subprocess_but_not_logs_or_invocation(tmp_path, monkeypatch):
    from types import SimpleNamespace

    captured = {}
    messages = []

    def invoke(command, **kwargs):
        captured.update(command=command, environment=kwargs["env"])
        return SimpleNamespace(returncode=0, stdout="{}", stderr="")

    monkeypatch.setattr(binary_module.subprocess, "run", invoke)
    monkeypatch.setattr(
        binary_module.logger, "debug", lambda *args, **kwargs: messages.append(kwargs)
    )
    result = run_cli(
        tmp_path / "engine",
        ["plan", "--trino-password", "argv-secret", "--nessie-token=token-secret"],
        settings=TransformSettings(),
        root=tmp_path,
        environment={"PHLO_TRINO_PASSWORD": "environment-secret"},
    )
    assert captured["environment"]["PHLO_TRINO_PASSWORD"] == "environment-secret"
    assert "argv-secret" in captured["command"]
    assert "argv-secret" not in str(messages) + str(result)
    assert "token-secret" not in str(messages) + str(result)
    assert "environment-secret" not in str(messages) + str(result)


def test_timeout_exception_and_cause_redact_command_credentials(tmp_path, monkeypatch):
    def invoke(command, **kwargs):
        raise binary_module.subprocess.TimeoutExpired(command, 1)

    monkeypatch.setattr(binary_module.subprocess, "run", invoke)
    with pytest.raises(PhloCapabilitySetupError) as caught:
        run_cli(
            tmp_path / "engine",
            ["plan", "--trino-password=private-secret"],
            settings=TransformSettings(),
            root=tmp_path,
        )
    assert "private-secret" not in str(caught.value)
    assert "private-secret" not in str(caught.value.__cause__)
