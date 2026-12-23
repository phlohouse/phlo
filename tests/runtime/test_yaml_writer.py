"""phlo writes YAML through libyaml, with the same meaning PyYAML gives it."""

import re
from enum import StrEnum
from pathlib import Path

import pytest
import yaml

from phlo.yaml_reader import load_yaml
from phlo.yaml_writer import dump_yaml

ROOT = Path(__file__).resolve().parents[2]


def test_service_definitions_survive_being_written() -> None:
    files = sorted(ROOT.glob("packages/*/src/**/service.yaml"))
    assert files
    for path in files:
        definition = load_yaml(path.read_text(encoding="utf-8"))
        written = dump_yaml(definition)
        assert yaml.safe_load(written) == definition, path
        assert list(yaml.safe_load(written)) == list(definition), path


def test_values_that_are_not_plain_are_refused() -> None:
    class Colour(StrEnum):
        RED = "red"

    with pytest.raises(yaml.YAMLError):
        dump_yaml({"colour": Colour.RED})


def test_product_code_uses_the_one_writer() -> None:
    slow = re.compile(r"\byaml\.(safe_dump|dump)(_all)?\(")
    allowed = ROOT / "src/phlo/yaml_writer.py"
    found = [
        str(path.relative_to(ROOT))
        for source in [ROOT / "src", *ROOT.glob("packages/*/src")]
        for path in source.rglob("*.py")
        if path != allowed and slow.search(path.read_text(encoding="utf-8"))
    ]
    assert found == []
