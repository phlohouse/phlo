"""dbt transformer implementation for phlo orchestration.

This module provides the DbtTransformer class which executes dbt commands
within the phlo transformation framework. It handles dbt build execution,
event emission for lineage and telemetry, and result parsing.

Example:
    >>> from phlo_dbt.transformer import DbtTransformer
    >>> from pathlib import Path
    >>>
    >>> transformer = DbtTransformer(
    ...     context=dagster_context,
    ...     logger=logger,
    ...     project_dir=Path("dbt"),
    ...     profiles_dir=Path("dbt/profiles"),
    ...     target="prod"
    ... )
    >>>
    >>> result = transformer.run_transform(
    ...     partition_key="2024-01-01",
    ...     parameters={"select": ["mrt_orders"]}
    ... )
    >>>
    >>> print(f"Status: {result.status}")
    >>> print(f"Models built: {result.models_built}")
    >>> print(f"Tests passed: {result.tests_passed}")

"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from collections.abc import Mapping
from contextlib import suppress
from functools import partial
from pathlib import Path
from typing import Any

from phlo.application.live_policies import follow_labels_before_build
from phlo.capabilities.runtime import routing_from_context
from phlo.hooks.emitters import (
    LineageEventContext,
    LineageEventEmitter,
    TelemetryEventContext,
    TelemetryEventEmitter,
    TransformEventContext,
    TransformEventEmitter,
)
from phlo.hooks.events import HookCorrelation
from phlo.logging import get_logger, log_event
from phlo.operations.transformation import BaseTransformer, TransformationResult

from phlo_dbt import telemetry as dbt_telemetry
from phlo_dbt.asset_checks import extract_dbt_asset_checks
from phlo_dbt.build_history import BuildHistory
from phlo_dbt.discovery import get_dbt_project_dir, resource_folders
from phlo_dbt.evidence import EVIDENCE_PROVIDER, emit_build_artifacts
from phlo_dbt.lineage_import import (
    collect_asset_lineage,
    collect_asset_relations,
    collect_tables_read,
    load_dbt_manifest,
)
from phlo_dbt.locking import exclusive_lock
from phlo_dbt.model_answers import answers_environment, dbt_command
from phlo_dbt.runtime_config import ensure_dbt_profile, run_dbt_profile
from phlo_dbt.settings import get_settings as get_dbt_settings
from phlo_dbt.source_routing import LAKEHOUSE_CATALOG_VAR, ensure_source_routing
from phlo_dbt.translator import DbtSpecTranslator


def _parse_dbt_summary(stdout: str) -> dict[str, int]:
    """Parse dbt build summary line: PASS=N WARN=N ERROR=N SKIP=N TOTAL=N."""
    match = re.search(
        r"PASS=(\d+)\s+WARN=(\d+)\s+ERROR=(\d+)\s+SKIP=(\d+)\s+TOTAL=(\d+)",
        stdout,
    )
    if not match:
        return {"pass": 0, "warn": 0, "error": 0, "skip": 0, "total": 0}
    return {
        "pass": int(match.group(1)),
        "warn": int(match.group(2)),
        "error": int(match.group(3)),
        "skip": int(match.group(4)),
        "total": int(match.group(5)),
    }


def _resource_type_for_result(result: Mapping[str, Any]) -> str:
    """Return the dbt resource type for a run result, or an empty string if unavailable."""
    resource_type = result.get("resource_type")
    if isinstance(resource_type, str) and resource_type:
        return resource_type
    unique_id = result.get("unique_id")
    if isinstance(unique_id, str) and "." in unique_id:
        return unique_id.split(".", 1)[0]
    return ""


def _parse_run_results_counts(payload: Mapping[str, Any]) -> dict[str, int] | None:
    """Extract model and test pass/fail counts from dbt run results; None if unparsable."""
    results = payload.get("results")
    if not isinstance(results, list):
        return None

    counts = {
        "models_built": 0,
        "models_failed": 0,
        "tests_passed": 0,
        "tests_failed": 0,
    }
    model_types = {"model", "seed", "snapshot"}
    success_statuses = {"pass", "success"}
    skipped_statuses = {"skip", "skipped"}

    for item in results:
        if not isinstance(item, Mapping):
            continue

        status = str(item.get("status") or "").strip().lower()
        resource_type = _resource_type_for_result(item)

        if resource_type in model_types:
            if status in success_statuses:
                counts["models_built"] += 1
            elif status not in skipped_statuses:
                counts["models_failed"] += 1
            continue

        if resource_type in {"test", "unit_test"}:
            if status in success_statuses:
                counts["tests_passed"] += 1
            elif status not in skipped_statuses:
                counts["tests_failed"] += 1

    return counts


def _read_run_results(path: Path) -> Mapping[str, Any] | None:
    """Read a dbt run-results artifact when it contains a JSON object."""
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return payload if isinstance(payload, Mapping) else None


def _copy_parse_cache(source: Path, destination: Path, logger: Any) -> None:
    """Copy only parsing state atomically; an unavailable cache must not fail a build."""
    temporary_path = None
    try:
        if not source.is_file():
            return
        destination.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(dir=destination.parent, delete=False) as temporary:
            temporary_path = Path(temporary.name)
            with source.open("rb") as saved:
                shutil.copyfileobj(saved, temporary)
        temporary_path.replace(destination)
    except OSError as exc:
        log_event(logger, "debug", "dbt_parse_cache_unavailable", error=str(exc))
    finally:
        if temporary_path is not None:
            with suppress(OSError):
                temporary_path.unlink(missing_ok=True)


def _latest_project_mtime(dbt_project_path: Path) -> float:
    """Return the newest mtime across key dbt project files and asset directories."""
    candidates: list[Path] = [
        dbt_project_path / "dbt_project.yml",
        dbt_project_path / "packages.yml",
        dbt_project_path / "dependencies.yml",
        dbt_project_path / "package-lock.yml",
    ]

    latest = 0.0
    for path in candidates:
        if path.exists():
            latest = max(latest, path.stat().st_mtime)

    for directory in resource_folders(dbt_project_path):
        if not directory.exists():
            continue
        # Folders too: only they say that a file in them is gone.
        for path in (directory, *directory.rglob("*")):
            latest = max(latest, path.stat().st_mtime)

    return latest


_logger = get_logger(__name__)

# A large project or a slow machine needs minutes; this only ends a parse that hangs.
_PARSE_TIMEOUT_SECONDS = 600
# How a table store or catalogue refuses what another build created in the same moment.
_LOST_A_RACE = re.compile(r"conflict|already exists", re.IGNORECASE)


def resolve_dbt_executable() -> str:
    """Return the dbt CLI installed with this interpreter, else ``dbt`` on PATH.

    A scheduler started as ``.venv/bin/airflow`` (or any entry point) runs
    with the environment's interpreter but without its ``bin`` on PATH, so a
    bare ``dbt`` would miss the dbt installed alongside phlo-dbt.
    """
    candidate = Path(sys.executable).parent / ("dbt.exe" if os.name == "nt" else "dbt")
    if candidate.is_file():
        return str(candidate)
    return shutil.which("dbt") or "dbt"


def ensure_compiled(
    project_dir: str | Path | None = None,
    profiles_dir: str | Path | None = None,
    *,
    problems: list[str] | None = None,
) -> bool:
    """Prepare the profile and ensure a current, valid manifest using offline dbt parse.

    Discover the project when omitted. Profiles default to the project directory;
    explicit project and profile locations remain independent. ``problems``
    receives why there is no manifest, in dbt's own words.
    """
    dbt_project_path = Path(project_dir) if project_dir is not None else get_dbt_project_dir()
    profiles_path = Path(profiles_dir) if profiles_dir is not None else dbt_project_path
    manifest_path = dbt_project_path / "target" / "manifest.json"
    profile_path = ensure_dbt_profile(profiles_path, project_dir=dbt_project_path)
    ensure_source_routing(dbt_project_path)

    if _manifest_current(dbt_project_path, manifest_path, profile_path):
        return True
    # Several processes (the Dagster code server, runs, phlo-api) start on the
    # same bind-mounted project and would otherwise run dbt parse at once into
    # one target/ directory; the loser can read a half-written manifest. One
    # parses while the others wait, then they reuse its manifest.
    with exclusive_lock(manifest_path):
        if _manifest_current(dbt_project_path, manifest_path, profile_path):
            return True
        return _parse_manifest(
            dbt_project_path, profiles_path, manifest_path, problems if problems is not None else []
        )


def read_models(project_dir: Path, profiles_dir: Path) -> None:
    """Bring dbt's manifest up to date, which has the SQL of the models.

    Raises ``ValueError`` with what dbt says when it cannot read them.
    """
    problems: list[str] = []
    if not ensure_compiled(project_dir, profiles_dir, problems=problems):
        raise ValueError(f"dbt could not read the models: {'; '.join(problems)}")


def _manifest_current(project_path: Path, manifest_path: Path, profile_path: Any) -> bool:
    """Whether the manifest exists, is newer than the project and profile, and parses."""
    if not manifest_path.exists():
        return False
    try:
        # A changed profile (another query engine) changes every relation name.
        profile_mtime = profile_path.stat().st_mtime if isinstance(profile_path, Path) else 0
        latest = max(_latest_project_mtime(project_path), profile_mtime)
        if latest > manifest_path.stat().st_mtime:
            return False
        manifest_payload = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False
    return isinstance(manifest_payload, Mapping)


def _written_at(path: Path) -> int | None:
    return path.stat().st_mtime_ns if path.exists() else None


def _output(result: subprocess.CompletedProcess) -> str:
    """All that dbt wrote. A crash is on stderr, after the usual lines on stdout."""
    return "\n".join(part for part in (result.stdout, result.stderr) if part)


def _what_dbt_said(output: str) -> str:
    """dbt's error without its colours, the times and the lines about starting up."""
    lines = [
        re.sub(r"^\d\d:\d\d:\d\d\s{0,2}", "", line)
        for line in re.sub(r"\x1b\[[0-9;]*m", "", output).splitlines()
    ]
    start = next((i + 1 for i, line in enumerate(lines) if "Encountered an error" in line), 0)
    return "\n".join(lines[start:]).strip()[-2000:]


