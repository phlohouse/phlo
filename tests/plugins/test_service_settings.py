"""The variables of the bundled services change what they say they change."""

import re
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]


def _service_files() -> list[Path]:
    files = (ROOT / "packages").glob("*/src/*/*.yaml")
    return [
        path
        for path in files
        if isinstance(document := yaml.safe_load(path.read_text()), dict)
        and {"name", "env_vars"} <= document.keys()
    ]


@pytest.mark.parametrize(
    "path", _service_files(), ids=lambda path: f"{path.parent.name}/{path.stem}"
)
def test_a_default_made_of_other_variables_is_not_fixed_in_the_defaults_file(path: Path) -> None:
    """`.phlo/overrides/.env` holds the defaults, and a value there wins over `${NAME:-...}`.

    With a fixed address there, changing the port that it contains changes
    the published port and not the address.
    """
    text = path.read_text()
    for name, variable in yaml.safe_load(text)["env_vars"].items():
        made_of_others = re.search(rf"\$\{{{name}:-[^}}]*\$\{{", text)
        assert not (made_of_others and variable.get("default")), name


_STORAGE_SETTINGS = {
    "ICEBERG_S3_REGION",
    "ICEBERG_WAREHOUSE_PATH",
    "PHLO_WORKFLOWS_PATH",
    "S3_PATH_STYLE_ACCESS",
    "TRINO_CATALOG",
}


def _environments(value: object) -> list[dict[str, object]]:
    """Every `environment` mapping in a service file, at any depth."""
    if isinstance(value, dict):
        own = [value["environment"]] if isinstance(value.get("environment"), dict) else []
        return own + [found for item in value.values() for found in _environments(item)]
    if isinstance(value, list):
        return [found for item in value for found in _environments(item)]
    return []


@pytest.mark.parametrize(
    "package", ["phlo-airflow", "phlo-api", "phlo-dagster", "phlo-nessie", "phlo-trino"]
)
def test_containers_follow_the_storage_settings_of_the_project(package: str) -> None:
    """A fixed value in one container moves the warehouse for the others only."""
    checked = 0
    for path in (ROOT / "packages" / package / "src").glob("*/*.yaml"):
        for environment in _environments(yaml.safe_load(path.read_text())):
            for name in _STORAGE_SETTINGS & environment.keys():
                assert str(environment[name]).startswith(f"${{{name}:-"), f"{path.name}: {name}"
                checked += 1
            for name, value in environment.items():
                if name.endswith("warehouse.location"):
                    assert "${ICEBERG_WAREHOUSE_PATH:-" in str(value), path.name
                    checked += 1
    assert checked
