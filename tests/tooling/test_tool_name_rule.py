"""Keep the tool names that ast-grep looks for in step with phlo's packages."""

from __future__ import annotations

import re
from pathlib import Path

from phlo.yaml_reader import load_yaml

ROOT = Path(__file__).resolve().parents[2]

# Packages that are a part of phlo, or whose name is also that of something else.
NOT_A_TOOL_NAME = {
    *(
        "alerting",
        "api",
        "catalog-plugin",
        "core-plugins",
        "files",
        "lineage",
        "mcp",
        "monitor",
        "observatory",
    ),
    *("observatory-example", "observe-plugin", "reports", "stencil", "testing"),
    *("azure", "gcs", "postgres", "s3"),
    "oauth2-proxy",  # phlo's sign-in service, which is not swapped
}


def test_every_tool_package_is_in_the_rule() -> None:
    rule = load_yaml(
        (ROOT / "tests/tooling/ast-grep/rules/no-tool-name-check.yml").read_text(encoding="utf-8")
    )
    names = re.compile(rule["rule"]["has"]["regex"])
    packages = {path.parent.name for path in ROOT.glob("packages/*/pyproject.toml")}
    missed = {
        name
        for name in packages
        if not names.search(f'"{name}"') and name.removeprefix("phlo-") not in NOT_A_TOOL_NAME
    }
    assert not missed, "add these to no-tool-name-check.yml, or to NOT_A_TOOL_NAME"
