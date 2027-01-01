#!/usr/bin/env python3
"""Fail when a word that phlo no longer uses comes back.

The words are in docs/contributing/domain-vocabulary.md. ADR 0223 and ADR 0224 say why.
Another tool's own word is fine: BigQuery has datasets and GitHub has workflows.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CACHE_PATH = ROOT / ".import_linter_cache/vocab_v1.json"

# What people and project code read: the old name, and what to write.
RETIRED = (
    (re.compile(r"\bphlo materiali[sz]e\b"), "phlo run"),
    (re.compile(r"phlo(?:_bin)?(?:[\"'],|\(\[|, \[?)\s*[\"']materialize[\"']"), "phlo run"),
    (re.compile(r"\bphlo workflow\b"), "phlo pipeline"),
    (re.compile(r"\bphlo dataset\b"), "phlo products"),
    (re.compile(r"\bworkflows/(?!\*|[\w.-]+\.(?:lock\.)?ya?ml)"), "domains/<name>/"),
    (
        re.compile(r"\bworkflow[- ](?:wizard|module|path|folder)s?\b", re.IGNORECASE),
        "pipeline or domain",
    ),
    (re.compile(r"\b(?:your|our) workflows?\b", re.IGNORECASE), "pipeline, domain or job"),
    (re.compile(r"\bdataset\.(?:query|read|write|publish)\b"), "table.<permission>"),
    (re.compile(r"\bPHLO_WORKFLOWS?_\w+"), "the PHLO_DOMAINS_ or PHLO_PIPELINE_ setting"),
    (re.compile(r"/(?:datasets|pipelines)/\$\w+"), "/data-products or /jobs"),
    (re.compile(r"\{base\}/pipelines\b"), "/jobs"),
    (re.compile(r"\bphlo\.dataset(?:_\w+)?\b"), "phlo.data_product"),
    (re.compile(r"\bpipelines\.<\w+>"), "settings.<name>"),
    (re.compile(r"\bphlo plugins? (?:list|search|inspect|install|update)\b"), "phlo packages"),
    (re.compile(r"\bwap (?:approve|reject)\b.*--candidate\b"), "--copy"),
    (re.compile(r"\bwap settle\b.*--(?:not-)?published\b"), "--live or --not-live"),
    (re.compile(r"\bphlo infrastructure\b", re.IGNORECASE), "the project's services"),
    (
        re.compile(r"\b(?:the|your|this|whole) lake\b(?! stack)", re.IGNORECASE),
        "lakehouse, or a lake",
    ),
    (re.compile(r"\bWrite-Audit-Publish\b"), "write-audit-publish"),
    (re.compile(r"\bAsk phlo\b"), "Flo, or Ask Flo on a button"),
    # Headers and the markers in generated files are read by programs.
    (re.compile(r"(?<![\w-])Phlo(?![\w-]| shared layout)"), "phlo"),
)

# Only in sentences: code and commands say catalog.
PROSE_RETIRED = (
    (re.compile(r"\b(?:the|a|your|its|this|each) catalogs?\b", re.IGNORECASE), "catalogue"),
)
NOT_PROSE = re.compile(r"`[^`]*`|\]\([^)]*\)|<[^>]+>")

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
    "changes/",
    "docs/architecture/decisions/",
    "docs/contributing/agent-automation.md",
    "docs/contributing/ci.md",
    "docs/contributing/cla.md",
    "docs/contributing/domain-vocabulary.md",
    "docs/contributing/releasing.md",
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

# Prose inside an exempt folder that is checked all the same.
CHECKED = {".github/CONTRIBUTING.md", ".github/SECURITY.md"}

# The databases of projects hold the checksums of these, so they can't change.
RELEASED_SQL = re.compile(r"/sql/\w+\.sql$")

# Most files have none of these, which is quick to see.
HINT = re.compile(
    r"workflow|materiali|dataset|/pipelines|pipelines\.<|plugins? [lsiu]|\bwap |infrastructure"
    r"| lake\b|write-audit| catalog|ask phlo|(?-i:\bPhlo\b)",
    re.IGNORECASE,
)


def _combine_patterns(patterns: tuple[tuple[re.Pattern[str], str], ...]) -> re.Pattern[str]:
    """Build one alternation regex for fast-path rejection while preserving per-pattern flags."""
    parts = [
        f"(?i:{pattern.pattern})" if pattern.flags & re.IGNORECASE else f"(?:{pattern.pattern})"
        for pattern, _ in patterns
    ]
    return re.compile("|".join(parts))


_RETIRED_COMBINED = _combine_patterns(RETIRED)
_PROSE_COMBINED = _combine_patterns(PROSE_RETIRED)


def _sentences(text: str) -> str:
    """Blank out the code blocks, code spans and addresses of a Markdown text."""
    lines, code = [], False
    for line in text.splitlines():
        fence = line.lstrip().startswith(("```", "~~~"))
        lines.append("" if code or fence or line.startswith("    ") else NOT_PROSE.sub("``", line))
        code ^= fence
    return "\n".join(lines)


def _found(
    text: str,
    retired: tuple[tuple[re.Pattern[str], str], ...],
    combined: re.Pattern[str] | None = None,
) -> list[tuple[int, str, str]]:
    if combined is not None and not combined.search(text):
        return []
    lines = text.splitlines()
    found = []
    for pattern, instead in retired:
        for match in pattern.finditer(text):
            number = text.count("\n", 0, match.start()) + 1
            line = lines[number - 1]
            if ".github" not in line and "/actions/" not in line:
                found.append((number, match.group(0), instead))
    return found


def retired_words(text: str, *, prose: bool = False) -> list[tuple[int, str, str]]:
    """Return the line, the old word and what to write, for each old word in a text."""
    if not HINT.search(text):
        return []
    found = _found(text, RETIRED, _RETIRED_COMBINED)
    if prose:
        found += _found(_sentences(text), PROSE_RETIRED, _PROSE_COMBINED)
    return sorted(found)


def _check_file(name: str) -> list[str]:
    path = ROOT / name
    if not path.is_file():
        return []
    hits = retired_words(path.read_text(encoding="utf-8"), prose=path.suffix == ".md")
    return [f"{name}:{number}: '{word}' is now {instead}" for number, word, instead in hits]


def _load_vocab_cache(script_sig: list[int]) -> dict[str, list]:
    try:
        data = json.loads(CACHE_PATH.read_text(encoding="utf-8"))
        if isinstance(data, dict) and data.get("script") == script_sig:
            entries = data.get("files")
            return entries if isinstance(entries, dict) else {}
    except (OSError, json.JSONDecodeError):
        pass
    return {}


def _save_vocab_cache(script_sig: list[int], entries: dict[str, list]) -> None:
    try:
        CACHE_PATH.parent.mkdir(parents=True, exist_ok=True)
        tmp = CACHE_PATH.with_suffix(".tmp")
        tmp.write_text(
            json.dumps({"script": script_sig, "files": entries}, separators=(",", ":")),
            encoding="utf-8",
        )
        tmp.replace(CACHE_PATH)
    except OSError:
        pass


def main() -> int:
    """Check every file that Git knows or could add."""
    listed = subprocess.run(
        ["git", "ls-files", "-co", "--exclude-standard"],
        cwd=ROOT,
        check=True,
        capture_output=True,
        text=True,
    ).stdout.splitlines()
    candidates = [
        name
        for name in listed
        if Path(name).suffix in SUFFIXES
        and (name in CHECKED or not name.startswith(EXEMPT))
        and not RELEASED_SQL.search(name)
    ]
    use_cache = __name__ == "__main__" and not os.environ.get("CI") and "--no-cache" not in sys.argv
    script_st = Path(__file__).stat()
    script_sig = [script_st.st_mtime_ns, script_st.st_size]
    cache = _load_vocab_cache(script_sig) if use_cache else {}

    stale: list[tuple[str, int, int]] = []
    cached_hits: dict[str, list[str]] = {}
    for name in candidates:
        path = ROOT / name
        try:
            st = path.stat()
        except OSError:
            continue
        if not path.is_file():
            continue
        if use_cache:
            entry = cache.get(name)
            if entry is not None and entry[0] == st.st_mtime_ns and entry[1] == st.st_size:
                cached_hits[name] = entry[2]
                continue
        stale.append((name, st.st_mtime_ns, st.st_size))

    workers = min(os.cpu_count() or 4, 8)
    stale_names = [item[0] for item in stale]
    if sys.modules.get(__name__) is not None and len(stale_names) >= 64:
        with ProcessPoolExecutor(max_workers=workers) as pool:
            stale_results = list(pool.map(_check_file, stale_names, chunksize=64))
    else:
        stale_results = [_check_file(name) for name in stale_names]

    for (name, mtime_ns, size), messages in zip(stale, stale_results, strict=True):
        cached_hits[name] = messages
        if use_cache:
            cache[name] = [mtime_ns, size, messages]

    if use_cache and stale:
        _save_vocab_cache(script_sig, cache)

    found = 0
    for name in candidates:
        for message in cached_hits.get(name, ()):
            found += 1
            print(message, file=sys.stderr)
    if found:
        print("The words are in docs/contributing/domain-vocabulary.md", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
