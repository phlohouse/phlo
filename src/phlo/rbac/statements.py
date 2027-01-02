"""The SQL of phlo's own: roles, people, what each role may use and sees, and settings.

phlo reads these statements itself, and no query engine sees them. They change
the project's ``access/roles.yaml`` and ``access/policies.yaml``
(:mod:`phlo.rbac.files`), and the ``access_policies`` that hide columns and rows
(:mod:`phlo.rbac.hidden`). Those files stay the only place where access is decided.
``ALTER LAKEHOUSE`` changes the settings that ``phlo settings`` lists.
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable
from dataclasses import dataclass
from typing import Literal

from phlo.security.access_policy import label_name

# A quoted text, a run of name characters and "quoted parts", or a sign by itself.
_TOKENS = re.compile(
    r"""
      (?P<comment>--[^\n]*|/\*.*?\*/)
    | (?P<text>'(?:[^']|'')*')
    | (?P<name>(?:"(?:[^"]|"")+"|[^\s,;()='"])+)
    | (?P<sign>[,;()=])
    | (?P<space>\s+)
    | (?P<other>.)
    """,
    re.DOTALL | re.VERBOSE,
)
_WHY = re.compile(r"(?:--|/\*)\s*why:\s*(.+?)\s*(?:\*/)?$", re.IGNORECASE | re.DOTALL)
_PARTS = re.compile(r'"((?:[^"]|"")+)"|([^."]+)')
_ROLE = re.compile(r"[A-Za-z_][A-Za-z0-9_-]{0,63}")
_KEPT_WORDS = frozenset({"all", "none"})
_CHANGES_ROWS = frozenset({"INSERT", "UPDATE", "DELETE"})
_WHO = frozenset({"ROLE", "ROLES", "USER", "USERS"})
_SETTING = re.compile(r"[a-z][A-Za-z0-9_.-]{0,127}")
_NUMBER = re.compile(r"-?\d+(\.\d+)?")
_SWITCH = {"TRUE": "true", "ON": "true", "FALSE": "false", "OFF": "false"}
_SETTINGS = (
    "Write ALTER LAKEHOUSE SET timezone = 'Europe/London', or ALTER LAKEHOUSE UNSET timezone to "
    "go back to what phlo does by itself. SHOW SETTINGS lists the names."
)
_MASK = (
    "To hide a column, write ALTER TABLE sales.customers ALTER COLUMN email "
    "SET MASK '***' FOR ROLE analyst, or EXCEPT ROLE and who still sees it."
)
_ROW_FILTER = (
    "To hide rows, write ALTER TABLE sales.customers SET ROW FILTER region = 'EU' FOR ROLE analyst."
)

_NOT_PERSONAL = (
    "When a column is no personal data, write ALTER TABLE sales.customers ALTER COLUMN nickname "
    "SET NOT PERSONAL DATA. With DROP in place of SET, phlo looks at it again."
)

_LABEL = (
    "To label a column, write ALTER TABLE sales.customers ALTER COLUMN email SET LABEL personal. "
    "To hide every column with that label, write ALTER LABEL personal HIDE EXCEPT ROLE admin."
)
_NAMES_ROLES = (
    "A rule about a label names a role, because it holds in many tables at once. Write ROLE and "
    "its name; you can add USER and a person after it."
)

Privilege = Literal["select", "write"]
Kind = Literal["user", "service", "role"]


class StatementInvalid(ValueError):
    """The statement is one of phlo's own, and not written the way phlo reads it."""


@dataclass(frozen=True, slots=True)
class Tables:
    """The tables a grant is about: one, all of a schema, or all there are."""

    pattern: str

    def __str__(self) -> str:
        if self.pattern == "*":
            return "every table"
        schema, _, table = self.pattern.partition(".")
        return f"the schema {schema}" if table == "*" else self.pattern


@dataclass(frozen=True, slots=True)
class UseRole:
    """Work in one role, or with ``None`` in every role that you have."""

    role: str | None


