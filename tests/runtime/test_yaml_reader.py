"""phlo reads YAML through libyaml and still refuses anything but plain values."""

import re
from pathlib import Path

import pytest
import yaml

from phlo.yaml_reader import load_yaml

ROOT = Path(__file__).resolve().parents[2]


def test_service_definitions_read_the_same_as_with_pyyaml() -> None:
    files = sorted(ROOT.glob("packages/*/src/**/service.yaml"))
    assert files
    for path in files:
        text = path.read_text(encoding="utf-8")
        assert load_yaml(text) == yaml.safe_load(text), path


def test_python_objects_are_refused() -> None:
    with pytest.raises(yaml.YAMLError):
        load_yaml("!!python/object/apply:os.getcwd []")


def test_product_code_uses_the_fast_reader() -> None:
    slow = re.compile(r"\byaml\.(safe_load|load|full_load)\(")
    allowed = ROOT / "src/phlo/yaml_reader.py"
    found = [
        str(path.relative_to(ROOT))
        for source in [ROOT / "src", *ROOT.glob("packages/*/src")]
        for path in source.rglob("*.py")
        if path != allowed and slow.search(path.read_text(encoding="utf-8"))
    ]
    assert found == []
