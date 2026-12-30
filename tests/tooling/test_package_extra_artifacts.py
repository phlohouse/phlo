"""Exercise optional provider imports from installed wheels without source paths."""

from __future__ import annotations

import os
import subprocess
import sys
import textwrap
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def _run(*args: str, cwd: Path) -> None:
    env = {
        key: value
        for key, value in os.environ.items()
        if key not in {"PYTHONPATH", "PHLO_DEV_SOURCE"}
    }
    result = subprocess.run(args, cwd=cwd, env=env, capture_output=True, text=True, check=False)
    assert result.returncode == 0, f"{args}:\n{result.stdout}\n{result.stderr}"


def test_api_and_pandera_wheels_report_missing_extras(tmp_path: Path) -> None:
    wheels = tmp_path / "wheels"
    packages = ("phlo", "phlo-api", "phlo-pandera", "phlo-postgres")
    with ThreadPoolExecutor(max_workers=len(packages)) as pool:
        list(
            pool.map(
                lambda pkg: _run(
                    "uv", "build", "--wheel", "--package", pkg, "--out-dir", str(wheels), cwd=ROOT
                ),
                packages,
            )
        )

    cases = (
        (
            "phlo-api",
            "phlo-dagster",
            "dagster",
            "from phlo_api.observatory_api.dagster import _dagster_operations\n"
            "_dagster_operations()",
        ),
        (
            "phlo-pandera",
            "phlo-trino",
            "trino",
            "from types import SimpleNamespace\n"
            "from phlo_pandera.query_engines import resolve_query_engine\n"
            "resolve_query_engine(\n"
            "    SimpleNamespace(resources={}, get_resource=lambda name: None), 'trino'\n"
            ")",
        ),
    )

    def _verify_case(case: tuple[str, str, str, str]) -> None:
        package, provider, extra, code = case
        environment = tmp_path / package
        _run("uv", "venv", "--python", sys.executable, str(environment), cwd=tmp_path)
        python = environment / "bin/python"
        wheel = next(wheels.glob(f"{package.replace('-', '_')}-*.whl"))
        _run(
            "uv",
            "pip",
            "install",
            "--python",
            str(python),
            "--find-links",
            str(wheels),
            str(wheel),
            cwd=tmp_path,
        )
        script = (
            "import importlib.metadata as metadata\n"
            "import importlib.util\n"
            f"assert importlib.util.find_spec('{provider.replace('-', '_')}') is None\n"
            f"assert any('{provider}' in req and 'extra ==' in req "
            f"for req in metadata.requires('{package}'))\n"
            "try:\n"
            f"{textwrap.indent(code, '    ')}\n"
            "except ImportError as exc:\n"
            f"    assert '{package}[{extra}]' in str(exc), exc\n"
            "else:\n"
            "    raise AssertionError('missing-extra import succeeded')\n"
        )
        _run(str(python), "-c", script, cwd=tmp_path)

    with ThreadPoolExecutor(max_workers=len(cases)) as pool:
        list(pool.map(_verify_case, cases))
