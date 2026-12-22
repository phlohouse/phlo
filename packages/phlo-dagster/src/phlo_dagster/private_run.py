"""Run assets on a private copy of the lake (``PrivateRunOrchestrator``).

The run is Dagster's own execution of the project's definitions, in a process
and an in-memory Dagster instance of its own. The project's Dagster never
hears of it: the live assets keep their last materialisation, and no sensor,
schedule or alert sees a run. The run journal does record it, so ``phlo logs``
shows it like any other.

The child process is :mod:`phlo_dagster.private_run_child`.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
from collections.abc import Sequence
from datetime import datetime
from pathlib import Path

from phlo.capabilities.interfaces import PrivateRunAsset, PrivateRunResult
from phlo.capabilities.refs import is_try_ref

# On the failure of a step that builds several assets: each failed asset's own error.
ASSET_ERRORS_METADATA = "phlo/asset_errors"

_LAST_LINES = 15


def run_privately(
    assets: Sequence[str], *, ref: str, partition: str | None = None
) -> PrivateRunResult:
    """Run exactly ``assets`` on ``ref`` in a child process and return how each ended."""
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
        finished = subprocess.run(
            [sys.executable, "-m", "phlo_dagster.private_run_child", str(request), str(result)],
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            check=False,
        )
        if not result.is_file():
            lines = [line for line in finished.stdout.splitlines() if line.strip()]
            raise RuntimeError(
                "Dagster could not run the assets:\n" + "\n".join(lines[-_LAST_LINES:])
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
