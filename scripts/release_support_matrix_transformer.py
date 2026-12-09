#!/usr/bin/env python3
"""Run support-matrix generation as a ReleaseX transformer."""

from __future__ import annotations

import json
import sys
from pathlib import Path

sys.dont_write_bytecode = True

# reason: generate_reference_docs sits beside this script and is imported after setting bytecode off.
from generate_reference_docs import package_support_docs, support_docs, write_outputs  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]


def main() -> None:
    plan = json.load(sys.stdin)
    if not isinstance(plan, dict) or plan.get("schema_version") != 1:
        raise ValueError("unsupported ReleaseX workspace plan")

    rendered: dict[Path, str] = {}
    for name, builder in (
        ("support-matrix", support_docs),
        ("package-support", package_support_docs),
    ):
        data, markdown = builder(ROOT)
        rendered[ROOT / f"docs/reference/{name}.md"] = markdown
        rendered[ROOT / f"docs/reference/generated/{name}.json"] = (
            json.dumps(data, indent=2, sort_keys=True, ensure_ascii=False) + "\n"
        )
    changed = write_outputs(rendered, check=False)
    print(
        json.dumps(
            {
                "schema_version": 1,
                "changed_files": sorted(str(path.relative_to(ROOT)) for path in changed),
            }
        )
    )


if __name__ == "__main__":
    main()
