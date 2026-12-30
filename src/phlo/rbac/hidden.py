"""Changes to what the project hides from people: masks of columns and row filters.

They are ``access_policies`` in the project's settings, usually in a file per table
under ``access/tables/``. A statement names some people and roles, while an entry can
be for more of them and hide more at once. So a change keeps what it is not about:
whoever it does not name sees what they saw before.
"""

from __future__ import annotations

import copy
from typing import TYPE_CHECKING, Any

from phlo.config.project_file import (
    ACCESS_TABLES,
    FileChange,
    ProjectFiles,
    project_files_or_new,
)
from phlo.config.yaml_blocks import render_changes
from phlo.rbac.refused import AccessRefused
from phlo.rbac.statements import HiddenChange, Mask, NotPersonal, Who
from phlo.security.access_policy import KEY, parse_access_policies
from phlo.security.not_personal import NOT_PERSONAL_KEY, parse_not_personal

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable, Iterator
    from pathlib import Path

_Entry = dict[str, Any]
# A role or a person, such as ("roles", "analyst").
_Member = tuple[str, str]
_LISTED = ("roles", "users")
_BUT = ("except_roles", "except_users")


class HiddenEditor:
    """Makes one change after another in what is hidden, for :mod:`phlo.rbac.files`."""

    def __init__(self, files: ProjectFiles) -> None:
        self._files = files
        self._lists: dict[str, list[_Entry]] = {
            name: copy.deepcopy(document[KEY])
            for name, document in files.documents.items()
            if isinstance(document.get(KEY), list)
        }
        # Columns that someone said are no personal data.
        self._cleared: dict[str, list[str]] = {
            name: list(document[NOT_PERSONAL_KEY])
            for name, document in files.documents.items()
            if isinstance(document.get(NOT_PERSONAL_KEY), list)
        }
        self.did: list[str] = []
        self.notes: list[str] = []
        self._after = files.document
        self._check()

    @classmethod
    def of(cls, root: Path) -> HiddenEditor:
        """The project's rules as they are now."""
        try:
            return cls(project_files_or_new(root))
        except (OSError, ValueError) as exc:
            raise AccessRefused(str(exc)) from exc

    @property
    def settings(self) -> dict[str, Any]:
        """The project's settings after the changes."""
        return self._after

    def make(self, change: HiddenChange) -> None:
        """Make one change. Raises ``AccessRefused`` when it cannot be made."""
        if isinstance(change, NotPersonal):
            self._clear(change)
            self._check()
            return
        what = change.column if isinstance(change, Mask) else None
        instead = change.instead if isinstance(change, Mask) else change.only
        if instead is None:
            self._show(change.table, what, change.who)
        elif change.who is not None:
            self._hide(change.table, what, instead, change.who)
        self._check()

    def files(self) -> list[FileChange]:
        """The files that the changes touch, before and after."""
        texts = self._texts()
        return [
            FileChange(name, self._files.texts.get(name, ""), text)
            for name, text in texts.items()
            if text != self._files.texts.get(name, "")
        ]

    def tables_about_role(self, role: str) -> list[str]:
        """The tables with a rule that names ``role``."""
        return sorted(
            {
                str(entry["table"])
                for entry in self._entries()
                if role in [*(entry.get("roles") or ()), *(entry.get("except_roles") or ())]
            }
        )

    # -- what is not personal ------------------------------------------------------------------

    def _clear(self, change: NotPersonal) -> None:
        named = f"{change.table}.{change.column}"
        said = f"{change.column} in {change.table}"
        there = any(
            one.lower() == named.lower() for names in self._cleared.values() for one in names
        )
        if not change.so:
            if not there:
                raise AccessRefused(f"Nobody said that {said} is no personal data.")
            for name, names in self._cleared.items():
                self._cleared[name] = [one for one in names if one.lower() != named.lower()]
            self.did.append(f"phlo looks at {said} again when it looks for personal data.")
            return
        if not there:
            self._cleared.setdefault(self._home(change.table), []).append(named)
        self.did.append(f"{said} counts as no personal data now, so phlo does not suggest it.")

    # -- hiding --------------------------------------------------------------------------------

    def _hide(self, table: str, column: str | None, instead: str, who: Who) -> None:
        def change(entry: _Entry) -> _Entry:
            return _with(entry, column, instead)

        wanted = _members_of(who)
        if who.but:
            self._replace_exceptions(table, column, change, wanted)
        else:
            wanted -= self._for_members(table, wanted, change)
        if wanted:
            self._add(change(_for({"table": table}, wanted, who.but)))
        self._join(table)
        self.did.append(
            f"{_first_up(str(who))} {_sees(who)} {instead} for {column} in {table} now."
            if column
            else f"{_first_up(str(who))} {_sees(who)} only the rows of {table} where {instead} now."
        )
        if who.but and "admin" not in who.roles:
            self.notes.append("That goes for administrators too.")

    def _replace_exceptions(
        self,
        table: str,
        column: str | None,
        change: Callable[[_Entry], _Entry],
        wanted: set[_Member],
    ) -> None:
        """Put the change in the rule for everyone but ``wanted``, which it is emptied of then.

        Two such rules about one column would leave nobody who sees it, so the new
        one takes the place of the other.
        """
        for name, entries in self._lists.items():
            kept: list[_Entry] = []
            for entry in entries:
                if not _about(entry, table) or not _is_but(entry) or entry.get("catalog"):
                    kept.append(entry)
                elif wanted and _members(entry) == wanted:
                    kept.append(change(entry))
                    wanted.clear()
                elif _hides(entry, column):
                    self.notes.append(
                        f"It takes the place of the rule for {whom(entry)}, which is gone."
                    )
                    kept += _if_any(_with(entry, column, None))
                else:
                    kept.append(entry)
            self._lists[name] = kept

    # -- showing again -------------------------------------------------------------------------

    def _show(self, table: str, column: str | None, who: Who | None) -> None:
        hiding = [
            entry for entry in self._entries() if _about(entry, table) and _hides(entry, column)
        ]
        what = column or "rows"
        if not hiding:
            raise AccessRefused(f"No rule hides {what} of {table}.")
        if who is None:
            for name, entries in self._lists.items():
                self._lists[name] = [
                    one
                    for entry in entries
                    for one in (_if_any(_with(entry, column, None)) if entry in hiding else [entry])
                ]
            self.did.append(f"Everyone who may read {table} sees its {what} again.")
            return
        wanted = _members_of(who)
        exact = [
            entry for entry in hiding if _is_but(entry) == who.but and wanted & _members(entry)
        ]
        if who.but:
            exact = [entry for entry in exact if _members(entry) == wanted]
        if not exact:
            others = " and ".join(dict.fromkeys(whom(entry) for entry in hiding))
            raise AccessRefused(
                f"No rule hides {what} of {table} from {who}. There is one for {others}."
            )
        if who.but:
            for name, entries in self._lists.items():
                self._lists[name] = [
                    one
                    for entry in entries
                    for one in (_if_any(_with(entry, column, None)) if entry in exact else [entry])
                ]
        else:
            self._for_members(table, wanted, lambda entry: _with(entry, column, None), all_=True)
            self._join(table)
        self.did.append(f"The rule that hid {what} of {table} from {who} is gone.")
        left = [
            entry for entry in self._entries() if _about(entry, table) and _hides(entry, column)
        ]
        if left:
            others = " and ".join(dict.fromkeys(whom(entry) for entry in left))
            self.notes.append(f"Another rule still hides {what} of {table} from {others}.")

    # -- the entries ---------------------------------------------------------------------------

    def _for_members(
        self,
        table: str,
        wanted: set[_Member],
        change: Callable[[_Entry], _Entry],
        *,
        all_: bool = False,
    ) -> set[_Member]:
        """Change what is hidden from ``wanted`` alone; return those who had an entry.

        An entry for one catalogue says nothing about the others, so without
        ``all_`` it does not count.
        """
        found: set[_Member] = set()
        for name, entries in self._lists.items():
            kept: list[_Entry] = []
            for entry in entries:
                members = _members(entry)
                hit = members & wanted
                if (
                    not hit
                    or not _about(entry, table)
                    or _is_but(entry)
                    or (entry.get("catalog") and not all_)
                ):
                    kept.append(entry)
                    continue
                found |= hit
                changed = change(entry)
                if changed == entry:
                    kept.append(entry)
                    continue
                if members - hit:
                    kept.append(_for(entry, members - hit, False))
                    changed = _for(changed, hit, False)
                kept += _if_any(changed)
            self._lists[name] = kept
        return found

    def _add(self, entry: _Entry) -> None:
        """Put a new entry with the others about its table, or in a file of its own.

        Where two rules mask a column, the first counts. A rule that names people
        says more than one for everyone else, so it goes before those.
        """
        table = str(entry["table"])
        entries = self._lists.setdefault(self._home(table), [])
        at = next(
            (i for i, one in enumerate(entries) if _about(one, table) and _is_but(one)),
            len(entries),
        )
        entries.insert(len(entries) if _is_but(entry) else at, entry)

    def _home(self, table: str) -> str:
        """The file with what is there about ``table``, or a new one for it."""
        prefix = f"{table}.".lower()
        return next(
            (
                name
                for name in [*self._lists, *self._cleared]
                if any(_about(entry, table) for entry in self._lists.get(name, ()))
                or any(one.lower().startswith(prefix) for one in self._cleared.get(name, ()))
            ),
            f"{ACCESS_TABLES}/{table}.yaml",
        )

    def _join(self, table: str) -> None:
        """Make one entry of those that hide the same from different people."""
        for name, entries in self._lists.items():
            kept: list[_Entry] = []
            for entry in entries:
                same = next(
                    (
                        at
                        for at, one in enumerate(kept)
                        if _about(entry, table)
                        and not _is_but(entry)
                        and not _is_but(one)
                        and _what(one) == _what(entry)
                    ),
                    None,
                )
                if same is None:
                    kept.append(entry)
                else:
                    both = _members(kept[same]) | _members(entry)
                    kept[same] = _for(kept[same], both, False)
            self._lists[name] = kept

    def _entries(self) -> Iterator[_Entry]:
        for entries in self._lists.values():
            yield from entries

    def _texts(self) -> dict[str, str]:
        texts = dict(self._files.texts)
        for name in dict.fromkeys([*self._lists, *self._cleared]):
            document = self._files.documents.get(name, {})
            now = {KEY: self._lists.get(name, []), NOT_PERSONAL_KEY: self._cleared.get(name, [])}
            if all(value == document.get(key, []) for key, value in now.items()):
                continue
            updated = {key: value for key, value in document.items() if now.get(key, True)}
            updated |= {key: value for key, value in now.items() if value}
            if name in texts:
                texts[name] = render_changes(texts[name], updated)
            else:
                texts[name] = _HEAD + render_changes("", updated)
        return texts

    def _check(self) -> None:
        """Read the rules as phlo will, so that what it would refuse is never written."""
        self._refuse_two_kinds()
        try:
            self._after = ProjectFiles.parse(self._texts()).document
            parse_access_policies(self._after)
            parse_not_personal(self._after)
        except ValueError as exc:
            raise AccessRefused(str(exc)) from exc

    def _refuse_two_kinds(self) -> None:
        for entry in self._entries():
            if entry.get("except_users") and not entry.get("except_roles"):
                table = str(entry["table"])
                others = [
                    one
                    for one in self._entries()
                    if one is not entry
                    and "tables" not in one
                    and _about(one, table)
                    and not one.get("roles")
                    and not one.get("except_roles")
                ]
                if others:
                    raise AccessRefused(
                        f"{table} would have a rule for {whom(entry)} and one for "
                        f"{whom(others[0])}. An engine cannot apply both, so take one away "
                        "with DROP MASK or DROP ROW FILTER first, or write it for a role."
                    )


