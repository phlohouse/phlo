"""How phlo reads SQL about the project's settings."""

from __future__ import annotations

import pytest

from phlo.rbac.statements import (
    SetSettings,
    ShowSettings,
    StatementInvalid,
    is_own_sql,
    read_statements,
)


@pytest.mark.parametrize(
    ("sql", "changes"),
    [
        ("alter lakehouse set timezone = 'Europe/London'", ('timezone="Europe/London"',)),
        (
            "ALTER LAKEHOUSE SET env.PHLO_DBOS_MAX_LAUNCHES = 4, wap.enabled = FALSE",
            ("env.PHLO_DBOS_MAX_LAUNCHES=4", "wap.enabled=false"),
        ),
        (
            'ALTER LAKEHOUSE SET "api.audit"=on infrastructure.logging=\'{"max_size": "80m"}\'',
            ("api.audit=true", 'infrastructure.logging={"max_size": "80m"}'),
        ),
        ("ALTER LAKEHOUSE SET timezone = DEFAULT", ("timezone=",)),
        ("ALTER LAKEHOUSE UNSET timezone, api.audit;", ("timezone=", "api.audit=")),
        ("ALTER LAKEHOUSE SET a.b = 'it''s', c.d = '0123'", ('a.b="it\'s"', 'c.d="0123"')),
    ],
)
def test_changes_are_read_as_the_command_takes_them(sql: str, changes: tuple[str, ...]) -> None:
    assert is_own_sql(sql)
    assert read_statements(sql) == [SetSettings(changes)]


def test_show_settings() -> None:
    assert is_own_sql("-- which?\nshow settings")
    assert read_statements("SHOW SETTINGS") == [ShowSettings()]


@pytest.mark.parametrize(
    ("sql", "said"),
    [
        ("ALTER ACCOUNT SET TIMEZONE = 'UTC'", "called LAKEHOUSE"),
        ("ALTER LAKEHOUSE timezone = 'UTC'", "SHOW SETTINGS lists"),
        ("ALTER LAKEHOUSE SET timezone", "= and a value"),
        ("ALTER LAKEHOUSE SET timezone = Europe", "between single quotes"),
        ("ALTER LAKEHOUSE SET Timezone = 'UTC'", "not the name of a setting"),
        ("ALTER LAKEHOUSE SET a = 1, a = 2", "there twice"),
        ("ALTER LAKEHOUSE UNSET", "the name of a setting"),
        ("SHOW SETTINGS LIKE 'a'", "does not know what LIKE"),
    ],
)
def test_it_says_how_to_write_it(sql: str, said: str) -> None:
    assert is_own_sql(sql)
    with pytest.raises(StatementInvalid, match=said):
        read_statements(sql)
