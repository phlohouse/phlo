"""phlo.toml split over several files, as the parts of phlo beside the engine read it."""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

from phlo.config.workspace_files import read_workspace_document, workspace_file_names

if TYPE_CHECKING:
    from pathlib import Path


def _write(root: Path, **texts: str) -> None:
    for name, text in texts.items():
        path = root / name.replace("__", "/").replace("_toml", ".toml")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")


def test_contracts_and_included_files_are_read_with_phlo_toml(tmp_path: Path) -> None:
    _write(
        tmp_path,
        phlo_toml='include = ["config/*.toml"]\n[transform]\nengine = "duckdb"\n',
        config__times_toml='[phlo_transform.schedules]\n"gold.*" = "0 6 * * *"\n',
        contracts__gold__sales_toml='[model."gold.sales".contract]\nenforced = true\n',
    )
    assert read_workspace_document(tmp_path) == {
        "transform": {"engine": "duckdb"},
        "phlo_transform": {"schedules": {"gold.*": "0 6 * * *"}},
        "model": {"gold.sales": {"contract": {"enforced": True}}},
    }
    assert workspace_file_names(tmp_path) == [
        "phlo.toml",
        "config/times.toml",
        "contracts/gold/sales.toml",
    ]


def test_one_contract_in_two_files_is_refused(tmp_path: Path) -> None:
    contract = "[model.sales.contract]\nenforced = true\n"
    _write(tmp_path, phlo_toml=contract, contracts__sales_toml=contract)
    with pytest.raises(ValueError, match=r"phlo\.toml and contracts/sales\.toml"):
        read_workspace_document(tmp_path)