_HEAD = "# What is hidden from whom. SQL such as ALTER TABLE ... SET MASK changes this too.\n"


def _about(entry: _Entry, table: str) -> bool:
    return str(entry.get("table", "")).lower() == table.lower()


def _is_but(entry: _Entry) -> bool:
    return any(entry.get(key) for key in _BUT)


def _members(entry: _Entry) -> set[_Member]:
    keys = _BUT if _is_but(entry) else _LISTED
    return {
        (kind, str(name))
        for kind, key in zip(_LISTED, keys, strict=True)
        for name in entry.get(key) or ()
    }


def _members_of(who: Who) -> set[_Member]:
    return {*(("roles", role) for role in who.roles), *(("users", user) for user in who.users)}


def whom(entry: _Entry) -> str:
    """Whom an entry hides something from."""
    members = _members(entry)
    return str(
        Who(
            tuple(sorted(name for kind, name in members if kind == "roles")),
            tuple(sorted(name for kind, name in members if kind == "users")),
            _is_but(entry),
        )
    )


def _for(entry: _Entry, members: Iterable[_Member], but: bool) -> _Entry:
    """``entry`` for ``members``, with those it had in the order it had them."""
    chosen = set(members)
    changed: _Entry = {"table": entry["table"]}
    if "catalog" in entry:
        changed["catalog"] = entry["catalog"]
    for kind, key in zip(_LISTED, _BUT if but else _LISTED, strict=True):
        had = [name for name in entry.get(key) or () if (kind, name) in chosen]
        new = sorted(name for one, name in chosen if one == kind and name not in had)
        if had or new:
            changed[key] = [*had, *new]
    return changed | _what(entry)


