"""``phlo migrate domains``: an older project gets one folder for each domain."""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest
from click.testing import CliRunner

from phlo.cli.commands.migrate import migrate_group
from phlo.codemods.domains import apply, plan
from phlo.exceptions import PhloConfigError
from phlo.orchestrators.pipelines import import_project_pipelines
from phlo.project_layout import refuse_old_layout


def _project(root: Path, files: dict[str, str]) -> Path:
    for name, text in files.items():
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).write_text(text)
    return root


def _files(root: Path) -> set[str]:
    return {path.relative_to(root).as_posix() for path in root.rglob("*") if path.is_file()}


def _load(table: str, group: str) -> str:
    return (
        "import phlo\n"
        f"from workflows.schemas.{group} import Row\n\n\n"
        f'@phlo.ingest(table_name="{table}", group="{group}", validation_schema=Row)\n'
        f"def {table}(partition_date: str): ...\n"
    )


SHOP = {
    "phlo.yaml": "name: shop\n",
    "phlo.toml": 'name = "shop"\n',
    "workflows/__init__.py": '"""User workflows."""\n',
    "workflows/ingestion/__init__.py": "",
    "workflows/ingestion/shop/orders.py": _load("orders", "shop"),
    "workflows/ingestion/diabetes/glucose.py": _load("glucose", "diabetes"),
    "workflows/schemas/__init__.py": "",
    "workflows/schemas/shop.py": "class Row: ...\n",
    "workflows/schemas/diabetes.py": "class Row: ...\n",
    "workflows/quality/shop.py": '@phlo.quality(table="raw.orders")\ndef ok(): ...\n',
    "transforms/silver/orders_clean.sql": "select * from raw.orders\n",
    "transforms/gold/revenue.sql": "select sum(total) from silver.orders_clean\n",
    "transforms/gold/everything.sql": "select * from raw.orders, raw.glucose g join raw.glucose\n",
    "tests/revenue_is_positive.sql": "select * from gold.revenue where total < 0\n",
    "tests/test_orders.py": "from workflows.ingestion.shop import orders\n",
    "semantic/shop.yml": "models:\n  - name: orders\n    table: gold.revenue\n",
    "reports/diabetes.md": "```sql\nselect * from raw.glucose\n```\n",
}


def test_each_file_goes_to_the_domain_that_its_folder_group_or_tables_name(tmp_path: Path) -> None:
    planned = plan(_project(tmp_path, SHOP))
    assert planned.moves == {
        "workflows/__init__.py": "domains/__init__.py",
        "workflows/ingestion/shop/orders.py": "domains/shop/ingest/orders.py",
        "workflows/ingestion/diabetes/glucose.py": "domains/diabetes/ingest/glucose.py",
        "workflows/schemas/shop.py": "domains/shop/schemas.py",
        "workflows/schemas/diabetes.py": "domains/diabetes/schemas.py",
        "workflows/quality/shop.py": "domains/shop/checks/shop.py",
        "transforms/silver/orders_clean.sql": "domains/shop/transform/silver/orders_clean.sql",
        "transforms/gold/revenue.sql": "domains/shop/transform/gold/revenue.sql",
        "transforms/gold/everything.sql": "domains/shared/transform/gold/everything.sql",
        "tests/revenue_is_positive.sql": "domains/shop/checks/revenue_is_positive.sql",
        "semantic/shop.yml": "domains/shop/metrics/shop.yml",
        "reports/diabetes.md": "domains/diabetes/reports/diabetes.md",
    }
    # Planning changes nothing.
    assert _files(tmp_path) == set(SHOP)

    apply(planned)

    dropped = {"workflows/ingestion/__init__.py", "workflows/schemas/__init__.py"}
    assert _files(tmp_path) == (set(SHOP) - set(planned.moves) - dropped) | set(
        planned.moves.values()
    )
    assert not (tmp_path / "workflows").exists() and not (tmp_path / "semantic").exists()
    assert (tmp_path / "tests/test_orders.py").read_text() == (
        "from domains.shop.ingest import orders\n"
    )
    assert not plan(tmp_path).needed


