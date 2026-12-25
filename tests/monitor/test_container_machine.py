"""A container tells how full the machine under it is."""

from __future__ import annotations

import subprocess
from types import SimpleNamespace

import pytest

from phlo.infrastructure import container_machine
from phlo.infrastructure.container_backend import DockerBackend
from phlo.infrastructure.container_machine import parse_machine, read_machine

SAID = """1cbaf681-46ea-4a28-ab79-fa622b1d97ea
MemTotal:        8000000 kB
MemFree:          100000 kB
MemAvailable:    2000000 kB
cpu  100 10 50 800 40 0 0 0 7 0
cpu0 50 5 25 400 20 0 0 0 7 0
cpu1 50 5 25 400 20 0 0 0 0 0
intr 1 2 3
Filesystem     1024-blocks     Used Available Capacity Mounted on
overlay          100000000 60000000  35000000      64% /
"""


def test_what_the_kernel_and_the_disk_say_is_read() -> None:
    seen = parse_machine(SAID)
    assert seen is not None
    assert seen.boot_id == "1cbaf681-46ea-4a28-ab79-fa622b1d97ea"
    assert (seen.cores, seen.memory_total) == (2, 8_000_000 * 1024)
    assert seen.memory_available == 2_000_000 * 1024
    # Time of guests is in the first number already, so it is not counted twice.
    assert (seen.ticks, seen.idle_ticks) == (1000, 840)
    assert (seen.disk_total, seen.disk_free) == (100_000_000 * 1024, 35_000_000 * 1024)


@pytest.mark.parametrize("missing", ["MemAvailable", "cpu  ", "overlay"])
def test_half_an_answer_is_none(missing: str) -> None:
    kept = [line for line in SAID.splitlines() if not line.startswith(missing)]
    assert parse_machine("\n".join(kept)) is None
    assert parse_machine("") is None


def test_a_container_without_a_shell_does_not_answer(monkeypatch: pytest.MonkeyPatch) -> None:
    answers = {"small": (126, ""), "postgres": (0, SAID)}

    def run(command: list[str], **_: object) -> SimpleNamespace:
        name = command[2]
        if name == "slow":
            raise subprocess.TimeoutExpired(command, 15)
        code, said = answers[name]
        return SimpleNamespace(returncode=code, stdout=said)

    monkeypatch.setattr(container_machine.subprocess, "run", run)
    backend = DockerBackend()
    assert read_machine(backend, "small") is None
    assert read_machine(backend, "slow") is None
    assert read_machine(backend, "postgres") == parse_machine(SAID)
