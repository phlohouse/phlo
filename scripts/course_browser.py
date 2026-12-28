"""Open and use every page of a running Observatory in a real browser, as a reader does.

A page can answer and still be broken, so nothing here asks only whether an address
answers. The pages come from Observatory's own menu, so a new page is opened without
anyone adding it here. ``agent-browser`` drives the browser: see
``scripts/install_browser_driver.sh``.

    python scripts/course_browser.py http://localhost:3001 --screenshots /tmp/pages
"""

from __future__ import annotations

import argparse
import dataclasses
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path
from urllib.parse import urlsplit

WAIT_SECONDS = 45

# The shop has no containers and none of these, so a page that asks for one is no use there.
NOT_IN_THE_SHOP = re.compile(r"\b(Trino|Nessie|Dagster|MinIO|Docker)\b", re.IGNORECASE)
# Tools lists what someone can add, and Connect says what a tool that cannot connect needs.
NAMES_EVERY_TOOL = {"/tools", "/connect"}
# A tool that runs in containers says so once Tools has looked, where there is no Docker.
NEEDS_CONTAINERS = "This needs Docker or Podman"

# What the page shows now. An alert is how Observatory says that something went wrong, and
# "unread" is on what it could not read, which can come with a button to check again. A request
# that failed is one the page made.
LOOK = r"""(() => {
  const seen = (e) => e.checkVisibility() && e.textContent.trim() !== '';
  // A page that could not load at all has no main part, only what went wrong.
  const main = document.querySelector('main') ?? document.body;
  const here = (selector) => [...main.querySelectorAll(selector)].filter(seen);
  const text = main.innerText;
  return {
    address: location.pathname + location.search,
    text,
    busy: document.readyState !== 'complete'
      || !!main.querySelector('[aria-busy=true], [data-slot=skeleton]')
      || /(^|\n)(Loading|Reading|Looking (at|for))\b[^\n]*(\n|$)/.test(text),
    alerts: here('[role=alert]').map((e) => e.innerText.trim()),
    unread: [...new Set([
      ...here('[data-check=unread]'),
      ...here('[data-check=check-again]')
        .map((e) => e.closest('[data-check=unread]') ?? e.parentElement),
    ])].map((e) => e.innerText.trim()),
    problem: !!document.querySelector('[data-check="page-problem"]'),
    failed: performance.getEntriesByType('resource')
      .filter((e) => e.responseStatus >= 400)
      .map((e) => `${e.responseStatus} from ${new URL(e.name).pathname}`),
    menu: [...document.querySelectorAll('nav a[href]')].map((e) => e.pathname),
    tabs: here('[role=tab]').map((e) => e.innerText.trim().split('\n')[0]),
  };
})()"""


