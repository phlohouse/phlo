"""What a broken rule of a contract is called."""

import pandas as pd
import pandera.pandas as pa
import pytest

from phlo_dlt.rule_words import rule_words

CHECK = pa.Check


@pytest.mark.parametrize(
    ("check", "words"),
    [
        (CHECK.gt(0), "is not more than 0"),
        (CHECK.ge(0), "is not at least 0"),
        (CHECK.lt(1.5), "is not less than 1.5"),
        (CHECK.le(2), "is not at most 2"),
        (CHECK.eq("a"), "is not a"),
        (CHECK.ne(3), "is 3"),
        (CHECK.in_range(0, 5), "is not between 0 and 5"),
        (CHECK.isin(["paid", "open"]), "is not one of 'paid', 'open'"),
        (CHECK.isin(list(range(12))), "is not one of 0, 1, 2, 3, 4, 5, 6, 7, 8, 9 and 2 more"),
        (CHECK.notin([1]), "is one of 1"),
        (CHECK.str_matches("^a(b)$"), "does not match '^a(b)$'"),
        (CHECK.str_startswith("x"), "does not start with 'x'"),
        (CHECK.str_length(1, 3), "is not between 1 and 3 characters long"),
        (CHECK.str_length(min_value=2), "is not at least 2 characters long"),
        (CHECK.str_length(max_value=2), "is not at most 2 characters long"),
        (CHECK.gt(pd.Timestamp("2024-01-01")), "is not more than 2024-01-01 00:00:00"),
        (CHECK(lambda s: s > 0, error="must be paid"), "fails: must be paid"),
    ],
)
def test_a_rule_of_pandera_is_said_in_words(check, words) -> None:
    assert rule_words(check.error) == words


@pytest.mark.parametrize(
    ("name", "words"),
    [
        ("not_nullable", "has empty values"),
        ("dtype('int64')", "is not int64"),
        ("coerce_dtype('int64')", "cannot be read as int64"),
        ("<lambda>", "fails a check that has no name"),
        ("paid_in_full", "fails the check paid_in_full"),
        ("unique_values_eq([1, 2])", "fails: unique_values_eq([1, 2])"),
    ],
)
def test_other_rules_keep_their_name(name, words) -> None:
    assert rule_words(name) == words
