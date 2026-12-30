"""Reading a service manifest twice gives data that share nothing."""

from pathlib import Path

from phlo.plugins._service_yaml import load_service_yaml


def test_changing_what_was_read_changes_no_later_read(tmp_path: Path) -> None:
    path = tmp_path / "service.yaml"
    path.write_text(
        "name: demo\nenv: {A: 1}\nports: [{host: 80}]\n"
        "groups: !!set {admin}\npairs: !!pairs [{first: {x: 1}}]\n",
        encoding="utf-8",
    )
    before = load_service_yaml(path)

    changed = load_service_yaml(path)
    changed["env"]["A"] = 2
    changed["ports"][0]["host"] = 81
    changed["groups"].add("guest")
    changed["pairs"][0][1]["x"] = 2

    assert load_service_yaml(path) == before