@dataclasses.dataclass
class Browser:
    """One browser window, and what was wrong in it."""

    base: str
    screenshots: Path
    problems: list[str] = dataclasses.field(default_factory=list)
    used: list[str] = dataclasses.field(default_factory=list)
    exported_file: str | None = None

    def do(self, *arguments: str) -> dict:
        """One action in the window, tried again while its background program is not up."""
        for _ in range(3):
            try:
                return self._do(*arguments)
            except RuntimeError as exc:
                # It never reached the browser, so asking again does nothing twice.
                if "Failed to connect" not in str(exc):
                    raise
                time.sleep(2)
        return self._do(*arguments)

    def _do(self, *arguments: str) -> dict:
        done = subprocess.run(
            ["agent-browser", "--session", f"course-{os.getpid()}", *arguments, "--json"],
            stdout=subprocess.PIPE,
            text=True,
            timeout=90,
            check=False,
        )
        try:
            answer = json.loads(done.stdout or "{}")
        except ValueError:
            answer = {"error": f"answered {done.stdout[:200]!r}"}
        if not answer.get("success"):
            raise RuntimeError(f"{' '.join(arguments)[:200]}: {answer.get('error')}")
        return answer.get("data") or {}

    def ask(self, script: str) -> object:
        """What a script in the page gives back."""
        return self.do("eval", script).get("result")

    def settled(self) -> dict:
        """What the page shows once it has stopped changing."""
        until = time.monotonic() + WAIT_SECONDS
        before = None
        while True:
            now = self.ask(LOOK)
            if not isinstance(now, dict):
                raise RuntimeError(f"the page gave back {now!r}")
            if now["text"].strip() and not now["busy"] and now["text"] == before:
                return now
            if time.monotonic() > until:
                return now | {"stuck": True}
            before = now["text"]
            time.sleep(0.4)

    def judge(self, what: str, page: dict) -> None:
        """Keep a picture of the page, and note what is wrong on it."""
        name = re.sub(r"\W+", "-", what).strip("-") or "home"
        self.do("screenshot", str(self.screenshots / f"{name}.png"))
        self.used.append(what)
        lists_tools = urlsplit(page["address"]).path == "/tools"
        wrong = [
            f"says: {said[:300]}"
            for said in page["alerts"] + page["unread"]
            if not (lists_tools and said.startswith(NEEDS_CONTAINERS))
        ]
        wrong += [f"got {failed}" for failed in sorted(set(page["failed"]))]
        errors = self.do("errors").get("errors") or []
        wrong += [f"broke: {str(error)[:300]}" for error in errors]
        self.do("errors", "--clear")  # A page counts only what broke since the last one.
        if page.get("stuck"):
            wrong.append(f"was not ready after {WAIT_SECONDS} seconds: {page['text'][:300]!r}")
        if page["problem"]:
            wrong.append("could not be shown")
        if urlsplit(page["address"]).path not in NAMES_EVERY_TOOL:
            names = sorted({name.capitalize() for name in NOT_IN_THE_SHOP.findall(page["text"])})
            wrong += [f"names {name}, which the shop does not have" for name in names]
        print(f"  used {what}" + "".join(f"\n  ✗ {thing}" for thing in wrong), flush=True)
        self.problems += [f"{what} {thing}" for thing in wrong]

    def open(self, address: str) -> dict:
        """Open a page and each of its tabs."""
        self.do("open", f"{self.base}{address}")
        page = self.settled()
        self.judge(address, page)
        for tab in page["tabs"][1:]:
            self.do("find", "role", "tab", "click", "--name", tab)
            self.judge(f"{address} {tab}", self.settled())
        return page

    def every_page(self) -> None:
        """Open what the menu leads to, and what that menu then leads to."""
        waiting, done = ["/"], set()
        while waiting:
            address = waiting.pop(0)
            if address in done:
                continue
            done.add(address)
            waiting += self.open(address)["menu"]

    def first_of(self, listing: str, prefix: str) -> str | None:
        """Open the first thing in a list, when there is one, and say which."""
        self.do("open", f"{self.base}{listing}")
        self.settled()
        found = self.ask(
            f"document.querySelector('main a[href^={json.dumps(prefix)}]')?.pathname ?? null"
        )
        if not found:
            return None
        self.open(str(found))
        return str(found)

    def ask_a_question(self) -> None:
        """Press Run on the Query page with the query that it offers, and get rows back."""
        self.do("open", f"{self.base}/query")
        self.settled()
        self.do("click", '[data-check="query-run"]')
        rows = "document.querySelectorAll('[data-check=\"query-results\"] tbody tr').length"
        until = time.monotonic() + WAIT_SECONDS
        while not (answered := self.ask(rows)) and time.monotonic() < until:
            if self.settled()["alerts"]:
                break
            time.sleep(0.4)
        self.judge("/query after Run", self.settled())
        if not answered:
            self.problems.append("/query gives no rows for the query that it offers")

    def use(self) -> None:
        """Do all of it."""
        self.screenshots.mkdir(parents=True, exist_ok=True)
        try:
            self.do("open", self.base)
            self.do("set", "viewport", "1440", "900")
            self.every_page()
            self.first_of("/assets", "/assets/")
            self.exported_file = self.first_of("/assets?kind=file", "/assets/")
            self.first_of("/runs", "/runs/")
            self.ask_a_question()
        finally:
            self.do("close")

    def shows(self, address: str, *words: str) -> None:
        """Open one page, and miss any of the words that it should show."""
        self.screenshots.mkdir(parents=True, exist_ok=True)
        try:
            self.do("open", self.base)
            self.do("set", "viewport", "1440", "900")
            text = self.open(address)["text"]
        finally:
            self.do("close")
        self.problems += [f"{address} does not say {word}" for word in words if word not in text]


def main() -> int:
    """Use every page and say what was wrong."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("address")
    parser.add_argument("--screenshots", type=Path, required=True)
    arguments = parser.parse_args()
    address = urlsplit(arguments.address)
    browser = Browser(f"{address.scheme}://{address.netloc}", arguments.screenshots)
    browser.use()
    print(f"\n{len(browser.problems)} problem(s)")
    for problem in browser.problems:
        print(f"- {problem}")
    return 1 if browser.problems else 0


if __name__ == "__main__":
    sys.exit(main())