def test_a_moved_project_imports(tmp_path: Path) -> None:
    root = _project(
        tmp_path,
        {
            "workflows/__init__.py": "",
            "workflows/schemas/shop.py": "NAME = 'row'\nOTHER = 2\n",
            "workflows/ingestion/shop.py": (
                "from pathlib import Path\n"
                "from ..schemas import shop\n"
                "from ..schemas.shop import (\n    NAME,  # kept\n)\n"
                "import workflows.schemas.shop as again\n"
                "from workflows.schemas import shop as rows\n"
                "ROOT = Path(__file__).resolve().parents[2]\n"
                'SAID = (ROOT / "data.txt").read_text()\n'
                "assert shop is again is rows\n"
            ),
            "data.txt": "here",
        },
    )
    apply(plan(root, "shop"))
    done = subprocess.run(
        [sys.executable, "-c", "import domains.shop.ingest.shop as s; print(s.SAID, s.NAME)"],
        cwd=root,
        capture_output=True,
        text=True,
        check=True,
    )
    assert done.stdout.split() == ["here", "row"]
    assert "    NAME,  # kept\n" in (root / "domains/shop/ingest/shop.py").read_text()


def test_what_names_the_old_places_and_commands_follows(tmp_path: Path) -> None:
    root = _project(
        tmp_path,
        SHOP
        | {
            "pyproject.toml": '[tool.setuptools.packages.find]\ninclude = ["workflows*"]\n',
            ".env": "PHLO_WORKFLOWS_PATH=workflows\n",
            "README.md": (
                "Loads are in `workflows/ingestion/shop/`. Run `phlo materialize dlt_orders`,\n"
                "or `phlo workflow create`. CI is in `.github/workflows/ci.yml`.\n"
            ),
            ".github/workflows/ci.yml": (
                "jobs:\n  a:\n    steps:\n      - run: phlo workflow check workflows/\n"
            ),
            "scripts/go.py": 'RUN = ["phlo", "materialize", "x"]\nAT = ROOT / "workflows" / "schemas" / "shop.py"\n',
        },
    )
    apply(plan(root))
    assert (root / "pyproject.toml").read_text().endswith('include = ["domains*"]\n')
    assert (root / ".env").read_text() == "PHLO_DOMAINS_PATH=domains\n"
    assert (root / "README.md").read_text() == (
        "Loads are in `domains/shop/ingest/`. Run `phlo run dlt_orders`,\n"
        "or `phlo pipeline create`. CI is in `.github/workflows/ci.yml`.\n"
    )
    assert "phlo pipeline check domains/" in (root / ".github/workflows/ci.yml").read_text()
    assert (root / "scripts/go.py").read_text() == (
        'RUN = ["phlo", "run", "x"]\nAT = ROOT / "domains" / "shop" / "schemas.py"\n'
    )


def test_settings_of_a_workflow_join_the_other_settings(tmp_path: Path) -> None:
    root = _project(
        tmp_path,
        {
            "phlo.yaml": (
                "name: shop\n# Kept.\nsettings:\n  days: 3\n  shop:\n    days: 4\n    size: 1\n"
                "workflows:\n  shop:\n    settings:\n      days: 5\n"
            ),
            "workflows/shop/load.py": "import phlo\n",
        },
    )
    apply(plan(root))
    text = (root / "phlo.yaml").read_text()
    assert text.startswith("name: shop\n# Kept.\n") and "workflows" not in text
    from phlo.config import pipeline_settings

    said = pipeline_settings("shop", project_root=root)
    assert (said.days, said.size) == (5, 1)