def _parse_manifest(
    dbt_project_path: Path, profiles_path: Path, manifest_path: Path, problems: list[str]
) -> bool:
    """Run offline dbt parse and report whether it left a valid manifest."""
    try:
        # DBT_PROJECT_DIR doubles as phlo-dbt's own project-dir setting; when a
        # project customizes it, the leaked value overrides dbt's default
        # resolution relative to the (already correct) working directory and
        # parse fails with "Path ... does not exist". Pass the project dir
        # explicitly and strip the variable from the child environment.
        result = subprocess.run(
            [
                resolve_dbt_executable(),
                "parse",
                "--project-dir",
                str(dbt_project_path),
                "--profiles-dir",
                str(profiles_path),
            ],
            cwd=str(dbt_project_path),
            capture_output=True,
            text=True,
            timeout=_PARSE_TIMEOUT_SECONDS,
            env={k: v for k, v in os.environ.items() if k != "DBT_PROJECT_DIR"},
        )
    except FileNotFoundError:
        _logger.warning("dbt_parse_unavailable", reason="dbt executable not found")
        problems.append("dbt is not installed")
        return False
    except subprocess.TimeoutExpired:
        _logger.warning("dbt_parse_timed_out", project_dir=str(dbt_project_path))
        problems.append(f"dbt did not finish reading the project in {_PARSE_TIMEOUT_SECONDS} s")
        return False

    if result.returncode != 0 or not manifest_path.exists():
        _logger.warning(
            "dbt_parse_failed",
            project_dir=str(dbt_project_path),
            returncode=result.returncode,
            output=_output(result)[-2000:],
        )
        problems.append(_what_dbt_said(_output(result)))
        return False

    try:
        manifest_payload = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False

    return isinstance(manifest_payload, Mapping)


