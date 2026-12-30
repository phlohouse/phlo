"""What every orchestrator that runs assets on a private copy shares.

``PrivateRunOrchestrator`` runs assets in a child process, so that nothing the
project's own process has loaded or recorded is touched: the child imports the
project as it is now, edits included, and ends with the run. Adapters bring
the child's module; this one starts it and reads what it answered.
"""

from __future__ import annotations

import json
import os
import signal
import subprocess
import sys
import tempfile
import uuid
from contextlib import suppress
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any

import psutil

from phlo.capabilities.interfaces import PrivateRunAsset, PrivateRunResult
from phlo.capabilities.refs import is_try_ref
from phlo.exceptions import PhloInfrastructureError

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping, Sequence

_LAST_LINES = 15
_SECONDS_TO_STOP = 30


def run_in_child(
    module: str,
    assets: Sequence[str],
    *,
    ref: str,
    partition: str | None = None,
    orchestrator: str,
) -> PrivateRunResult:
    """Run exactly ``assets`` on ``ref`` with ``python -m module`` and return how each ended."""
    if not is_try_ref(ref):
        raise ValueError(f"{ref!r} is not a private copy phlo made")
    from phlo.config.env import load_project_env

    env = {
        **os.environ,
        # Only hooks that record what happened are called in this process.
        "PHLO_PRIVATE_RUN": "true",
        # A try must not rewrite the project's schema contracts from a copy.
        "PHLO_AUTO_REFRESH_CONTRACTS": "0",
        "PHLO_RUN_JOURNAL": load_project_env().get("PHLO_RUN_JOURNAL") or "true",
    }
    with tempfile.TemporaryDirectory(prefix="phlo-private-run-") as scratch:
        request, result = Path(scratch) / "request.json", Path(scratch) / "result.json"
        request.write_text(
            json.dumps({"assets": list(assets), "ref": ref, "partition": partition}),
            encoding="utf-8",
        )
        said = _said_by([sys.executable, "-m", module, str(request), str(result)], env)
        if not result.is_file():
            lines = [line for line in said.splitlines() if line.strip()]
            raise PhloInfrastructureError(
                message=f"{orchestrator} could not run the assets:\n"
                + "\n".join(lines[-_LAST_LINES:]),
                suggestions=["The live tables were not touched"],
            )
        payload = json.loads(result.read_text(encoding="utf-8"))
    next_scheduled = payload["next_scheduled"]
    return PrivateRunResult(
        run_id=payload["run_id"],
        partition=payload["partition"],
        assets=tuple(
            PrivateRunAsset(
                key=asset["key"],
                status=asset["status"],
                duration_seconds=asset["duration_seconds"],
                error=asset["error"],
                failed_checks=tuple(asset["failed_checks"]),
            )
            for asset in payload["assets"]
        ),
        error=payload["error"],
        next_scheduled=datetime.fromisoformat(next_scheduled) if next_scheduled else None,
    )


def _said_by(command: Sequence[str], env: Mapping[str, str]) -> str:
    """Run ``command`` and return its output. When this process is stopped, so is the command."""
    # In a session of its own, so that a Ctrl-C reaches it once, from here.
    child = subprocess.Popen(
        command,
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        start_new_session=True,
    )
    try:
        return child.communicate()[0]
    except BaseException:
        # An interrupt lets it record its run as cancelled. Killed, it would seem to go on.
        try:
            with suppress(OSError, ValueError, subprocess.TimeoutExpired):
                child.send_signal(signal.SIGINT)
                child.wait(timeout=_SECONDS_TO_STOP)
        finally:
            # Also when whoever stops it does not wait, and asks again.
            _kill_all(child)
        raise


def _kill_all(child: subprocess.Popen[str]) -> None:
    """Kill the child and what it started, such as an engine that still builds a model."""
    if sys.platform == "win32":
        with suppress(psutil.Error):
            for started in psutil.Process(child.pid).children(recursive=True):
                with suppress(psutil.Error):
                    started.kill()
    else:
        # The group outlives the child for as long as anything in it runs.
        with suppress(ProcessLookupError):
            os.killpg(child.pid, signal.SIGKILL)
    child.kill()
    child.wait()


def answer_request(
    execute: Callable[[Mapping[str, Any]], Mapping[str, Any]], argv: Sequence[str] | None = None
) -> int:
    """Be the child: run the request file named first and write the result file named second."""
    request, result = sys.argv[1:] if argv is None else argv
    payload = execute(json.loads(Path(request).read_text(encoding="utf-8")))
    Path(result).write_text(json.dumps(payload), encoding="utf-8")
    return 0


def note_private_run(run_id: str, *, producer: str) -> None:
    """Mark the run in the run journal as built on a private copy (never raises)."""
    from phlo import telemetry
    from phlo.runs.journal import PRIVATE_RUN_EVENT

    telemetry.write_to_journal(
        [
            {
                "schema_version": "2.0",
                "event_id": uuid.uuid4().hex,
                "event": PRIVATE_RUN_EVENT,
                "category": "pipeline",
                "severity": "info",
                "observed_at": datetime.now(UTC)
                .isoformat(timespec="milliseconds")
                .replace("+00:00", "Z"),
                "correlation": {"run_id": run_id},
                "producer": producer,
            }
        ]
    )


__all__ = ["answer_request", "note_private_run", "run_in_child"]