@pytest.mark.parametrize(
    ("before", "after"),
    [
        (
            "# The shop.\nname: shop\nsettings:\n  # For all.\n  days: 3 # kept\n"
            "  shop:\n    # Its own.\n    size: 1\n    days: 4\n\n# Services.\nservices: {}\n",
            "# The shop.\nname: shop\nsettings:\n  # For all.\n  days: 3 # kept\n"
            "  shop:\n    # Its own.\n    size: 1\n    days: 5\n\n# Services.\nservices: {}\n",
        ),
        (
            "settings:\n  days: 3  # for all\n# Services.\nservices: {}\n",
            "settings:\n  days: 3  # for all\n  shop:\n    days: 5\n# Services.\nservices: {}\n",
        ),
        (
            "settings: {days: 3, shop: {size: 1}}\nname: shop\n",
            "settings:\n  days: 3\n  shop:\n    size: 1\n    days: 5\nname: shop\n",
        ),
        ("settings:\nname: shop\n", "settings:\n  shop:\n    days: 5\nname: shop\n"),
        ("name: shop", "name: shop\nsettings:\n  shop:\n    days: 5\n"),
        ("", "settings:\n  shop:\n    days: 5\n"),
    ],
)
def test_the_rest_of_phlo_yaml_keeps_its_comments(tmp_path: Path, before: str, after: str) -> None:
    old = "workflows:\n  shop:\n    # Gone.\n    settings:\n      days: 5\n"
    root = _project(
        tmp_path, {"phlo.yaml": old + before, "workflows/shop/load.py": "import phlo\n"}
    )
    apply(plan(root))
    assert (root / "phlo.yaml").read_text() == after


def test_dbt_gets_a_folder_of_its_own_and_still_finds_its_models(tmp_path: Path) -> None:
    root = _project(
        tmp_path,
        {
            "workflows/shop/ingestion.py": "import phlo\n",
            "workflows/shop/models/orders.sql": "select 1\n",
            "workflows/transforms/dbt/dbt_project.yml": 'model-paths: ["../../shop/models"]\n',
            "workflows/transforms/dbt/models/x.sql": "select 1\n",
        },
    )
    apply(plan(root))
    assert _files(root) == {
        "domains/__init__.py",
        "domains/shop/ingest.py",
        "domains/shop/transform/orders.sql",
        "dbt/dbt_project.yml",
        "dbt/models/x.sql",
    }
    assert (root / "dbt/dbt_project.yml").read_text() == (
        'model-paths: ["../domains/shop/transform"]\n'
    )


def test_a_model_keeps_its_name(tmp_path: Path) -> None:
    root = _project(
        tmp_path,
        {
            "phlo.toml": "",
            "transforms/loose.sql": "select 1\n",
            "workflows/shop/transforms/daily/sales.sql": "select 1\n",
        },
    )
    planned = plan(root, "shop")
    assert planned.moves["transforms/loose.sql"] == "domains/shop/transform/default/loose.sql"
    # The folder was part of the name of a model in the schema shop.
    assert planned.created["domains/shop/transform/transform.toml"] == 'namespace = "shop"\n'


def test_the_domain_can_be_said_for_files_without_one(tmp_path: Path) -> None:
    root = _project(
        tmp_path,
        {
            "workflows/ingestion/a.py": "import phlo\n\n\n@phlo.ingest\ndef a(): ...\n",
            "workflows/ingestion/b.py": "import phlo\n\n\n@phlo.ingest\ndef b(): ...\n",
            "workflows/schedules/all.py": "X = 1\n",
        },
    )
    assert plan(root).moves["workflows/schedules/all.py"] == "domains/shared/schedules/all.py"
    assert set(plan(root, "shop").moves.values()) == {
        "domains/shop/ingest/a.py",
        "domains/shop/ingest/b.py",
        "domains/shop/schedules/all.py",
    }


def test_two_files_are_never_put_in_one_place(tmp_path: Path) -> None:
    root = _project(
        tmp_path,
        {
            "workflows/shop/ingestion/orders.py": "A = 1\n",
            "domains/shop/ingest/orders.py": "B = 1\n",
        },
    )
    with pytest.raises(PhloConfigError, match="which is there already"):
        plan(root)


def test_what_an_install_wrote_stays_as_it_is(tmp_path: Path) -> None:
    """A container installs the project as root, so nobody else can change these files."""
    sources = "shop.egg-info/SOURCES.txt"
    root = _project(tmp_path, SHOP | {sources: "workflows/ingestion/shop/orders.py\n"})
    planned = plan(root)
    assert sources not in {edit.was_at for edit in planned.edits}
    apply(planned)
    assert (root / sources).read_text() == "workflows/ingestion/shop/orders.py\n"


