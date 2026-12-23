"""The quick package readers agree with importlib.metadata, and notice installs."""

import os
import sys
from importlib import metadata

from phlo.installed_packages import entry_points, installed_packages, installed_phlo_packages


def _install(directory, name, version, group=None):
    info = directory / f"{name.replace('-', '_')}-{version}.dist-info"
    info.mkdir()
    (info / "METADATA").write_text(f"Metadata-Version: 2.4\nName: {name}\nVersion: {version}\n")
    if group:
        (info / "entry_points.txt").write_text(f"[{group}]\nsample = {name}:value\n")


def test_names_and_versions_match_the_full_metadata() -> None:
    expected: dict[str, str] = {}
    for distribution in metadata.distributions():
        expected.setdefault(distribution.metadata["Name"], distribution.version)
    assert installed_packages() == expected
    ours = {k: v for k, v in expected.items() if k == "phlo" or k.startswith("phlo-")}
    assert installed_phlo_packages() == ours


def test_the_copy_that_python_imports_decides_the_version(tmp_path, monkeypatch) -> None:
    for name, version in (("first", "1.0"), ("second", "2.0")):
        (tmp_path / name).mkdir()
        _install(tmp_path / name, "phlo-sample", version)
    monkeypatch.setattr(sys, "path", [str(tmp_path / "first"), str(tmp_path / "second")])
    assert installed_packages() == {"phlo-sample": "1.0"}


def test_entry_points_of_a_package_installed_meanwhile_are_found(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(sys, "path", [str(tmp_path)])
    os.utime(tmp_path, ns=(1, 1))
    assert not entry_points(group="phlo.sample")
    _install(tmp_path, "phlo-sample", "1.0", "phlo.sample")
    assert [entry.value for entry in entry_points(group="phlo.sample")] == ["phlo-sample:value"]
