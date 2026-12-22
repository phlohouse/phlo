"""Every ``phlo`` command the documentation shows must exist, with those flags.

The documentation is what people and coding agents type from, so a renamed or
removed command has to change its page in the same pull request.
"""

from __future__ import annotations

import json
import re
import shlex
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
# Records of past decisions and working notes name commands as they were then.
HISTORICAL = ("research/", "architecture/decisions/", "reference/unified-api-", "reference/cli.md")
ROOT_FLAGS = {"--help", "-h", "--version", "--no-color", "--json", "--non-interactive"}
SHELL_FENCES = {"bash", "sh", "shell", "console", "zsh"}


def _documented_commands(path: Path):
    """Yield ``(line number, command)`` from shell blocks and inline code."""
    language = None
    for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if fence := re.match(r"\s*```(\w*)", line):
            language = None if language is not None else fence.group(1)
            continue
        if language in SHELL_FENCES:
            candidates = [line.strip().removeprefix("$ ")]
        elif language is None:
            candidates = re.findall(r"`((?:uv run )?phlo [^`]+)`", line)
        else:
            continue
        for candidate in candidates:
            command = re.sub(r"^(?:uv run |sudo |\w+=\S+ )+", "", candidate)
            if command.startswith("phlo "):
                yield number, command


def _problem(command: str, contract: dict[str, dict]) -> str | None:
    """Say what is wrong with one documented command line, or ``None``."""
    try:
        tokens = shlex.split(command.rstrip("\\"), comments=True)
    except ValueError:
        return None
    path, index = "phlo", 1
    while index < len(tokens) and tokens[index].startswith("-"):
        index += 1
    while index < len(tokens) and f"{path} {tokens[index]}" in contract:
        path = f"{path} {tokens[index]}"
        index += 1
    entry = contract[path]
    arguments = [item for item in entry["parameters"] if item["kind"] == "argument"]
    rest = tokens[index:]
    if (
        entry["kind"] == "group"
        and not arguments
        and rest
        and re.fullmatch("[a-z][a-z-]*", rest[0])
    ):
        return f"`{path}` has no command `{rest[0]}`"
    if any(item["nargs"] == -1 for item in arguments):
        return None  # passed through to another program
    flags = set(ROOT_FLAGS)
    for item in entry["parameters"]:
        flags.update(item.get("options", []), item.get("secondary_options", []))
    for token in rest:
        if token in {"--", "|", "||", "&&", ";", ">"}:
            break
        if token.startswith("--") and token.split("=")[0] not in flags:
            return f"`{path}` has no option `{token}`"
    return None


def test_documented_commands_exist() -> None:
    reference = ROOT / "docs/reference/generated/cli.json"
    contract = {item["command"]: item for item in json.loads(reference.read_text())["commands"]}
    pages = [ROOT / "README.md", *sorted((ROOT / "docs").rglob("*.md"))]
    problems = [
        f"{page.relative_to(ROOT)}:{number}: {problem}"
        for page in pages
        if not page.relative_to(ROOT).as_posix().removeprefix("docs/").startswith(HISTORICAL)
        for number, command in _documented_commands(page)
        if (problem := _problem(command, contract))
    ]
    assert not problems, "\n".join(problems)