@dataclass(frozen=True, slots=True)
class CreateRole:
    name: str
    about: str | None = None
    unless_there: bool = False


@dataclass(frozen=True, slots=True)
class DropRole:
    name: str
    if_there: bool = False


@dataclass(frozen=True, slots=True)
class CreateUser:
    name: str
    unless_there: bool = False


@dataclass(frozen=True, slots=True)
class DropUser:
    """Forget a person, or a program (``service``)."""

    name: str
    if_there: bool = False
    kind: Literal["user", "service"] = "user"


@dataclass(frozen=True, slots=True)
class RoleGrant:
    """Give roles to people, programs or other roles, or take them away."""

    give: bool
    roles: tuple[str, ...]
    kind: Kind
    names: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class TableGrant:
    """Let roles read or change tables, or stop letting them."""

    give: bool
    privileges: tuple[Privilege, ...]
    tables: Tables
    roles: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class Who:
    """Some roles and people, or with ``but`` everyone except them."""

    roles: tuple[str, ...] = ()
    users: tuple[str, ...] = ()
    but: bool = False

    def __str__(self) -> str:
        names = [*(f"role {role}" for role in self.roles), *self.users]
        listed = names[0] if len(names) == 1 else f"{', '.join(names[:-1])} and {names[-1]}"
        return f"everyone except {listed}" if self.but else listed


@dataclass(frozen=True, slots=True)
class Mask:
    """Show ``instead``, some SQL, in place of a column. Without it, show the column again.

    ``who`` can be left out only to show the column again to everybody.
    """

    table: str
    column: str
    instead: str | None
    who: Who | None


@dataclass(frozen=True, slots=True)
class RowFilter:
    """Show only the rows where ``only``, some SQL, is true. Without it, show all rows again."""

    table: str
    only: str | None
    who: Who | None


@dataclass(frozen=True, slots=True)
class NotPersonal:
    """Say that a column holds no personal data, or with ``so`` false take that back."""

    table: str
    column: str
    so: bool = True


@dataclass(frozen=True, slots=True)
class SetLabel:
    """Give a column a label, or with ``so`` false take it away."""

    table: str
    column: str
    label: str
    so: bool = True


@dataclass(frozen=True, slots=True)
class HideLabel:
    """Hide every column with a label from ``who``, or with ``so`` false show them again.

    ``who`` can be left out only to show them again to everybody.
    """

    label: str
    who: Who | None
    so: bool = True


@dataclass(frozen=True, slots=True)
class Show:
    """Ask who may do what. ``grants_to`` without a name is about whoever asks.

    ``personal`` asks which columns look like personal data that nobody has decided about.
    """

    what: Literal[
        "users", "roles", "grants_to", "grants_of", "grants_on", "masks", "personal", "labels"
    ]
    kind: Kind | None = None
    name: str | None = None
    tables: Tables | None = None


@dataclass(frozen=True, slots=True)
class ShowSettings:
    """Ask what the project's settings are."""


@dataclass(frozen=True, slots=True)
class SetSettings:
    """Change settings of the project."""

    # Each as ``phlo settings set`` takes it: NAME=VALUE, or NAME= to go back.
    changes: tuple[str, ...]


HiddenChange = Mask | RowFilter | NotPersonal | SetLabel | HideLabel
AccessChange = CreateRole | DropRole | CreateUser | DropUser | RoleGrant | TableGrant | HiddenChange
SettingsStatement = ShowSettings | SetSettings
Statement = UseRole | Show | AccessChange | SettingsStatement


@dataclass(frozen=True, slots=True)
class _Token:
    kind: str
    text: str
    # Where it starts in the SQL.
    at: int

    @property
    def word(self) -> str:
        """The word in capitals, or nothing for a quoted name or a text."""
        return self.text.upper() if self.kind in {"name", "sign"} else ""


def _tokens(sql: str) -> list[_Token]:
    return [
        _Token(match.lastgroup or "other", match.group(), match.start())
        for match in _TOKENS.finditer(sql)
        if match.lastgroup not in {"comment", "space"}
    ]


