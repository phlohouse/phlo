"""What a person asked for a staged run is kept in a file named after the run, and nowhere else."""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

from phlo.wap_discard import WapDiscards
from phlo.wap_requests import WapRequestError, WapRequests
from phlo.wap_settle import WapSettlements

if TYPE_CHECKING:
    from pathlib import Path


@pytest.fixture(params=[WapDiscards, WapSettlements])
def requests(request: pytest.FixtureRequest, tmp_path: Path) -> WapRequests:
    return request.param(tmp_path)


@pytest.mark.parametrize("run", ["", "../r1", "a/b", ".hidden", "r1\n", "r 1", "r" * 129])
def test_a_name_that_is_no_run_never_becomes_a_path(requests: WapRequests, run: str) -> None:
    with pytest.raises(WapRequestError, match="Invalid WAP run ID"):
        requests.path(run)


def test_a_run_has_one_file_in_the_folder_of_its_kind(requests: WapRequests) -> None:
    for run in ("r1", "R.1_a-b", "r" * 128):
        assert requests.path(run) == requests.directory / f"{run}.json"