def _what(entry: _Entry) -> _Entry:
    """What an entry hides, whoever it is for."""
    about_who = {"table", *_LISTED, *_BUT}
    return {key: value for key, value in entry.items() if key not in about_who}


def _hides(entry: _Entry, column: str | None) -> bool:
    if column is None:
        return bool(entry.get("row_filter"))
    return any(name.lower() == column.lower() for name in entry.get("column_masks") or ())


def _with(entry: _Entry, column: str | None, instead: str | None) -> _Entry:
    """``entry`` with ``instead`` shown for a column, or for all rows; ``None`` shows all."""
    changed = dict(entry)
    if column is None:
        changed["row_filter"] = instead
    else:
        masks = dict(entry.get("column_masks") or {})
        name = next((one for one in masks if one.lower() == column.lower()), column)
        masks[name] = instead
        changed["column_masks"] = {key: value for key, value in masks.items() if value is not None}
    return {
        key: value
        for key, value in changed.items()
        if value or key not in {"row_filter", "column_masks"}
    }


def _if_any(entry: _Entry) -> list[_Entry]:
    """The entry, unless it hides nothing anymore."""
    return [entry] if entry.get("column_masks") or entry.get("row_filter") else []


def _sees(who: Who) -> str:
    return "sees" if who.but or len(who.roles) + len(who.users) == 1 else "see"


def _first_up(text: str) -> str:
    # The name of a person or role stays as it is written.
    return text[0].upper() + text[1:] if text.startswith(("role ", "everyone ")) else text
