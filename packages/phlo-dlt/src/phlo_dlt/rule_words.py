"""Says in words which rule of a contract a value broke.

Pandera names its own rules as calls, such as ``greater_than(0)``. People read
what broke in a failed run, beside a rejected row and in Observatory.
"""

from __future__ import annotations

import ast
import re

_CALL = re.compile(r"(\w+)\((.*)\)", re.DOTALL)
_PLAIN = {
    "not_nullable": "has empty values",
    "field_uniqueness": "has repeated values",
    "<lambda>": "fails a check that has no name",
}
_WITH_VALUE = {
    "greater_than": "is not more than {}",
    "greater_than_or_equal_to": "is not at least {}",
    "less_than": "is not less than {}",
    "less_than_or_equal_to": "is not at most {}",
    "equal_to": "is not {}",
    "not_equal_to": "is {}",
    "isin": "is not one of {}",
    "notin": "is one of {}",
    "str_matches": "does not match {}",
    "str_contains": "does not contain {}",
    "str_startswith": "does not start with {}",
    "str_endswith": "does not end with {}",
    "dtype": "is not {}",
    "coerce_dtype": "cannot be read as {}",
}
_TYPES = frozenset({"dtype", "coerce_dtype"})
_MOST_LISTED = 10


def rule_words(check: str) -> str:
    """What is wrong with a column that fails ``check``, to follow the column's name.

    A rule of the project's own is given by its name or by what it says.
    """
    if known := _PLAIN.get(check):
        return known
    if call := _CALL.fullmatch(check):
        rule, given = call[1], call[2]
        if rule in _TYPES:
            return _WITH_VALUE[rule].format(given.strip("'\""))
        if rule in _WITH_VALUE:
            return _WITH_VALUE[rule].format(_value(given))
        if rule in ("in_range", "str_length") and (between := _between(rule, given)):
            return between
    return f"fails: {check}" if " " in check else f"fails the check {check}"


def _value(given: str) -> str:
    """The value as it was given, and a list without its brackets."""
    try:
        value = ast.literal_eval(given)
    except (ValueError, SyntaxError):
        return given  # Such as a date, which is not written as Python writes it.
    if not isinstance(value, (list, tuple, set)):
        return repr(value)
    listed = [repr(item) for item in value]
    more = len(listed) - _MOST_LISTED
    return ", ".join(listed[:_MOST_LISTED]) + (f" and {more} more" if more > 0 else "")


def _between(rule: str, given: str) -> str | None:
    ends = [end.strip() for end in given.split(",")]
    if len(ends) != 2:
        return None
    low, high = (None if end == "None" else end for end in ends)
    unit = " characters long" if rule == "str_length" else ""
    if low is not None and high is not None:
        return f"is not between {low} and {high}{unit}"
    if low is not None:
        return f"is not at least {low}{unit}"
    return f"is not at most {high}{unit}" if high is not None else None
