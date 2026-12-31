"""Every ``phlo`` command the documentation shows must exist, with those flags and choices.

The documentation is what people and coding agents type from, so a renamed or
removed command has to change its page in the same pull request.
"""

from __future__ import annotations

import json
import re
import shlex
from importlib.metadata import entry_points
from pathlib import Path

import click

from phlo.cli.commands.commands import describe_commands
from phlo.cli.python_support import NEWEST_SUPPORTED

ROOT = Path(__file__).resolve().parents[2]
# Records of past decisions and working notes name commands as they were then.
HISTORICAL = ("architecture/decisions/", "reference/cli.md")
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
            command = re.sub(
                r"^(?:uv run |uvx --python \S+ --from (?:'[^']+'|\"[^\"]+\") (?:--with \S+ )*"
                r"|sudo |\w+=\S+ )+",
                "",
                candidate,
            )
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
    choices: dict[str, list[str]] = {}
    for item in entry["parameters"]:
        flags.update(item.get("options", []), item.get("secondary_options", []))
        if accepted := item.get("choices"):
            choices.update(dict.fromkeys(item.get("options", []), accepted))
    for position, token in enumerate(rest):
        if token in {"--", "|", "||", "&&", ";", ">"}:
            break
        flag, assigned, value = token.partition("=")
        if token.startswith("--") and flag not in flags:
            return f"`{path}` has no option `{token}`"
        if flag in choices:
            value = value if assigned else next(iter(rest[position + 1 :]), "")
            if re.fullmatch("[a-z][a-z_-]*", value) and value not in choices[flag]:
                return f"`{path} {flag}` does not take `{value}`"
    return None


def _problem_everywhere(command: str, contracts: list[dict[str, dict]]) -> str | None:
    """Return the first problem when no orchestrator's commands accept the line."""
    problems = [_problem(command, contract) for contract in contracts]
    return problems[0] if all(problems) else None


def _contracts() -> list[dict[str, dict]]:
    """Return the commands of a default project, then those of each orchestrator.

    ``phlo`` only has the commands of the orchestrator a project runs on, so the
    generated contract cannot hold them all.
    """
    reference = ROOT / "docs/reference/generated/cli.json"
    default = {item["command"]: item for item in json.loads(reference.read_text())["commands"]}
    # The downloadable program (standalone/update.go) answers this one itself.
    default["phlo self"] = {"kind": "group", "parameters": []}
    default["phlo self update"] = {"kind": "command", "parameters": []}
    contracts = [default]
    for entry_point in entry_points(group="phlo.plugins.cli"):
        plugin = entry_point.load()()
        if getattr(plugin, "orchestrator", None):
            commands = {command.name: command for command in plugin.get_cli_commands()}
            described = describe_commands(click.Group("phlo", commands=commands))
            contracts.append(default | {item["command"]: item for item in described})
    return contracts


def test_documented_commands_exist() -> None:
    contracts = _contracts()
    pages = [ROOT / "README.md", *sorted((ROOT / "docs").rglob("*.md"))]
    problems = [
        f"{page.relative_to(ROOT)}:{number}: {problem}"
        for page in pages
        if not page.relative_to(ROOT).as_posix().removeprefix("docs/").startswith(HISTORICAL)
        for number, command in _documented_commands(page)
        if (problem := _problem_everywhere(command, contracts))
    ]
    assert not problems, "\n".join(problems)


def test_documented_uvx_commands_name_a_supported_python() -> None:
    # Left to itself, uv can take a newer Python that phlo's dependencies do not install on.
    newest = ".".join(map(str, NEWEST_SUPPORTED))
    pages = [ROOT / "README.md", *(ROOT / "docs").rglob("*.md"), *(ROOT / "examples").rglob("*.md")]
    lines = [
        f"{page.relative_to(ROOT)}: {command}"
        for page in pages
        if "architecture/decisions" not in page.as_posix()
        for command in re.findall(r"uvx .*?--from ['\"]phlo\b.*", page.read_text(encoding="utf-8"))
    ]
    assert lines
    assert not [line for line in lines if f": uvx --python {newest} --from" not in line]