def _build_facts(
    manifest_path: Path,
    run_results: Mapping[str, Any] | None,
    translator: DbtSpecTranslator,
    *,
    partition_key: str | None,
) -> dict[str, Any]:
    """The table of each asset and the results of its tests, for those who read the event."""
    manifest = load_dbt_manifest(manifest_path)
    if manifest is None:
        return {}
    checks: dict[str, list[dict[str, Any]]] = {}
    for check in extract_dbt_asset_checks(
        run_results or {}, manifest, translator=translator, partition_key=partition_key
    ):
        if check.asset_key is None or check.metadata.get("status") in {"skip", "skipped"}:
            continue
        checks.setdefault(check.asset_key, []).append(
            {
                "check_name": check.check_name,
                "passed": check.passed,
                "severity": check.severity,
            }
        )
    return {
        "relations": collect_asset_relations(manifest, translator=translator),
        **({"quality_checks": checks} if checks else {}),
    }


def _emit_dbt_lineage(
    manifest_path: Path,
    translator: DbtSpecTranslator,
    *,
    lineage_emitter: LineageEventEmitter,
) -> None:
    """Emit lineage edges derived from a dbt manifest via the lineage emitter."""
    manifest = load_dbt_manifest(manifest_path)
    if manifest is None:
        return

    edges, target_keys = collect_asset_lineage(manifest, translator=translator)

    if edges:
        lineage_emitter.emit_edges(
            edges=edges,
            asset_keys=target_keys,
            metadata={
                "source": "dbt",
                "manifest_path": str(manifest_path),
                "relations": collect_asset_relations(manifest, translator=translator),
                "tables_read": collect_tables_read(manifest, translator=translator),
            },
            operation_id=f"manifest:{manifest_path}",
        )


