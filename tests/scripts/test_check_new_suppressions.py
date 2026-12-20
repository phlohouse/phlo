"""Verify suppression checker requires inline reasons for Python and TypeScript suppressions."""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))
import check_new_suppressions


def test_typescript_suppressions_require_reason(tmp_path: Path) -> None:
    ts_file = tmp_path / "src" / "example.ts"
    ts_file.parent.mkdir(parents=True)
    ts_file.write_text(
        "// @ts-ignore\n"
        "const a = 1\n"
        "// @ts-expect-error // reason: upstream typing bug\n"
        "const b = 2\n"
        "// @ts-nocheck\n",
        encoding="utf-8",
    )
    diff = (
        "+++ b/src/example.ts\n"
        "@@ -0,0 +1,5 @@\n"
        "+// @ts-ignore\n"
        "+const a = 1\n"
        "+// @ts-expect-error // reason: upstream typing bug\n"
        "+const b = 2\n"
        "+// @ts-nocheck\n"
    )
    violations = check_new_suppressions.added_suppressions(diff, tmp_path)
    assert len(violations) == 2
    assert any("@ts-ignore" in v for v in violations)
    assert any("@ts-nocheck" in v for v in violations)
    assert not any("@ts-expect-error" in v for v in violations)
