"""Each upgrade adoption must target the volume its service now mounts."""

from pathlib import Path

import yaml

from phlo_openmetadata.upgrade_adoptions import DATA_ADOPTIONS

SERVICES = Path(__file__).parents[1] / "src" / "phlo_openmetadata"


def test_adoptions_match_the_service_volumes() -> None:
    assert {adoption.service for adoption in DATA_ADOPTIONS} == {
        "openmetadata-mysql",
        "openmetadata-elasticsearch",
    }
    for adoption in DATA_ADOPTIONS:
        spec = yaml.safe_load((SERVICES / f"{adoption.service}-setup.yaml").read_text())
        assert f"{adoption.volume}:{adoption.path}" in spec["compose"]["volumes"]