class DbtTransformer(BaseTransformer):
    """phlo Transformer implementation for dbt.

    Encapsulates dbt execution logic and phlo event emission. This class
    handles:
    - dbt command execution (build, compile, docs generate)
    - Profile and target management
    - Partition-aware execution
    - Event emission for lineage, telemetry, and transform tracking
    - Result parsing and transformation result creation

    The transformer integrates with phlo's hook system to emit events for
    lineage tracking, performance metrics, and execution monitoring. It
    supports both local and containerized dbt execution environments.

    Example:
        >>> transformer = DbtTransformer(
        ...     context=dagster_context,
        ...     logger=logger,
        ...     project_dir=Path("/app/dbt"),
        ...     profiles_dir=Path("/app/profiles"),
        ...     target="prod"
        ... )
        >>>
        >>> # Run specific models
        >>> result = transformer.run_transform(
        ...     partition_key="2024-01-01",
        ...     parameters={"select": ["mrt_orders", "mrt_customers"]}
        ... )
        >>>
        >>> # Check results
        >>> if result.status == "success":
        ...     print(f"Built {result.models_built} models")
        ...     print(f"Passed {result.tests_passed} tests")

    """

    def __init__(
        self,
        context: Any,
        logger: Any,
        project_dir: Path,
        profiles_dir: Path,
        target: str = "dev",
        dbt_executable: str | None = None,
        translator: DbtSpecTranslator | None = None,
    ):
        """Initialize dbt transformer runtime configuration.

        Reuse the discovery translator so lineage and checks use the same
        project-local asset keys. Standalone transforms use an unprefixed
        translator confined to this project.
        """
        super().__init__(context, logger)
        self.project_dir = project_dir
        self.profiles_dir = profiles_dir
        self.target = target
        self.dbt_executable = dbt_executable or resolve_dbt_executable()
        self.translator = translator if translator is not None else DbtSpecTranslator(project_dir)
        self.build_run_results: Mapping[str, Any] | None = None

    @staticmethod
    def _sanitize_command_args_for_logging(args: list[str]) -> list[str]:
        """Redact sensitive argument values before logging command invocations."""
        sensitive_flags = {
            "--vars",
            "--password",
            "--token",
            "--secret",
            "--key",
            "--access-token",
            "--api-key",
        }
        sensitive_prefixes = tuple(f"{flag}=" for flag in sensitive_flags)
        redacted_args: list[str] = []
        redact_next = False

        for arg in args:
            if redact_next:
                redacted_args.append("<redacted>")
                redact_next = False
                continue

            normalized = arg.lower()
            if normalized in sensitive_flags:
                redacted_args.append(arg)
                redact_next = True
                continue

            if normalized.startswith(sensitive_prefixes):
                key = arg.split("=", 1)[0]
                redacted_args.append(f"{key}=<redacted>")
                continue

            redacted_args.append(arg)

        return redacted_args

    def _run_command(
        self, args: list[str], env: dict[str, str] | None = None
    ) -> subprocess.CompletedProcess:
        """Run a dbt subprocess command in the configured project with optional env overrides."""
        full_env = os.environ.copy()
        if env:
            full_env.update(env)

        log_event(
            self.logger,
            "info",
            "dbt_command_running",
            command_name=self.dbt_executable,
            command_args=self._sanitize_command_args_for_logging(args),
        )
        # DBT_PROJECT_DIR is phlo-dbt's own setting (see ensure_compiled);
        # leaked into the child process it overrides dbt's project resolution.
        full_env.pop("DBT_PROJECT_DIR", None)

        command = [self.dbt_executable]
        if self.dbt_executable == resolve_dbt_executable():
            command = dbt_command(self.dbt_executable, self.project_dir)
            full_env.update(answers_environment())

        return subprocess.run(
            [*command, *args],
            cwd=str(self.project_dir),
            env=full_env,
            capture_output=True,
            text=True,
            check=False,
        )

    def _artifact_args(self, artifact_path: Path) -> list[str]:
        """Send a run's artifacts to its own directory; the project's target is dbt's default."""
        if artifact_path == self.project_dir / "target":
            return []
        return ["--target-path", str(artifact_path), "--log-path", str(artifact_path / "logs")]

    def _run_ref(self) -> str | None:
        """The ref this run builds on, None for the live tables."""
        ref = routing_from_context(self.context).ref if self.context is not None else None
        return ref if ref != "main" else None

    def _profiles_for(self, ref: str | None, artifact_path: Path) -> Path:
        """Write the run's dbt profile and return its directory.

        The live build uses the project's own; a run on another ref gets one of
        its own, so neither can send the other's models to the wrong tables.
        """
        if ref:
            return run_dbt_profile(
                self.profiles_dir,
                artifact_path,
                runtime=self.context,
                target=self.target,
                project_dir=self.project_dir,
            )
        ensure_dbt_profile(
            self.profiles_dir,
            runtime=self.context,
            target=self.target,
            project_dir=self.project_dir,
        )
        return self.profiles_dir

    def _build_args(
        self, parameters: dict[str, Any], partition_key: str | None, profiles_dir: Path
    ) -> list[str]:
        """Build the dbt selection arguments and log partition execution."""
        build_args = ["build", "--profiles-dir", str(profiles_dir), "--target", self.target]
        dbt_vars: dict[str, str] = {LAKEHOUSE_CATALOG_VAR: get_dbt_settings().dbt_query_catalog}
        if partition_key:
            dbt_vars["partition_date_str"] = partition_key
        build_args.extend(["--vars", json.dumps(dbt_vars, sort_keys=True)])
        for parameter, flag in (("select", "--select"), ("exclude", "--exclude")):
            if parameters.get(parameter):
                build_args.append(flag)
                build_args.extend(parameters[parameter])
        if parameters.get("indirect_selection"):
            build_args.extend(["--indirect-selection", str(parameters["indirect_selection"])])
        if parameters.get("full_refresh") is True:
            build_args.append("--full-refresh")
        if partition_key:
            log_event(
                self.logger, "info", "dbt_partition_execution_started", partition_key=partition_key
            )
        return build_args

    def _artifact_folder(self, execution_key: str) -> Path:
        """Where one dbt invocation of the run leaves its files."""
        target = self.project_dir / "target"
        if not (run_id := getattr(self.context, "run_id", None)):
            return target
        names = (re.sub(r"[^A-Za-z0-9_.-]", "_", str(name)) for name in (run_id, execution_key))
        return target.joinpath("runs", *names)

    def run_test(self, name: str) -> tuple[Mapping[str, Any], Mapping[str, Any]]:
        """Run one dbt test by itself and return dbt's results and the manifest it used.

        Nothing is built, so this tells nobody about a transform. A test that
        fails is a result like any other; dbt not running it raises.
        """
        ref = self._run_ref()
        ensure_source_routing(self.project_dir, required=bool(ref))
        folder = self._artifact_folder(f"test_{name}")
        args = self._build_args(
            {"select": [name], "indirect_selection": "empty"},
            self.context.partition_key,
            self._profiles_for(ref, folder),
        )
        # Results of an earlier attempt must not answer for this one.
        (folder / "run_results.json").unlink(missing_ok=True)
        done = self._run_build([*args, *self._artifact_args(folder)], folder)
        results = _read_run_results(folder / "run_results.json")
        if not results or not results.get("results"):
            raise RuntimeError(f"dbt did not run the test {name}: {_what_dbt_said(_output(done))}")
        dbt_telemetry.emit_dbt_run_results(results)
        return results, json.loads((folder / "manifest.json").read_text(encoding="utf-8"))

    def _run_build(self, args: list[str], artifact_path: Path) -> subprocess.CompletedProcess:
        """Run dbt, once more when another build got in its way before it built anything.

        dbt starts by creating its schemas. On an empty lakehouse, two builds of one run
        do that at the same moment, and the table store refuses one of them.
        """
        results = artifact_path / "run_results.json"
        before = _written_at(results)
        result = self._run_build_once(args, artifact_path)
        said = _output(result)
        nothing_built = result.returncode != 0 and _written_at(results) == before
        if nothing_built and _LOST_A_RACE.search(said):
            log_event(self.logger, "warning", "dbt_build_retried", reason=_what_dbt_said(said))
            result = self._run_build_once(args, artifact_path)
        return result

    def _run_build_once(self, args: list[str], artifact_path: Path) -> subprocess.CompletedProcess:
        """Seed isolated builds with parsing state and atomically publish their new cache."""
        if artifact_path == self.project_dir / "target":
            return self._run_command(args)
        parse_cache = self.project_dir / "target" / ".phlo" / "partial_parse.msgpack"
        # dbt validates compatibility with project/profile/target/vars.
        # Never seed manifests or results: those belong to this build.
        _copy_parse_cache(parse_cache, artifact_path / "partial_parse.msgpack", self.logger)
        result = self._run_command(args)
        _copy_parse_cache(artifact_path / "partial_parse.msgpack", parse_cache, self.logger)
        return result

    def run_transform(
        self, partition_key: str | None = None, parameters: dict[str, Any] | None = None
    ) -> TransformationResult:
        """Build models and emit events; generate docs only with generate_docs=True."""
        parameters = parameters or {}
        self.build_run_results = None
        select_args = parameters.get("select", [])
        skip_build = parameters.get("skip_build", False)
        # On a branch (a WAP run) sources pinned to the lakehouse catalog must
        # read the branch, or models are built from the published tables.
        ref = self._run_ref()
        ensure_source_routing(self.project_dir, required=bool(ref))
        # Model names for event context are approximated from --select; the
        # resolved dbt selection is not known before the build runs.
        model_names = select_args or ["all"]
        # Evidence is kept per project and logical run (WAP launches share one
        # logical id across physical runs), so both come from routing.
        routing = routing_from_context(self.context) if self.context is not None else None
        physical_run_id = getattr(self.context, "run_id", None)
        evidence_run_id = (routing.run_id if routing is not None else None) or physical_run_id
        project_id = (
            routing.project_id if routing is not None and not routing.project_error else None
        )
        attempt = (routing.attempt if routing is not None else None) or 1
        asset_key = getattr(self.context, "asset_key", None)
        resolved_asset_key = None
        if asset_key is not None:
            if hasattr(asset_key, "to_user_string"):
                resolved_asset_key = str(asset_key.to_user_string())
            else:
                resolved_asset_key = str(asset_key)
        artifact_path = self._artifact_folder(
            str(parameters.get("execution_key") or resolved_asset_key or "run")
        )
        profiles_dir = self._profiles_for(ref, artifact_path)
        build_args = self._build_args(parameters, partition_key, profiles_dir)
        build_args.extend(self._artifact_args(artifact_path))
        correlation = HookCorrelation(
            run_id=evidence_run_id,
            project_id=project_id,
            attempt=attempt,
            asset_key=resolved_asset_key,
            partition_key=partition_key,
            job_name=getattr(self.context, "job_name", None),
        )

        emitter = TransformEventEmitter(
            TransformEventContext(
                tool="dbt",
                project_dir=str(self.project_dir),
                target=self.target,
                partition_key=partition_key,
                asset_key=resolved_asset_key,
                project_id=project_id,
                run_id=evidence_run_id,
                model_names=model_names,
                tags={"tool": "dbt"},
                correlation=correlation,
                evidence_provider=EVIDENCE_PROVIDER,
            )
        )
        telemetry = TelemetryEventEmitter(
            TelemetryEventContext(
                tags={"tool": "dbt", "target": self.target},
                correlation=correlation,
            )
        )
        lineage = LineageEventEmitter(
            LineageEventContext(
                project_id=project_id,
                run_id=evidence_run_id,
                tags={"tool": "dbt", "target": self.target},
                correlation=correlation,
                evidence_provider=EVIDENCE_PROVIDER,
            )
        )

        start_time = time.time()
        elapsed = 0.0
        result_stdout = ""
        build_history: dict[str, Any] | None = None
        if not skip_build:
            follow_labels_before_build(
                read_models=partial(read_models, self.project_dir, self.profiles_dir)
            )
            emitter.emit_start()

        try:
            # 1. Run dbt build (unless skipped)
            if not skip_build:
                history = BuildHistory(self.context, self.logger)
                manifest_path = artifact_path / "manifest.json"
                try:
                    result = self._run_build(build_args, artifact_path)
                except BaseException:
                    # Recorded so a concurrent build keeps this build's snapshots.
                    history.finish(succeeded=False, run_results=None, manifest_path=manifest_path)
                    raise
                result_stdout = result.stdout
                self.build_run_results = _read_run_results(artifact_path / "run_results.json")
                # Reported as soon as dbt exits, so nothing below can leave the
                # build registered as running.
                build_history = history.finish(
                    succeeded=result.returncode == 0,
                    run_results=self.build_run_results,
                    manifest_path=manifest_path,
                )
                # Emit the dbt invocation + per-node events before the
                # returncode check so failed builds still report their model
                # and test outcomes. run_results carries its own invocation_id,
                # which becomes a separate run://dbt/<invocation_id> row linked
                # to this Dagster run through the ambient correlation bound by
                # dagster_run_scope (job_id, partition_key, asset_key).
                if self.build_run_results:
                    dbt_telemetry.emit_dbt_run_results(self.build_run_results)
                emit_build_artifacts(
                    project_id=project_id,
                    run_id=evidence_run_id,
                    attempt=attempt,
                    asset_key=resolved_asset_key,
                    artifact_path=artifact_path,
                    status="success" if result.returncode == 0 else "failed",
                )

                if result.returncode != 0:
                    raise RuntimeError(f"dbt build failed: {_what_dbt_said(_output(result))}")

                elapsed = time.time() - start_time

                # 2. Emit success metrics.
                # Relations let metadata consumers (catalogues) read each built
                # model's columns from the table store.
                emitter.emit_end(
                    status="success",
                    metrics={
                        "dbt_args": build_args,
                        **_build_facts(
                            artifact_path / "manifest.json",
                            self.build_run_results,
                            self.translator,
                            partition_key=partition_key,
                        ),
                    },
                )
                telemetry.emit_metric(
                    name="transform.duration_seconds",
                    value=elapsed,
                    unit="seconds",
                    payload={"models": model_names},
                )

            # 3. Emit lineage from the manifest left by the build.
            manifest_path = artifact_path / "manifest.json"

            _emit_dbt_lineage(
                manifest_path,
                self.translator,
                lineage_emitter=lineage,
            )

            # Catalog introspection is explicit, not part of every model build.
            # A docs failure must not fail the transform, so its result is ignored.
            if parameters.get("generate_docs", False):
                docs_args = [
                    "docs",
                    "generate",
                    "--profiles-dir",
                    str(profiles_dir),
                    "--target",
                    self.target,
                ]
                docs_args.extend(self._artifact_args(artifact_path))
                self._run_command(docs_args)

            if skip_build:
                elapsed = time.time() - start_time

            summary = _parse_dbt_summary(result_stdout)
            counts_source = "skip_build"
            counts = {
                "models_built": 0,
                "models_failed": 0,
                "tests_passed": 0,
                "tests_failed": 0,
            }
            if not skip_build:
                counts_source = "run_results"
                counts = (
                    _parse_run_results_counts(self.build_run_results)
                    if self.build_run_results
                    else None
                )
                counts = counts or {
                    "models_built": -1,
                    "models_failed": -1,
                    "tests_passed": -1,
                    "tests_failed": -1,
                }
                if counts["models_built"] < 0:
                    counts_source = "summary_only_combined"

            return TransformationResult(
                status="success",
                models_built=counts["models_built"],
                models_failed=counts["models_failed"],
                tests_passed=counts["tests_passed"],
                tests_failed=counts["tests_failed"],
                metadata={
                    "total_elapsed_seconds": elapsed,
                    "dbt_output": result_stdout,
                    "dbt_summary": summary,
                    "counts_source": counts_source,
                    **({"build_history": build_history} if build_history is not None else {}),
                },
            )

        except Exception as exc:
            elapsed = time.time() - start_time
            # Only a build that ran left results of its own in this folder.
            facts = (
                _build_facts(
                    artifact_path / "manifest.json",
                    self.build_run_results,
                    self.translator,
                    partition_key=partition_key,
                )
                if self.build_run_results
                else {}
            )
            emitter.emit_end(status="failure", error=str(exc), metrics=facts)
            telemetry.emit_log(
                name="transform.failure",
                level="error",
                payload={
                    "error": str(exc),
                    "elapsed_seconds": elapsed,
                    "models": model_names,
                },
            )
            return TransformationResult(
                status="failure",
                models_built=0,
                models_failed=0,
                tests_passed=0,
                tests_failed=0,
                metadata={"error": str(exc)},
                error=str(exc),
            )
