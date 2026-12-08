"""The shared deprecation helpers warn once per use, name the release and count it."""

from __future__ import annotations

import types

import click
import pytest
from click.testing import CliRunner

from phlo import deprecation

pytestmark = pytest.mark.core_regression


@pytest.fixture
def uses(monkeypatch: pytest.MonkeyPatch) -> list[tuple[str, str]]:
    recorded: list[tuple[str, str]] = []
    monkeypatch.setattr(
        deprecation,
        "record_deprecated_use",
        lambda subject, *, surface: recorded.append((subject, surface)),
    )
    return recorded


def test_message_names_the_removal_release_and_replacement() -> None:
    assert deprecation.deprecation_message(
        "phlo.old", removed_in="0.21.0", replacement="phlo.new"
    ) == ("phlo.old is deprecated and will be removed in 0.21.0. Use phlo.new instead.")
    assert deprecation.deprecation_message("x", removed_in="1.0.0", replacement=None).endswith(
        "It has no replacement."
    )
    with pytest.raises(ValueError, match="release"):
        deprecation.deprecation_message("x", removed_in="soon", replacement=None)


def test_deprecated_function_warns_counts_and_still_works(uses: list) -> None:
    @deprecation.deprecated("phlo.old", removed_in="0.21.0", replacement="phlo.new")
    def old(value: int) -> int:
        return value + 1

    with pytest.warns(DeprecationWarning, match="removed in 0.21.0"):
        assert old(1) == 2
    assert uses == [("phlo.old", "python")]


def test_deprecated_class_warns_on_instantiation(uses: list) -> None:
    @deprecation.deprecated("phlo.Old", removed_in="0.21.0", replacement="phlo.New")
    class Old:
        def __init__(self, value: int) -> None:
            self.value = value

    with pytest.warns(DeprecationWarning, match="phlo.Old"):
        assert Old(3).value == 3
    assert uses == [("phlo.Old", "python")]


def test_module_aliases_warn_and_resolve_and_unknown_names_raise(uses: list) -> None:
    getattr_ = deprecation.deprecated_attributes(
        "phlo.mod", {"old": deprecation.DeprecatedAlias(lambda: 42, "0.21.0", "phlo.mod.new")}
    )
    module = types.ModuleType("phlo.mod")
    # reason: a module-level __getattr__ (PEP 562) is how deprecated_attributes is installed
    module.__getattr__ = getattr_  # type: ignore[method-assign]
    with pytest.warns(DeprecationWarning, match="phlo.mod.old"):
        assert getattr_("old") == 42
    with pytest.raises(AttributeError):
        getattr_("missing")
    assert uses == [("phlo.mod.old", "python")]


def test_option_callback_tells_cli_users_on_stderr(uses: list) -> None:
    @click.command()
    @click.option("--new", "value", default="d")
    @click.option(
        "--old",
        "old_value",
        hidden=True,
        callback=deprecation.deprecated_option_callback(
            "phlo cmd --old", removed_in="0.21.0", replacement="--new"
        ),
    )
    def cmd(value: str, old_value: str | None) -> None:
        click.echo(old_value if old_value is not None else value)

    result = CliRunner().invoke(cmd, ["--old", "x"])
    assert result.exit_code == 0 and result.stdout == "x\n"
    assert "phlo cmd --old is deprecated and will be removed in 0.21.0" in result.stderr
    quiet = CliRunner().invoke(cmd, ["--new", "y"])
    assert quiet.stdout == "y\n" and quiet.stderr == ""
    assert uses == [("phlo cmd --old", "cli")]


def test_usage_metric_name_is_stable() -> None:
    assert deprecation._usage_metric_name("GET /api/plugins") == "phlo.legacy.get_api_plugins.uses"