def first_word(sql: str) -> str:
    """The first word of ``sql`` in capitals, past any comment."""
    return next((token.word for token in _tokens(sql)), "")


def is_own_sql(sql: str) -> bool:
    """Whether phlo answers ``sql`` itself, also when it is not written well."""
    words = [token.word for token in _tokens(sql)[:9]]
    words += [""] * (9 - len(words))
    first, second = words[0], words[1]
    if first in {"GRANT", "REVOKE"}:
        return True
    if first == "USE":
        return second in {"ROLE", "ROLES", "SECONDARY"}
    if first == "SHOW":
        return second in {"ROLES", "USERS", "GRANTS", "MASKS", "LABELS", "SETTINGS"} or words[
            1:3
        ] in (
            ["ROW", "FILTERS"],
            ["PERSONAL", "DATA"],
        )
    if first == "ALTER" and second in {"LAKEHOUSE", "ACCOUNT", "LABEL", "TAG"}:
        return True
    if (first, second) == ("ALTER", "TABLE"):
        return _hides(words[3:])
    if first == "CREATE" and (second, words[2]) == ("OR", "REPLACE"):
        second = words[3]
    if second in {"MASKING", "ROW"} and "POLICY" in words[2:5]:
        return True
    return first in {"CREATE", "DROP", "ALTER"} and second in {"ROLE", "USER", "SERVICE"}


def _hides(words: list[str]) -> bool:
    """Whether ALTER TABLE goes on about what to hide, which is not the engine's to change."""
    if words[0] in {"SET", "UNSET", "ADD", "DROP"}:
        return words[1:3] in (["ROW", "FILTER"], ["ROW", "ACCESS"])
    if words[0] not in {"ALTER", "MODIFY"}:
        return False
    at = 3 if words[1] == "COLUMN" else 2
    # SET NOT NULL is the engine's.
    return words[at] in {"SET", "UNSET", "DROP"} and (
        words[at + 1] in {"MASK", "MASKING", "LABEL", "TAG", "TAGS"}
        or words[at + 1 : at + 3] == ["NOT", "PERSONAL"]
    )


def reason_in(sql: str) -> str | None:
    """The reason that someone wrote as a comment, as in ``-- why: she moved teams``."""
    for match in _TOKENS.finditer(sql):
        if match.lastgroup == "comment" and (why := _WHY.match(match.group())):
            return why.group(1).strip()
    return None


def read_statements(sql: str) -> list[Statement]:
    """Read ``sql``, one statement or several with a semicolon after each.

    Raises ``StatementInvalid`` with how to write it instead.
    """
    statements: list[Statement] = []
    current: list[_Token] = []
    for token in [*_tokens(sql), _Token("sign", ";", len(sql))]:
        if token.text != ";" or token.kind != "sign":
            current.append(token)
        elif current:
            statements.append(_Reader(current, sql[: token.at]).statement())
            current = []
    if not statements:
        raise StatementInvalid("There is no statement here.")
    return statements


