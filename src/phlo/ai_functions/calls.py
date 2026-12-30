"""The ``ai_*`` functions, and how a call of one reads in SQL."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from typing import TYPE_CHECKING, Literal

from sqlglot import exp
from sqlglot.dialects.dialect import Dialect
from sqlglot.errors import SqlglotError
from sqlglot.tokens import TokenType

from phlo.capabilities.read_only_query import ReadOnlyQueryInvalid

if TYPE_CHECKING:
    from collections.abc import Iterator

FunctionName = Literal["ai_classify", "ai_filter", "ai_extract", "ai_complete"]
USAGE: dict[FunctionName, str] = {
    "ai_classify": "ai_classify(text, ['one', 'two'])",
    "ai_filter": "ai_filter(text, 'a question with yes or no')",
    "ai_extract": "ai_extract(text, 'what to find')",
    "ai_complete": "ai_complete(prompt)",
}
_MOST_GROUPS = 200
_MENTIONED = re.compile(rf"\b(?:{'|'.join(USAGE)})\b", re.IGNORECASE)


@dataclass(frozen=True)
class Asked:
    """What a function asks about each text: the same for every row."""

    function: FunctionName
    # The groups of ai_classify, or the one thing that ai_filter and ai_extract are after.
    options: tuple[str, ...] = ()

    @property
    def key(self) -> str:
        """The same text for the same question, also in another process."""
        return json.dumps([self.function, *self.options])


@dataclass(frozen=True)
class Call:
    """One call in a query."""

    node: exp.Expr
    asked: Asked
    text: exp.Expr


def mentions_a_function(sql: str) -> bool:
    """Whether ``sql`` calls one of the functions, in whatever dialect or template it is written.

    A name in a comment or between quotes is no call. SQL that cannot be read counts as one.
    """
    if not _MENTIONED.search(sql):
        return False
    read = False
    # They differ in what a backslash does in a string, so they see strings end elsewhere.
    for dialect in ("", "clickhouse"):
        try:
            tokens = Dialect.get_or_raise(dialect).tokenize(sql)
        except SqlglotError:
            continue
        read = True
        for before, name, after in zip([None, *tokens], tokens, tokens[1:], strict=False):
            # Trino's own ai.ai.ai_classify is another function.
            if (
                name.text.lower() in USAGE
                and name.token_type is not TokenType.STRING
                and after.token_type is TokenType.L_PAREN
                and (before is None or before.token_type is not TokenType.DOT)
            ):
                return True
    return not read


def calls_in(node: exp.Expr) -> Iterator[Call]:
    """The calls in ``node``. Raises ``ReadOnlyQueryInvalid`` for one that is written wrongly."""
    for found in node.find_all(exp.AIClassify, exp.Anonymous):
        # Trino's own ai.ai.ai_classify is another function.
        if (name := _name(found)) and not isinstance(found.parent, exp.Dot):
            yield _read(found, name)


def has_call(node: exp.Expr) -> bool:
    """Whether a call is left in ``node``."""
    return any(
        _name(found) and not isinstance(found.parent, exp.Dot)
        for found in node.find_all(exp.AIClassify, exp.Anonymous)
    )


def _name(node: exp.Expr) -> FunctionName | None:
    if isinstance(node, exp.AIClassify):
        return "ai_classify"
    called = str(node.this).lower()
    return next((name for name in USAGE if name == called), None)


def _read(node: exp.Expr, name: FunctionName) -> Call:
    if isinstance(node, exp.AIClassify):
        given = [node.this, node.args.get("categories"), node.args.get("config")]
    else:
        given = list(node.expressions)
    given = [item for item in given if item is not None]
    if len(given) != (1 if name == "ai_complete" else 2):
        raise ReadOnlyQueryInvalid(f"Write {name} as {USAGE[name]}.")
    options: tuple[str, ...] = ()
    if name == "ai_classify":
        options = _groups(given[1])
    elif name != "ai_complete":
        options = (_words(given[1], name),)
    return Call(node, Asked(name, options), given[0])


def _words(node: exp.Expr, name: FunctionName) -> str:
    if not (isinstance(node, exp.Literal) and node.is_string and node.name.strip()):
        raise ReadOnlyQueryInvalid(
            f"Write {name} as {USAGE[name]}. The part in quotes has to be the same for every row."
        )
    return node.name.strip()


def _groups(node: exp.Expr) -> tuple[str, ...]:
    if not isinstance(node, exp.Array):
        raise ReadOnlyQueryInvalid(
            f"Write ai_classify as {USAGE['ai_classify']}. "
            "The groups have to be a list of words in quotes."
        )
    groups = tuple(dict.fromkeys(_words(item, "ai_classify") for item in node.expressions))
    if not 2 <= len(groups) <= _MOST_GROUPS:
        raise ReadOnlyQueryInvalid(
            f"ai_classify needs from 2 to {_MOST_GROUPS} different groups, not {len(groups)}."
        )
    return groups


__all__ = [
    "USAGE",
    "Asked",
    "Call",
    "FunctionName",
    "calls_in",
    "has_call",
    "mentions_a_function",
]
