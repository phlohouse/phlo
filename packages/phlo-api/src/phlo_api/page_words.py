"""What a web page says, without what draws it."""

from __future__ import annotations

import re
from html.parser import HTMLParser
from urllib.parse import unquote

_DRAWN = frozenset({"script", "style", "svg", "header", "template", "noscript"})
_ROWS = "data:text/csv;charset=utf-8,"
_CELL = frozenset({"td", "th"})
_LINE = frozenset(
    {"p", "div", "br", "li", "tr", "h1", "h2", "h3", "h4", "pre", "summary", "figcaption"}
)


class _Words(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.said: list[str] = []
        self._drawn = 0
        self._as_typed = False
        self.rows: dict[str, str] = {}

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in _DRAWN:
            self._drawn += 1
        elif tag in _LINE:
            self._as_typed = self._as_typed or tag == "pre"
            self.said.append("\n")
        elif tag == "a":
            # A chart is drawn, so its rows are only in the file that people can download.
            named = dict(attrs)
            rows = named.get("href") or ""
            if rows.startswith(_ROWS):
                name = named.get("download") or "Rows"
                self.rows[name] = f"{name}\n{unquote(rows.removeprefix(_ROWS))}"

    def handle_endtag(self, tag: str) -> None:
        if tag in _DRAWN:
            self._drawn = max(0, self._drawn - 1)
        elif tag in _CELL:
            self.said.append(" | ")
        elif tag in _LINE:
            self._as_typed = self._as_typed and tag != "pre"
            self.said.append("\n")

    def handle_data(self, data: str) -> None:
        if not self._drawn:
            self.said.append(data if self._as_typed else data.replace("\n", " "))


def words_of(page: str) -> str:
    """The text of the page's body, with a line for each block, and then the data behind it."""
    reader = _Words()
    reader.feed(page[max(0, page.find("<body")) :])
    reader.close()
    said = "\n".join(["".join(reader.said), *reader.rows.values()])
    lines = (re.sub(r"\s+", " ", line).strip(" |") for line in said.split("\n"))
    return "\n".join(line for line in lines if line)
