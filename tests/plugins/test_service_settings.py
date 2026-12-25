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
