"""Check relative Markdown links in tracked Markdown files."""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from pathlib import Path
from urllib.parse import unquote, urlsplit

ROOT = Path(__file__).resolve().parents[1]
CACHE_PATH = ROOT / ".import_linter_cache/md_links_v1.json"
LINK = re.compile(r"\[[^\]]*\]\((<[^>]+>|[^)]+)\)")
REFERENCE = re.compile(r"^\s{0,3}\[[^\]]+\]:\s*(\S+)", re.MULTILINE)
HEADING = re.compile(r"^#{1,6}\s+(.+?)\s*#*\s*$", re.MULTILINE)
FENCE = re.compile(r"^[ \t]*(```|~~~)[^\n]*\n.*?^[ \t]*\1[ \t]*$", re.MULTILINE | re.DOTALL)


def slug(heading: str) -> str:
    heading = re.sub(r"`([^`]*)`", r"\1", heading)
    heading = re.sub(r"\[([^]]+)\]\([^)]*\)", r"\1", heading)
    heading = re.sub(r"<[^>]+>", "", heading).lower()
    heading = re.sub(r"[^\w\- ]", "", heading)
    return re.sub(r"\s+", "-", heading.strip())


def markdown_files() -> list[Path]:
    result = subprocess.run(
        ["git", "ls-files", "--cached", "--others", "--exclude-standard", "-z", "--", "*.md"],
        cwd=ROOT,
        check=True,
        capture_output=True,
    )
    return [ROOT / path.decode() for path in result.stdout.split(b"\0") if path]


def targets(text: str) -> list[str]:
    text = FENCE.sub("", text)
    return [match.group(1).strip("<>") for match in LINK.finditer(text)] + REFERENCE.findall(text)


def check_link(
    source: Path,
    target: str,
    *,
    anchor_cache: dict[Path, set[str]] | None = None,
) -> str | None:
    parts = urlsplit(target)
    if parts.scheme or parts.netloc or not parts.path and not parts.fragment:
        if parts.scheme == "file":
            return "workstation file URL is not a repository link"
        return None

    path = unquote(parts.path)
    resolved = source if not path else source.parent / path
    if path.startswith("/"):
        resolved = ROOT / path.lstrip("/")
    resolved = resolved.resolve()
    if not resolved.is_relative_to(ROOT):
        return "link resolves outside the repository"
    if resolved.is_dir():
        resolved = next(
            (
                candidate
                for candidate in (resolved / "index.md", resolved / "README.md")
                if candidate.is_file()
            ),
            resolved,
        )
    if not resolved.exists():
        return "target does not exist"
    if resolved.is_dir():
        return None
    if parts.fragment and resolved.suffix.lower() == ".md":
        if anchor_cache is not None and resolved in anchor_cache:
            anchors = anchor_cache[resolved]
        else:
            content = resolved.read_text()
            anchors = {slug(heading) for heading in HEADING.findall(content)}
            if anchor_cache is not None:
                anchor_cache[resolved] = anchors
        if unquote(parts.fragment).lower() not in anchors:
            return f"heading #{parts.fragment} does not exist"
    return None


def _load_md_cache() -> dict[str, list]:
    try:
        data = json.loads(CACHE_PATH.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, json.JSONDecodeError):
        return {}


def _save_md_cache(cache: dict[str, list]) -> None:
    try:
        CACHE_PATH.parent.mkdir(parents=True, exist_ok=True)
        tmp = CACHE_PATH.with_suffix(".tmp")
        tmp.write_text(json.dumps(cache, separators=(",", ":")), encoding="utf-8")
        tmp.replace(CACHE_PATH)
    except OSError:
        pass


def main() -> int:
    failures: list[str] = []
    anchor_cache: dict[Path, set[str]] = {}
    use_cache = __name__ == "__main__" and not os.environ.get("CI") and "--no-cache" not in sys.argv
    disk_cache = _load_md_cache() if use_cache else {}
    cache_dirty = False
    file_targets: list[tuple[Path, list[str]]] = []

    for source in markdown_files():
        resolved_source = source.resolve()
        key = str(resolved_source)
        st = source.stat() if use_cache else None
        entry = disk_cache.get(key) if use_cache else None
        if (
            st is not None
            and entry is not None
            and entry[0] == st.st_mtime_ns
            and entry[1] == st.st_size
        ):
            anchors_list, link_targets = entry[2], entry[3]
            anchor_cache[resolved_source] = set(anchors_list)
        else:
            content = source.read_text()
            anchors = {slug(heading) for heading in HEADING.findall(content)}
            link_targets = targets(content)
            anchor_cache[resolved_source] = anchors
            if st is not None:
                disk_cache[key] = [st.st_mtime_ns, st.st_size, sorted(anchors), link_targets]
                cache_dirty = True
        file_targets.append((source, link_targets))

    if use_cache and cache_dirty:
        _save_md_cache(disk_cache)

    for source, link_targets in file_targets:
        for target in link_targets:
            error = check_link(source, target, anchor_cache=anchor_cache)
            if error:
                failures.append(f"{source.relative_to(ROOT)}: {target}: {error}")
    if failures:
        print("Broken Markdown links:", file=sys.stderr)
        print("\n".join(failures), file=sys.stderr)
        return 1
    print("All tracked Markdown links resolve.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
