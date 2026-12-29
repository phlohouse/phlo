#!/usr/bin/env python3
"""Fail when a word that Phlo no longer uses comes back.

The words are in docs/contributing/domain-vocabulary.md, and ADR 0223 says why.
Another tool's own word is fine: BigQuery has datasets and GitHub has workflows.
"""

from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

# What people and project code read: the old name, and what to write.
RETIRED = (
    (re.compile(r"\bphlo materiali[sz]e\b"), "phlo run"),
    (re.compile(r"phlo(?:_bin)?(?:[\"'],|\(\[|, \[?)\s*[\"']materialize[\"']"), "phlo run"),
    (re.compile(r"\bphlo workflow\b"), "phlo pipeline"),
    (re.compile(r"\bphlo dataset\b"), "phlo products"),
    (re.compile(r"\bworkflows/(?!\*|[\w.-]+\.(?:lock\.)?ya?ml)"), "domains/<name>/"),
    (re.compile(r"\bworkflow[- ](?:wizard|module|path|folder)s?\b", re.I), "pipeline or domain"),
    (re.compile(r"\b(?:your|our) workflows?\b", re.I), "pipeline, domain or job"),
    (re.compile(r"\bdataset\.(?:query|read|write|publish)\b"), "table.<permission>"),
    (re.compile(r"\bPHLO_WORKFLOWS?_\w+"), "the PHLO_DOMAINS_ or PHLO_PIPELINE_ setting"),
    (re.compile(r"/(?:datasets|pipelines)/\$\w+"), "/data-products or /jobs"),
    (re.compile(r"\{base\}/pipelines\b"), "/jobs"),
    (re.compile(r"\bphlo\.dataset(?:_\w+)?\b"), "phlo.data_product"),
    (re.compile(r"\bpipelines\.<\w+>"), "settings.<name>"),
)

SUFFIXES = {
    *(".py", ".md", ".mdx", ".ts", ".tsx", ".yaml", ".yml", ".toml", ".go", ".sql", ".template"),
    *(".sh", ".mjs"),
}

# Files that have to name the old words: they move old projects, record why, or
# are history. The rest of .github is GitHub's own workflows.
EXEMPT = (
    ".agents/",
    ".github/",
    "CHANGELOG.md",
    "RELEASING.md",
    "changes/",
    "docs/architecture/decisions/",
    "docs/contributing/agent-automation.md",
    "docs/contributing/ci.md",
    "docs/contributing/domain-vocabulary.md",
    "docs/guides/upgrade-phlo.md",
    "docs/reference/cli.md",
    "docs/reference/http-api.md",
    "docs/reference/project-layout.md",
    "scripts/check_vocabulary.py",
    "scripts/generate_reference_docs.py",
    "scripts/select_optional_lanes.py",
    "scripts/wait_for_required_check.py",
    "src/phlo/cli/commands/migrate.py",
    "src/phlo/codemods/",
    "src/phlo/project_layout.py",
    "scripts/release_observatory_acceptance.py",
    "scripts/release_upgrade_acceptance.py",
    "tests/codemods/",
    "tests/upgrade/test_upgrade_engine.py",
    "tests/scripts/",
    "tests/tooling/",
)


# Most files have none of these, which is quick to see.
HINT = re.compile(r"workflow|materiali|dataset|/pipelines|pipelines\.<", re.I)


def retired_words(text: str) -> list[tuple[int, str, str]]:
    """Return the line, the old word and what to write, for each old word in a text."""
    if not HINT.search(text):
        return []
    return [
        (number, match.group(0), instead)
        for number, line in enumerate(text.splitlines(), 1)
        if ".github" not in line and "/actions/" not in line
        for pattern, instead in RETIRED
        for match in pattern.finditer(line)
    ]


def main() -> int:
    """Check every file that Git knows or could add."""
    listed = subprocess.run(
        ["git", "ls-files", "-co", "--exclude-standard"],
        cwd=ROOT,
        check=True,
        capture_output=True,
        text=True,
    ).stdout.splitlines()
    found = 0
    for name in listed:
        path = ROOT / name
        if path.suffix not in SUFFIXES or name.startswith(EXEMPT) or not path.is_file():
            continue
        for number, word, instead in retired_words(path.read_text(encoding="utf-8")):
            found += 1
            print(f"{name}:{number}: '{word}' is now {instead}", file=sys.stderr)
    if found:
        print("The words are in docs/contributing/domain-vocabulary.md", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
