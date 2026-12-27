#!/usr/bin/env python3
"""Generate the package-bundled plugin registry from canonical authoring data.

The ``tool`` of a service is written in its own ``service.yaml`` and copied into the
registry, so a project can offer a tool whose package it has not installed yet.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CANONICAL_REGISTRY = ROOT / "registry" / "plugins.json"
BUNDLED_REGISTRY = ROOT / "src" / "phlo" / "plugins" / "registry_data.json"


def tool_cards() -> dict[str, dict[str, str]]:
    """The ``tool`` block of every first-party service that has one, by service name."""
    from phlo.yaml_reader import load_yaml

    cards = {}
    for path in sorted((ROOT / "packages").glob("*/src/*/*.yaml")):
        manifest = load_yaml(path.read_text(encoding="utf-8"))
        if isinstance(manifest, dict) and "tool" in manifest:
            cards[manifest["name"]] = manifest["tool"]
    return cards


def generate() -> str:
    """Canonical registry content, with the current tool of every service in it."""
    registry = json.loads(CANONICAL_REGISTRY.read_text(encoding="utf-8"))
    cards = tool_cards()
    for name, plugin in registry["plugins"].items():
        # A package that runs no service has its card only here.
        if not plugin.get("tool", {}).get("only_package"):
            plugin.pop("tool", None)
        if name in cards:
            plugin["tool"] = cards[name]
    text = json.dumps(registry, indent=2, ensure_ascii=False) + "\n"
    # The lists hold a few short words: each stays on one line.
    return re.sub(r"\[\s+([^\[\]{}]*?)\s+\]", lambda m: f"[{_one_line(m[1])}]", text)


def _one_line(text: str) -> str:
    return re.sub(r"\n\s+", " ", text)


def main() -> int:
    """Write generated registry data, or verify that it is current."""
    parser = argparse.ArgumentParser()
    parser.add_argument("--check", action="store_true", help="fail when generated data is stale")
    args = parser.parse_args()
    generated = generate()

    for path in (CANONICAL_REGISTRY, BUNDLED_REGISTRY):
        if not args.check:
            path.write_text(generated, encoding="utf-8")
        elif path.read_text(encoding="utf-8") != generated:
            print(f"{path.relative_to(ROOT)} is stale; run {Path(__file__).name}.")
            return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
