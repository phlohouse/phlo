"""The SQL that changes who may do what: roles, people and what each role may use.

phlo reads these statements itself, and no query engine sees them. They change
the project's ``access/roles.yaml`` and ``access/policies.yaml``
(:mod:`phlo.rbac.files`), which stay the only place where access is decided.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass
from typing import Literal, NoReturn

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
class Show:
    """Ask who may do what. ``grants_to`` without a name is about whoever asks."""

    what: Literal["users", "roles", "grants_to", "grants_of", "grants_on"]
    kind: Kind | None = None
    name: str | None = None
    tables: Tables | None = None


AccessChange = CreateRole | DropRole | CreateUser | DropUser | RoleGrant | TableGrant
Statement = UseRole | Show | AccessChange


@dataclass(frozen=True, slots=True)
class _Token:
    kind: str
    text: str

    @property
    def word(self) -> str:
        """The word in capitals, or nothing for a quoted name or a text."""
        return self.text.upper() if self.kind in {"name", "sign"} else ""


def _tokens(sql: str) -> list[_Token]:
    return [
        _Token(match.lastgroup or "other", match.group())
        for match in _TOKENS.finditer(sql)
        if match.lastgroup not in {"comment", "space"}
    ]


def first_word(sql: str) -> str:
    """The first word of ``sql`` in capitals, past any comment."""
    return next((token.word for token in _tokens(sql)), "")


def is_access_sql(sql: str) -> bool:
    """Whether phlo answers ``sql`` itself, also when it is not written well."""
    words = [token.word for token in _tokens(sql)[:4]]
    words += [""] * (4 - len(words))
    first, second = words[0], words[1]
    if first in {"GRANT", "REVOKE"}:
        return True
    if first == "USE":
        return second in {"ROLE", "ROLES", "SECONDARY"}
    if first == "SHOW":
        return second in {"ROLES", "USERS", "GRANTS"}
    if first == "CREATE" and (second, words[2]) == ("OR", "REPLACE"):
        second = words[3]
    return first in {"CREATE", "DROP", "ALTER"} and second in {"ROLE", "USER", "SERVICE"}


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
    for token in [*_tokens(sql), _Token("sign", ";")]:
        if token.text != ";" or token.kind != "sign":
            current.append(token)
        elif current:
            statements.append(_Reader(current).statement())
            current = []
    if not statements:
        raise StatementInvalid("There is no statement here.")
    return statements


class _Reader:
    """Reads one statement, a word at a time."""

    def __init__(self, tokens: list[_Token]) -> None:
        self._tokens = tokens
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
                f"{first.text} cannot go together with statements about access. Run it by itself."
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

    def _alter(self) -> NoReturn:
        role = self._role_or_user("ALTER")
        raise StatementInvalid(
            "Drop the role and make it again, or change it in access/roles.yaml."
            if role
            else "Use GRANT ROLE and REVOKE ROLE to change what someone may do."
        )

    def _role_or_user(self, verb: str) -> bool:
        if self._take("ROLE"):
            return True
        if self._take("USER"):
            return False
        if self._take("SERVICE"):
            raise StatementInvalid(
                "A program needs a token. Make both on the page People and access."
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
        parts = _name_parts(self._name("SCHEMA or TABLE and its name"))
        if len(parts) != 2:
            raise StatementInvalid(
                "Write the schema and the table, such as gold.orders. The rule holds in every "
                "environment, so leave a catalog out."
            )
        return Tables(".".join(parts))

    def _show(self) -> Show:
        if self._take("USERS"):
            return Show("users")
        if self._take("ROLES"):
            return Show("roles")
        self._need("GRANTS", "SHOW GRANTS, SHOW ROLES or SHOW USERS")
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
        return self._tokens[self._at] if self._at < len(self._tokens) else _Token("end", "the end")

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