class _Reader:
    """Reads one statement, a word at a time."""

    def __init__(self, tokens: list[_Token], sql: str) -> None:
        self._tokens = tokens
        self._sql = sql
        self._at = 0

    def statement(self) -> Statement:
        readers: dict[str, Callable[[], Statement]] = {
            "USE": self._use,
            "CREATE": self._create,
            "DROP": self._drop,
            "ALTER": self._alter,
            "GRANT": lambda: self._grant(give=True),
            "REVOKE": lambda: self._grant(give=False),
            "SHOW": self._show,
        }
        first = self._next()
        read = readers.get(first.word)
        if read is None:
            raise StatementInvalid(
                f"{first.text} cannot go together with phlo's own statements. Run it by itself."
            )
        statement = read()
        if self._at < len(self._tokens):
            raise StatementInvalid(f"phlo does not know what {self._peek().text} means here.")
        return statement

    # -- the statements ------------------------------------------------------------------------

    def _use(self) -> UseRole:
        how = (
            "Write USE ROLE and one role, such as USE ROLE analyst, by itself. "
            "USE ROLE ALL goes back to every role you have."
        )
        if not self._take("ROLE") or self._at != len(self._tokens) - 1:
            raise StatementInvalid(how)
        token = self._next()
        if token.word == "ALL":
            return UseRole(None)
        if token.kind != "name":
            raise StatementInvalid(how)
        return UseRole(_role(token))

    def _create(self) -> CreateRole | CreateUser:
        if self._take("OR", "REPLACE"):
            raise StatementInvalid(
                "phlo does not replace a role or a person, because that would take away what they "
                "have. Drop the old one first, or use CREATE ... IF NOT EXISTS."
            )
        role = self._role_or_user("CREATE")
        unless_there = self._take("IF", "NOT", "EXISTS")
        if role:
            name = self._role_name()
            if name in _KEPT_WORDS:
                raise StatementInvalid(f"A role cannot be called {name}. Choose another name.")
            return CreateRole(name, self._comment(), unless_there)
        name = self._person()
        if any(token.word == "PASSWORD" for token in self._tokens[self._at :]):
            raise StatementInvalid(
                "phlo keeps no passwords. People sign in with your sign-in service, and phlo "
                f"only decides what they may do. Write CREATE USER {name} without one."
            )
        return CreateUser(name, unless_there)

    def _drop(self) -> DropRole | DropUser:
        if self._take("SERVICE"):
            if_there = self._take("IF", "EXISTS")
            return DropUser(self._person(), if_there, "service")
        role = self._role_or_user("DROP")
        if_there = self._take("IF", "EXISTS")
        if role:
            return DropRole(self._role_name(), if_there)
        return DropUser(self._person(), if_there)

    def _alter(self) -> HiddenChange | SetSettings:
        if self._take("TABLE"):
            return self._hide()
        if self._take("LAKEHOUSE"):
            return self._settings()
        if self._take("LABEL"):
            return self._hide_label()
        if self._take("TAG"):
            raise StatementInvalid(f"Here it is called LABEL. {_LABEL}")
        if self._take("ACCOUNT"):
            raise StatementInvalid(f"Here it is called LAKEHOUSE. {_SETTINGS}")
        role = self._role_or_user("ALTER")
        raise StatementInvalid(
            "Drop the role and make it again, or change it in access/roles.yaml."
            if role
            else "Use GRANT ROLE and REVOKE ROLE to change what someone may do."
        )

    def _settings(self) -> SetSettings:
        gives = self._take("SET")
        if not (gives or self._take("UNSET")):
            raise StatementInvalid(_SETTINGS)
        changes: dict[str, str] = {}
        while True:
            name = _unquoted(self._name("the name of a setting").text)
            if not _SETTING.fullmatch(name):
                raise StatementInvalid(f"{name} is not the name of a setting. {_SETTINGS}")
            if name in changes:
                raise StatementInvalid(f"{name} is there twice.")
            changes[name] = self._setting_value(name) if gives else ""
            self._take(",")
            if self._at == len(self._tokens):
                return SetSettings(tuple(f"{name}={value}" for name, value in changes.items()))

    def _setting_value(self, name: str) -> str:
        """The value as phlo.yaml has it, or nothing to go back to what phlo does by itself."""
        self._need("=", f"= and a value after {name}")
        token = self._next()
        if token.word == "DEFAULT":
            return ""
        if token.word in _SWITCH:
            return _SWITCH[token.word]
        if token.kind == "name" and _NUMBER.fullmatch(token.text):
            return token.text
        if token.kind != "text":
            raise StatementInvalid(
                f"Write the value of {name} as a text between single quotes, a number, "
                f"TRUE or FALSE, instead of {token.text}."
            )
        text = _unquoted(token.text)
        # A setting that is more than one value is written as JSON, such as '{"max_size": "80m"}'.
        return text if text.startswith(("{", "[")) else json.dumps(text, ensure_ascii=False)

    def _hide(self) -> HiddenChange:
        table = self._table()
        if self._take("ALTER") or self._take("MODIFY"):
            self._take("COLUMN")
            parts = _name_parts(self._name("the name of a column"))
            if len(parts) != 1:
                raise StatementInvalid("Write only the name of the column, such as email.")
            if self._take("DROP", "MASK") or self._take("UNSET", "MASK"):
                return Mask(table, parts[0], None, self._who(needed=False))
            if self._take("SET", "LABEL"):
                return SetLabel(table, parts[0], self._label_name())
            if self._take("DROP", "LABEL") or self._take("UNSET", "LABEL"):
                return SetLabel(table, parts[0], self._label_name(), so=False)
            if self._peek().word in {"SET", "UNSET"} and self._after().word in {"TAG", "TAGS"}:
                raise StatementInvalid(f"Here it is called LABEL. {_LABEL}")
            if self._take("SET", "NOT") or self._take("DROP", "NOT") or self._take("UNSET", "NOT"):
                so = self._tokens[self._at - 2].word == "SET"
                if not self._take("PERSONAL", "DATA"):
                    raise StatementInvalid(_NOT_PERSONAL)
                return NotPersonal(table, parts[0], so)
            if not self._take("SET", "MASK"):
                raise StatementInvalid(_MASK)
            return Mask(table, parts[0], self._expression(_MASK), self._who())
        if self._take("DROP", "ROW", "FILTER") or self._take("UNSET", "ROW", "FILTER"):
            return RowFilter(table, None, self._who(needed=False))
        if not self._take("SET", "ROW", "FILTER"):
            raise StatementInvalid(_ROW_FILTER)
        return RowFilter(table, self._expression(_ROW_FILTER), self._who())

    def _hide_label(self) -> HideLabel:
        label = self._label_name()
        so = not self._take("SHOW")
        if so and not self._take("HIDE"):
            raise StatementInvalid(_LABEL)
        if so and not self._starts_who():
            raise StatementInvalid(f"Say from whom to hide it. {_LABEL}")
        who = self._who(needed=so)
        if who is not None and not who.roles:
            raise StatementInvalid(_NAMES_ROLES)
        return HideLabel(label, who, so)

    def _label_name(self) -> str:
        name = _unquoted(self._name("the name of a label").text).lower()
        try:
            return label_name(name)
        except ValueError as exc:
            raise StatementInvalid(f"{exc}.") from None

    def _expression(self, how: str) -> str:
        """Some SQL of the engine's, up to who it is for."""
        start, depth = self._at, 0
        while self._at < len(self._tokens):
            token = self._peek()
            depth += {"(": 1, ")": -1}.get(token.text, 0) if token.kind == "sign" else 0
            if depth == 0 and self._at > start and self._starts_who():
                break
            self._at += 1
        else:
            raise StatementInvalid(f"Say from whom to hide it. {how}")
        text = self._sql[self._tokens[start].at : self._peek().at].strip()
        if re.search(r"--|/\*", text):
            raise StatementInvalid("Leave comments out of what is shown instead.")
        return text

    def _starts_who(self) -> bool:
        words = [token.word for token in self._tokens[self._at : self._at + 2]]
        return len(words) == 2 and words[0] in {"FOR", "EXCEPT"} and words[1] in _WHO

    def _who(self, *, needed: bool = True) -> Who | None:
        if not needed and self._at == len(self._tokens):
            return None
        but = self._take("EXCEPT")
        if not but:
            self._need("FOR", "FOR ROLE, FOR USER, EXCEPT ROLE or EXCEPT USER")
        roles: list[str] = []
        users: list[str] = []
        names, read = roles, self._role_name
        while True:
            if self._take("ROLE") or self._take("ROLES"):
                names, read = roles, self._role_name
            elif self._take("USER") or self._take("USERS"):
                names, read = users, self._person
            elif not (roles or users):
                raise StatementInvalid("Write ROLE or USER, and a name.")
            names.append(read())
            if not (self._take(",") or self._take("AND")):
                return Who(tuple(dict.fromkeys(roles)), tuple(dict.fromkeys(users)), but)

    def _role_or_user(self, verb: str) -> bool:
        if self._peek().word in {"MASKING", "ROW"}:
            raise StatementInvalid(
                f"phlo has no policies with a name of their own. {_MASK} {_ROW_FILTER}"
            )
        if self._take("ROLE"):
            return True
        if self._take("USER"):
            return False
        if self._take("SERVICE"):
            raise StatementInvalid(
                "A program needs a token. Make both on the People and access page."
            )
        raise StatementInvalid(f"Write {verb} ROLE or {verb} USER.")

    def _grant(self, *, give: bool) -> RoleGrant | TableGrant:
        direction = "TO" if give else "FROM"
        if self._take("ROLE") or self._take("ROLES"):
            roles = tuple(self._listed(self._role_name))
            self._need(direction, f"{direction} USER, {direction} SERVICE or {direction} ROLE")
            return RoleGrant(give, roles, *self._receivers(direction))
        privileges = self._privileges()
        self._need("ON", "ON SCHEMA or ON TABLE")
        tables = self._tables()
        self._need(direction, f"{direction} ROLE")
        if not (self._take("ROLE") or self._take("ROLES")):
            raise StatementInvalid(
                f"Only roles may use tables: write {direction} ROLE and the name of a role. "
                "Then give someone that role with GRANT ROLE."
            )
        roles = tuple(self._listed(self._role_name))
        if self._take("WITH", "GRANT", "OPTION"):
            raise StatementInvalid(
                "Only administrators give access, so WITH GRANT OPTION does nothing here."
            )
        return TableGrant(give, privileges, tables, roles)

    def _receivers(self, direction: str) -> tuple[Kind, tuple[str, ...]]:
        if self._take("USER") or self._take("USERS"):
            return "user", tuple(self._listed(self._person))
        if self._take("SERVICE"):
            return "service", tuple(self._listed(self._person))
        if self._take("ROLE"):
            return "role", tuple(self._listed(self._role_name))
        raise StatementInvalid(f"Write {direction} USER, {direction} SERVICE or {direction} ROLE.")

    def _privileges(self) -> tuple[Privilege, ...]:
        words = [word for word in self._listed(lambda: self._next().word) if word]
        self._take("PRIVILEGES")
        named = set(words)
        if named == {"ALL"}:
            return ("select", "write")
        unknown = named - {"SELECT", "WRITE", "TRUNCATE", *_CHANGES_ROWS}
        if unknown or not named:
            raise StatementInvalid(
                "A role can get SELECT, WRITE or ALL on tables, or a role with GRANT ROLE."
            )
        changes = named - {"SELECT", "WRITE"}
        if changes and not changes >= _CHANGES_ROWS:
            raise StatementInvalid(
                "Whoever may change a table may do all of it: insert, update, delete, and make "
                "and drop it. Write WRITE for that."
            )
        given: list[Privilege] = ["select"] if "SELECT" in named else []
        return (*given, "write") if named - {"SELECT"} else tuple(given)

    def _tables(self) -> Tables:
        if self._take("ALL", "SCHEMAS") or self._take("ALL", "TABLES", "IN", "ALL", "SCHEMAS"):
            return Tables("*")
        if self._take("SCHEMA") or self._take("ALL", "TABLES", "IN", "SCHEMA"):
            parts = _name_parts(self._name("the name of a schema"))
            if len(parts) != 1:
                raise StatementInvalid("Write only the name of the schema, such as gold.")
            return Tables(f"{parts[0]}.*")
        self._take("TABLE")
        return Tables(self._table())

    def _table(self) -> str:
        parts = _name_parts(self._name("SCHEMA or TABLE and its name"))
        if len(parts) != 2:
            raise StatementInvalid(
                "Write the schema and the table, such as gold.orders. The rule holds in every "
                "environment, so leave a catalogue out."
            )
        return ".".join(parts)

    def _show(self) -> Show | ShowSettings:
        if self._take("SETTINGS"):
            return ShowSettings()
        if self._take("USERS"):
            return Show("users")
        if self._take("ROLES"):
            return Show("roles")
        if self._take("MASKS") or self._take("ROW", "FILTERS"):
            on = self._take("ON")
            return Show("masks", tables=self._tables() if on else None)
        if self._take("LABELS"):
            on = self._take("ON")
            return Show("labels", tables=self._tables() if on else None)
        if self._take("PERSONAL", "DATA"):
            on = self._take("ON")
            return Show("personal", tables=self._tables() if on else None)
        self._need("GRANTS", "SHOW GRANTS, SHOW ROLES, SHOW USERS or SHOW SETTINGS")
        if self._take("TO"):
            kind, names = self._receivers("TO")
            return Show("grants_to", kind, _one(names))
        if self._take("OF", "ROLE"):
            return Show("grants_of", "role", self._role_name())
        if self._take("ON"):
            return Show("grants_on", tables=self._tables())
        return Show("grants_to")

    # -- the words -----------------------------------------------------------------------------

    def _peek(self) -> _Token:
        return (
            self._tokens[self._at]
            if self._at < len(self._tokens)
            else _Token("end", "the end", len(self._sql))
        )

    def _after(self) -> _Token:
        """The one after the next."""
        ahead = self._at + 1
        return self._tokens[ahead] if ahead < len(self._tokens) else self._peek()

    def _next(self) -> _Token:
        token = self._peek()
        self._at += 1
        return token

    def _take(self, *words: str) -> bool:
        ahead = self._tokens[self._at : self._at + len(words)]
        if [token.word for token in ahead] != list(words):
            return False
        self._at += len(words)
        return True

    def _need(self, word: str, instead: str) -> None:
        if not self._take(word):
            raise StatementInvalid(f"Write {instead} instead of {self._peek().text}.")

    def _listed(self, read: Callable[[], str]) -> list[str]:
        found = [read()]
        while self._take(","):
            found.append(read())
        return list(dict.fromkeys(found))

    def _name(self, instead: str) -> _Token:
        token = self._next()
        if token.kind != "name":
            raise StatementInvalid(f"Write {instead} instead of {token.text}.")
        return token

    def _role_name(self) -> str:
        return _role(self._name("the name of a role"))

    def _person(self) -> str:
        token = self._next()
        if token.kind not in {"name", "text"}:
            raise StatementInvalid(f"Write the name of a person instead of {token.text}.")
        name = _unquoted(token.text).strip()
        if not name or len(name) > 320 or not name.isprintable():
            raise StatementInvalid("That is not a name that someone can sign in with.")
        return name.casefold() if "@" in name else name

    def _comment(self) -> str | None:
        if not self._take("COMMENT"):
            return None
        self._take("=")
        token = self._next()
        if token.kind != "text":
            raise StatementInvalid("Write the comment between single quotes, as in COMMENT 'text'.")
        return _unquoted(token.text).strip() or None


def _one(names: tuple[str, ...]) -> str:
    if len(names) != 1:
        raise StatementInvalid("Ask about one at a time.")
    return names[0]


def _unquoted(text: str) -> str:
    for quote in ("'", '"'):
        if len(text) > 1 and text.startswith(quote) and text.endswith(quote):
            return text[1:-1].replace(quote * 2, quote)
    return text


def _role(token: _Token) -> str:
    name = _unquoted(token.text)
    plain = name == token.text
    if plain:
        name = name.lower()
    if not (_ROLE.fullmatch(name) if plain else name.strip() and name.isprintable()):
        raise StatementInvalid(
            f"{token.text} cannot be the name of a role. Use letters, digits, _ and -."
        )
    return name


def _name_parts(token: _Token) -> list[str]:
    parts = [
        (quoted.replace('""', '"') if quoted else plain).lower()
        for quoted, plain in _PARTS.findall(token.text)
    ]
    if any(re.search(r"[*?\[\]|=.]", part) for part in parts):
        raise StatementInvalid(
            "Name a schema or a table without wildcards. ON ALL SCHEMAS is for every table."
        )
    return parts