@pytest.mark.parametrize("locked", ["tests/test_orders.py", "workflows/schemas"])
def test_files_that_only_root_can_change_are_named_before_anything_moves(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, locked: str
) -> None:
    root = _project(tmp_path, SHOP)
    monkeypatch.setattr(os, "access", lambda path, _mode: Path(path) != root / locked)
    with pytest.raises(PhloConfigError, match=f"You may not change {locked}") as refused:
        plan(root)
    assert f"sudo chown -R $(id -u):$(id -g) {locked}" in str(refused.value)
    assert _files(root) == set(SHOP)


def test_a_locked_folder_that_only_gets_a_new_file_is_named_too(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = _project(tmp_path, {"workflows/ingestion/shop/orders.py": _load("orders", "shop")})
    (root / "domains/shop/ingest").mkdir(parents=True)
    monkeypatch.setattr(os, "access", lambda path, _mode: Path(path) != root / "domains")
    with pytest.raises(PhloConfigError, match=r"change domains\n"):
        plan(root)


def test_a_file_that_cannot_be_read_never_moves_as_if_it_were_empty(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = _project(tmp_path, SHOP | {"notes.md": "workflows/"})
    secret = {root / "notes.md"}
    read = Path.read_bytes

    def refused(path: Path) -> bytes:
        if path in secret:
            raise PermissionError(path)
        return read(path)

    monkeypatch.setattr(Path, "read_bytes", refused)
    assert "notes.md is not yours to read. Check it for the old folders." in plan(root).notes
    secret.add(root / "workflows/schemas/shop.py")
    with pytest.raises(PhloConfigError, match="You may not change workflows/schemas/shop.py"):
        plan(root)


def test_compiled_files_of_a_container_do_not_stop_the_move(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    compiled = "workflows/schemas/__pycache__/shop.cpython-312.pyc"
    root = _project(tmp_path, SHOP | {compiled: ""})
    unlink = Path.unlink

    def refused(path: Path, missing_ok: bool = False) -> None:
        if path.suffix == ".pyc":
            raise PermissionError(path)
        unlink(path, missing_ok=missing_ok)

    monkeypatch.setattr(Path, "unlink", refused)
    apply(plan(root))
    assert {path for path in _files(root) if path.startswith("workflows/")} == {compiled}
    refuse_old_layout(root)


def test_the_command_shows_first_and_writes_when_told(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(_project(tmp_path, SHOP))
    shown = CliRunner().invoke(migrate_group, ["domains", "--diff"])
    assert shown.exit_code == 0, shown.output
    assert re.search(r"workflows/schemas/shop.py +domains/shop/schemas.py", shown.output)
    assert "+from domains.shop.schemas import Row" in shown.output
    assert "Nothing has changed yet" in shown.output and _files(tmp_path) == set(SHOP)

    written = CliRunner().invoke(migrate_group, ["domains", "--write", "--json"])
    assert written.exit_code == 0, written.output
    assert json.loads(written.output)["data"]["written"] is True
    assert (tmp_path / "domains/shop/ingest/orders.py").exists()

    again = CliRunner().invoke(migrate_group, ["domains"])
    assert "has a folder for each domain already" in again.output


def test_a_project_in_the_old_folders_is_told_which_command_moves_it(tmp_path: Path) -> None:
    with pytest.raises(PhloConfigError, match="phlo migrate domains"):
        import_project_pipelines(_project(tmp_path, SHOP))
    assert import_project_pipelines(tmp_path / "reports") is False


def test_permissions_and_settings_get_the_words_that_changed_with_the_folders(
    tmp_path: Path,
) -> None:
    root = _project(
        tmp_path,
        {
            "phlo.yaml": "name: shop\nagents:\n  asset_materialize: auto\n",
            "access/policies.yaml": (
                "policies:\n  - action: dataset.query\n    resource:\n"
                '      type: dataset\n      id_pattern: "public.*"\n'
            ),
            "workflows/ingestion/shop/read.py": "rows = dataset.read()\n",
            "README.md": "Run `phlo dataset list`.\n",
        },
    )

    apply(plan(root))

    assert "asset_run: auto" in (root / "phlo.yaml").read_text()
    assert (root / "access/policies.yaml").read_text() == (
        "policies:\n  - action: table.query\n    resource:\n"
        '      type: table\n      id_pattern: "public.*"\n'
    )
    assert "dataset.read()" in (root / "domains/shop/ingest/read.py").read_text()
    assert "phlo products list" in (root / "README.md").read_text()
