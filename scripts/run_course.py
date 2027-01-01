#!/usr/bin/env python3
"""Do the course as a reader does: from an empty folder, with only what the pages say.

Every command block of ``docs/learn`` runs in order, every file is written as a page says,
and what comes back is compared with what the page shows. phlo is installed from GitHub's
address, as the first command says. By default Git serves this checkout in GitHub's place,
so a change is tried before it is merged; ``--published`` uses the real repository.

What a page tells the reader in words, and not in a block, is in ``IN_WORDS``. What did not
run is printed at the end with the reason.

    python scripts/run_course.py                    # chapters 1 to 4 and 6
    python scripts/run_course.py --server           # chapter 5 too: Linux with cron and sudo
    python scripts/run_course.py --published        # what readers get now
    python scripts/run_course.py --accounts         # chapter 7 too: real R2 and MotherDuck

Chapter 7 needs accounts at real services, so nothing runs it by itself: a person starts it.

Where a page has the reader look at Observatory, every page of it is opened and used in a
browser, and a picture of each is kept in ``--screenshots``. So is the Observatory of a
shop that has loaded nothing yet. That needs ``scripts/install_browser_driver.sh``.
"""

from __future__ import annotations

import argparse
import ast
import contextlib
import dataclasses
import http.server
import json
import os
import pty
import re
import runpy
import select
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
from collections.abc import Callable, Iterator
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from course_accounts import Accounts  # reason: it is next to this file
from course_browser import Browser  # reason: it is next to this file

ROOT = Path(__file__).resolve().parents[1]
COURSE = ROOT / "docs" / "learn"
GITHUB = "https://github.com/phlohouse/phlo"
SERVER_PAGE = "put-it-on-a-server"
ACCOUNTS_PAGE = "open-it-from-anywhere"
COMMAND_SECONDS = 900

# "Create `a.py`:", "Add to `a.py`:", "Change `name` in `a.py` to:", "Replace the top of
# `a.py` with:", "Add to each load in `a.py`:" and, for a command that does it, "It adds to
# `a.py`:", then a code block.
STEP = re.compile(
    r"(?P<verb>Create|Add to each load in|Add to|It adds to|Change|Replace the top of)"
    r"(?: `(?P<name>\w+)` in)? `(?P<path>[\w./-]+)`(?: to| with)?:\n\n"
    r"```\w+\n(?P<code>.*?)\n```",
    re.DOTALL,
)
# A command block, and what the page shows for it: right after it, or after "It ends like this:".
BLOCK = re.compile(
    r"^```bash\n(?P<code>(?:(?!^```).)*)\n```"
    r"(?:\n\n(?:The [^\n`]+:\n\n)?```text\n(?P<shown>(?:(?!^```).)*)\n```"
    r"(?P<roughly>\n\nYour numbers are a little different)?)?",
    re.MULTILINE | re.DOTALL,
)


def _replace_definition(source: str, name: str, code: str) -> str:
    """Put ``code`` in the place of the function or class called ``name``."""
    found = [node for node in ast.parse(source).body if getattr(node, "name", None) == name]
    assert len(found) == 1, f"the course changes {name}, which it has not created"
    node = found[0]
    first = min([node.lineno, *(item.lineno for item in node.decorator_list)])
    lines = source.splitlines()
    return "\n".join([*lines[: first - 1], code, *lines[node.end_lineno :]])


def _replace_top(source: str, code: str) -> str:
    """Put ``code`` in the place of everything above the first class."""
    return code + "\n\n\n" + source[source.index("class ") :]


def apply_step(step: re.Match[str], source: str | None) -> str:
    """Return a file after doing what one step of the course says."""
    code = step["code"]
    if step["verb"] == "Create":
        assert source is None, f"the course creates {step['path']} twice"
        return code + "\n"
    if step["verb"] in {"Add to", "It adds to"}:
        return f"{source.rstrip()}\n\n\n{code}\n" if source else code + "\n"
    assert source is not None, f"the course changes {step['path']} before it creates it"
    if step["verb"] == "Replace the top of":
        return _replace_top(source, code)
    if step["verb"] == "Add to each load in":
        return re.sub(r"^\)\ndef ", f"    {code}\n)\ndef ", source, flags=re.MULTILINE)
    return _replace_definition(source, step["name"], code) if step["name"] else code + "\n"


def _masked(line: str) -> str:
    """A line without what differs between two runs: ids, times, spacing, order of a list."""
    line = re.sub(r"\x1b\[[0-9;?]*[A-Za-z]", "", line)
    line = re.sub(r"\b20(?:2[6-9]|[3-9]\d)-\d\d-\d\d(?: \d\d:\d\d(?::\d\d)?)?", "<now>", line)
    line = re.sub(r"\b(?=[a-f]*\d)[0-9a-f]{8,64}(?:\.\.\.|\b)", "<id>", line)
    line = re.sub(r"\bpid \d+", "pid <n>", line)
    line = re.sub(r"\b(?:\d+ min )?\d+(?:\.\d+)? ?s\b", "<n> s", line)
    # Assets that run side by side are named in any order.
    line = re.sub(r"\w+(?:, \w+)+", lambda names: ", ".join(sorted(names[0].split(", "))), line)
    return " ".join(line.split())


def not_shown(shown: str, printed: str, *, roughly: bool = False) -> list[str]:
    """The lines that the page shows and the command did not print, with any numbers if roughly."""

    def comparable(line: str) -> str:
        line = _masked(line)
        return re.sub(r"\d+", "<n>", line) if roughly else line

    lines = [comparable(line) for line in printed.splitlines()]
    whole = " ".join(lines)
    return [
        line
        for line in shown.splitlines()
        if (wanted := comparable(line)) and wanted != "..." and wanted not in whole
    ]


@dataclasses.dataclass
class Reader:
    """Someone at a terminal in the project's folder."""

    folder: Path
    environment: dict[str, str]
    problems: list[str] = dataclasses.field(default_factory=list)
    left_out: list[str] = dataclasses.field(default_factory=list)
    messages: list[str] = dataclasses.field(default_factory=list)
    page: str = ""
    screenshots: Path = Path("observatory-pages")

    @property
    def shop(self) -> Path:
        """The project that the first command creates."""
        return self.folder / "shop"

    def problem(self, text: str) -> None:
        """Note something that is not as the page says, and go on."""
        print(f"  ✗ {text}", flush=True)
        self.problems.append(f"{self.page}: {text}")

    def type(
        self, commands: str, *, fails: bool = False, shown: str = "", roughly: bool = False
    ) -> str:
        """Run a block of commands and compare what it prints with the page."""
        cwd = self.shop if self.shop.is_dir() else self.folder
        print(f"$ {commands}", flush=True)
        started = time.monotonic()
        done = subprocess.run(
            ["bash", "-ec", commands],
            cwd=cwd,
            env=self.environment,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            timeout=COMMAND_SECONDS,
            check=False,
        )
        self.judge(
            commands, done.returncode, done.stdout, fails=fails, shown=shown, roughly=roughly
        )
        print(f"  ({time.monotonic() - started:.0f} s)", flush=True)
        return done.stdout

    def judge(
        self,
        commands: str,
        code: int,
        printed: str,
        *,
        fails: bool = False,
        shown: str = "",
        roughly: bool = False,
    ) -> None:
        """Compare an outcome with what the page says."""
        first = commands.strip().splitlines()[0]
        if (code != 0) != fails:
            self.problem(f"`{first}` ended with {code}")
            print(printed[-6000:], flush=True)
        elif missing := not_shown(shown, printed, roughly=roughly):
            self.problem(f"`{first}` did not print: {' | '.join(missing)}")
            print(printed[-3000:], flush=True)

    def answer(self, command: str, replies: dict[str, str], *, shown: str = "") -> str:
        """Run one command in a terminal, and type each reply whenever its question comes."""
        print(f"$ {command}   (answering {', '.join(map(repr, replies))})", flush=True)
        child, terminal = pty.fork()
        if child == 0:
            os.chdir(self.shop)
            os.execvpe("bash", ["bash", "-c", command], self.environment)
        printed, answered = "", dict.fromkeys(replies, 0)
        started = time.monotonic()
        while time.monotonic() < started + COMMAND_SECONDS:
            if not select.select([terminal], [], [], 1)[0]:
                continue
            try:
                piece = os.read(terminal, 65536)
            except OSError:  # Linux says so when the program has ended.
                break
            if not piece:
                break
            printed += piece.decode(errors="replace")
            for question, reply in replies.items():
                # A question ends the output for as long as it waits.
                if len(re.findall(rf"{question}.*:", printed)) > answered[question]:
                    answered[question] += 1
                    os.write(terminal, f"{reply}\n".encode())
        else:
            os.kill(child, signal.SIGKILL)
        code = os.waitstatus_to_exitcode(os.waitpid(child, 0)[1])
        self.judge(command, code, printed, shown=shown)
        print(f"  ({time.monotonic() - started:.0f} s)", flush=True)
        for question in (question for question, times in answered.items() if not times):
            self.problem(f"`{command}` did not ask {question!r}: {printed}")
        return printed

    def edit(self, path: str, change: Callable[[str], str]) -> None:
        """Change a file of the project in an editor."""
        file = self.shop / path
        before = file.read_text(encoding="utf-8")
        after = change(before)
        assert after != before, f"{self.page}: the edit of {path} changed nothing"
        print(f"  edit {path}", flush=True)
        file.write_text(after, encoding="utf-8")

    def do_step(self, step: re.Match[str]) -> None:
        """Create or change a file as the page says."""
        file = self.shop / step["path"]
        print(f"  {step['verb']} {step['path']}", flush=True)
        if step["verb"] == "It adds to":
            if step["code"].strip() not in file.read_text(encoding="utf-8"):
                self.problem(f"the command did not add to {step['path']} what the page shows")
            return
        file.parent.mkdir(parents=True, exist_ok=True)
        before = file.read_text(encoding="utf-8") if file.exists() else None
        file.write_text(apply_step(step, before), encoding="utf-8")

    def watch_worker(self, _commands: str, shown: str) -> None:
        """Start the worker, read its first lines and press Ctrl-C."""
        print("$ uv run phlo worker   (then Ctrl-C)", flush=True)
        log = self.folder / "worker.log"
        with log.open("w") as out:
            worker = subprocess.Popen(
                ["uv", "run", "phlo", "worker"],
                cwd=self.shop,
                env=self.environment | {"COLUMNS": "200"},
                stdout=out,
                stderr=subprocess.STDOUT,
                start_new_session=True,
            )
        try:
            until = time.monotonic() + 120
            while "schedule 0 6" not in log.read_text() and time.monotonic() < until:
                time.sleep(0.5)
            time.sleep(1)
        finally:
            os.killpg(worker.pid, signal.SIGINT)
            code = worker.wait(60)
        printed = log.read_text()
        assets = re.findall(r"dlt_\w+|dim_\w+|fct_sales|order_items|orders", shown)
        self.judge("uv run phlo worker", 0, printed, shown="Worker ready")
        if missing := sorted(set(assets) - set(re.findall(r"\w+", printed))):
            self.problem(f"the worker does not list {', '.join(missing)}\n{printed}")
        if code not in {0, 130, -signal.SIGINT}:
            self.problem(f"the worker ended with {code} after Ctrl-C\n{printed}")

    def use_observatory(
        self, when: str, *, sends_a_file: bool = False, storage: tuple[str, ...] = ()
    ) -> None:
        """Open and use every page of Observatory in a browser.

        ``storage`` is what its Storage page has to say about where the tables are.
        """
        print(f"  Observatory {when}", flush=True)
        browser = Browser("http://localhost:3001", self.screenshots / re.sub(r"\W+", "-", when))
        try:
            if storage:
                browser.shows("/storage", *storage)
            browser.use()
        except (OSError, RuntimeError, subprocess.SubprocessError) as exc:
            self.problem(f"Observatory {when} could not be used: {exc}")
        for problem in browser.problems:
            self.problem(f"Observatory {when}: {problem}")
        if sends_a_file and not browser.exported_file:
            self.problem(f"Observatory {when} lists no exported file, and the course made one")


def _first_payment(sign: str) -> Callable[[str], str]:
    def change(text: str) -> str:
        head, first, *rest = text.splitlines(keepends=True)
        cells = first.split(",")
        at = head.strip().split(",").index("amount")
        cells[at] = sign + cells[at].lstrip("-")
        return "".join([head, ",".join(cells), *rest])

    return change


def _break_and_repair_the_model(reader: Reader) -> None:
    model = "domains/shop/transform/silver/orders.sql"
    before = (reader.shop / model).read_text(encoding="utf-8")
    reader.edit(model, lambda text: text.rstrip() + "\nwhere status = 'paid'\n")
    printed = reader.type("uv run phlo try run orders")
    for table in ("silver.orders", "gold.fct_sales"):
        # The reader's own yesterday is in it, so the numbers are not exactly the page's.
        row = re.search(
            rf"^\s*{re.escape(table)}\s+(\d+)\s+(\d+)\s+0\s+(\d+)", printed, re.MULTILINE
        )
        if not row or int(row[3]) < 30 or int(row[1]) - int(row[2]) != int(row[3]):
            reader.problem(f"`phlo try` does not say which rows of {table} disappear")
    reader.edit(model, lambda _text: before)


def _promise(name: str) -> Callable[[Reader], None]:
    def change(reader: Reader) -> None:
        old, new = ("city", "town") if name == "town" else ("town", "city")
        column = {"city": "c.city,", "town": "c.city as town,"}
        reader.edit(
            "domains/shop/transform/gold/daily_sales.sql",
            lambda text: text.replace(f"sold_on, {old},", f"sold_on, {new},").replace(
                column[old], column[new], 1
            ),
        )
        if name == "city":
            reader.type("uv run phlo run daily_sales")

    return change


def _end_of_phlo_yaml(setting: str) -> Callable[[Reader], None]:
    """Add the page's block that starts with ``setting`` to the end of ``phlo.yaml``."""

    def change(reader: Reader) -> None:
        text = (COURSE / f"{reader.page}.md").read_text(encoding="utf-8")
        block = re.findall(rf"```yaml\n({setting}:.*?)```", text, re.DOTALL)[0]
        if setting == "exports":
            shutil.rmtree("/tmp/finance", ignore_errors=True)  # reason: the page's own folder
        reader.edit("phlo.yaml", lambda content: f"{content.rstrip()}\n\n{block}")

    return change


def _new_name_for_category(reader: Reader) -> None:
    model = "domains/shop/transform/gold/daily_sales.sql"
    before = (reader.shop / model).read_text(encoding="utf-8")
    reader.edit(
        model,
        lambda text: text.replace(
            "    p.category,\n", "    p.category,\n    p.category as product_group,\n"
        ),
    )
    reader.type(
        "uv run phlo try run daily_sales", shown="gold.daily_sales: new column product_group"
    )
    reader.edit(model, lambda _text: before)


# What a page says in words. Each is done when the reader gets to those words.
IN_WORDS: dict[str, Callable[[Reader], None]] = {
    "put a minus sign in front of the first amount": lambda reader: reader.edit(
        "source/payments/2025-03-04.csv", _first_payment("-")
    ),
    "Take the minus sign out again": lambda reader: reader.edit(
        "source/payments/2025-03-04.csv", _first_payment("")
    ),
    "open [localhost:3001](http://localhost:3001)": lambda reader: reader.use_observatory(
        "when it is added"
    ),
    "open **Runs** and choose **Failed**": lambda reader: reader.use_observatory("after failures"),
    "Add `where status = 'paid'` to the end of the file": _break_and_repair_the_model,
    "change `city` to `town` in the first line": _promise("town"),
    "Change both words back": _promise("city"),
    "Put the time in `phlo.yaml`, at the end": _end_of_phlo_yaml("schedules"),
    "add this at the end of `phlo.yaml`": _end_of_phlo_yaml("backup"),
    "Put this at the end of `phlo.yaml`": _end_of_phlo_yaml("exports"),
    "add the address you got under `schedules:`": lambda reader: reader.left_out.append(
        "the heartbeat: it needs an account at Healthchecks.io"
    ),
    "make sure that is running (`uv run phlo services start`)": lambda reader: reader.type(
        "uv run phlo services start"
    ),
    "Put `p.category as product_group,` below `p.category,`": _new_name_for_category,
}


def _alerts_on(reader: Reader, command: str, shown: str) -> None:
    before = len(reader.messages)
    replies = {r"https:// URL\)": reader.environment["COURSE_ALERTS_URL"]}
    reader.answer(command, replies, shown=shown)
    if len(reader.messages) == before:
        reader.problem("no test message arrived at the address of the alerts")


# Blocks that need more than to be run.
SPECIAL: dict[str, Callable[[Reader, str, str], None]] = {
    "uv run phlo worker": Reader.watch_worker,
    "uv run phlo alerts on": _alerts_on,
}

# The numbers after chapter 3 include the reader's own yesterday, as the page says.
OWN_NUMBERS = ("/api/v1/semantic/query",)


@contextlib.contextmanager
def messages(reader: Reader) -> Iterator[str]:
    """An address that takes the alerts, in Slack's place."""

    class Channel(http.server.BaseHTTPRequestHandler):
        def do_POST(self) -> None:
            size = int(self.headers.get("Content-Length", 0))
            reader.messages.append(self.rfile.read(size).decode(errors="replace"))
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b"ok")

        def log_message(self, format: str, *args: object) -> None:
            """Keep the output to what the reader sees."""

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Channel)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        yield f"http://127.0.0.1:{server.server_port}/alerts"
    finally:
        server.shutdown()


# Blocks of the server chapter that belong to the reader's own computer; the rest is typed on
# the server. Here both are this machine, so an address of either is a folder on it.
ON_OWN_COMPUTER = (
    "git remote add",
    "secrets encrypt",
    "secrets recipients add",
    "scp ",
    'git commit -am "Back up every night"',
    "git tag v2",
)
NOT_ON_ONE_MACHINE = {"ssh -N": "a tunnel to another machine"}
STOP_THE_SERVER = "sudo -iu phlo sh -c 'cd /srv/shop && .venv/bin/phlo services stop'"
# The helper holds this lock until it has finished its work and is gone.
STOP_THE_HELPER = """uv run phlo helper stop
flock --timeout 300 .phlo/host-jobs/helper.lock true"""
BACKUP_OF_THE_NIGHT = """job=$(uv run phlo upkeep run backups --json |
  python3 -c 'import json, sys; print(json.load(sys.stdin)["data"]["job"])')
state() {
  uv run phlo helper show "$job" --json |
    python3 -c 'import json, sys; print(json.load(sys.stdin)["data"]["state"])'
}
while [[ "$(state)" =~ ^(waiting|running)$ ]]; do sleep 5; done
uv run phlo helper show $job"""
SHOP_REPOSITORY = "git@github.com:you/shop.git"


class Server:
    """The machine that the server chapter fills, with its own user and its own secrets."""

    def __init__(self, reader: Reader) -> None:
        """Make the empty repository that the page asks for."""
        self.reader = reader
        self.repository = reader.folder / "shop.git"
        self.revenue = self.key = self.folder = self.backup = ""
        self.is_phlo = False
        subprocess.run(["git", "init", "-q", "--bare", "-b", "main", self.repository], check=True)
        count = int(reader.environment["GIT_CONFIG_COUNT"])
        reader.environment |= {
            "GIT_CONFIG_COUNT": str(count + 1),
            f"GIT_CONFIG_KEY_{count}": f"url.{self.repository}.insteadOf",
            f"GIT_CONFIG_VALUE_{count}": SHOP_REPOSITORY,
        }

    def let_phlo_read_git(self) -> None:
        """Give the server's user the addresses that stand in for GitHub's."""
        environment = self.reader.environment
        settings = {"safe.directory": "*"}
        for number in range(int(environment["GIT_CONFIG_COUNT"])):
            name = environment[f"GIT_CONFIG_KEY_{number}"]
            if name.startswith("url."):
                settings[name] = environment[f"GIT_CONFIG_VALUE_{number}"]
        lines = [f"git config --global {name!r} {value!r}" for name, value in settings.items()]
        if "UV_NO_GITHUB_FAST_PATH" in environment:
            lines.append("echo 'export UV_NO_GITHUB_FAST_PATH=1' >> ~/.profile")
        self.type("\n".join(lines))

    def type(self, commands: str, *, shown: str = "", reply: str = "") -> str:
        """Type commands on the server, as the user and in the folder that the last ones left."""
        printed = ""
        for part in re.split(r"^(sudo -iu phlo|exit)$", commands, flags=re.MULTILINE):
            if part in {"sudo -iu phlo", "exit"}:
                if (part == "exit") != self.is_phlo:
                    self.reader.problem(f"`{part}` is typed by {'phlo' if self.is_phlo else 'you'}")
                self.is_phlo, self.folder = part != "exit", ""
            elif part := part.replace("exec bash -l", "").strip():
                printed = self._run(part, shown, reply)
        return printed

    def _run(self, commands: str, shown: str, reply: str) -> str:
        reader = self.reader
        script, where = reader.folder / "typed.sh", reader.folder / "where"
        where.touch()
        where.chmod(0o666)
        cd = f"cd {self.folder}\n" if self.folder else "cd\n"
        script.write_text(f"set -e\n{cd}{commands}\npwd > {where}\n", encoding="utf-8")
        script.chmod(0o644)
        user = "phlo" if self.is_phlo else "you"
        print("\n".join(f"  {user}@server: {line}" for line in commands.splitlines()), flush=True)
        run = f"sudo -iu phlo bash -l {script}" if self.is_phlo else f"bash {script}"
        printed = (
            reader.answer(run, {r"\[y/N\]": reply}, shown=shown)
            if reply
            else reader.type(run, shown=shown)
        )
        self.folder = where.read_text(encoding="utf-8").strip()
        return printed

    def do_block(self, block: re.Match[str]) -> None:
        """Do one block of the chapter on the machine it is meant for."""
        reader, commands, shown = self.reader, block["code"], block["shown"] or ""
        for part, reason in NOT_ON_ONE_MACHINE.items():
            if part in commands:
                reader.left_out.append(f"`{commands.splitlines()[-1]}`: it needs {reason}")
                return
        if any(part in commands for part in ON_OWN_COMPUTER):
            self._on_own_computer(commands)
        elif commands.startswith("uv run phlo secrets key"):
            printed = self.type(commands)
            self.key = next(iter(re.findall(r"age1\w+", printed)), "no-key-was-printed")
        elif commands == "uv run phlo backup create":
            printed = self.type(commands)
            self.backup = [
                "no-id-was-printed",
                *re.findall(r"\b\d{8}T\d{6}Z-\w+", printed),
            ][-1]
        elif "semantic query --metric revenue" in commands:
            commands = commands.replace("BACKUP_ID", self.backup)
            if self.revenue not in (printed := self.type(commands)):
                reader.problem(f"the server's revenue is not {self.revenue}: {printed[-500:]}")
        elif "phlo deploy v2" in commands:
            self.type(commands, shown=shown.replace("[y/N]: y", "[y/N]:"), reply="y")
        elif "phlo deploy --back" in commands:
            self.type(commands, reply="y")
        else:
            self.type(commands, shown=shown)
            if "useradd" in commands:
                self.let_phlo_read_git()

    def _on_own_computer(self, commands: str) -> None:
        reader = self.reader
        if "recipients add" in commands:
            commands = re.sub(r"age1\w+", self.key, commands)
        if "scp " in commands:
            printed = reader.type("uv run phlo semantic query --metric revenue")
            self.revenue = printed.split()[-1]
            commands = commands.replace("scp ", "cp ").replace("you@your-server:/tmp/", "/tmp/")
        if "git tag v2" in commands:
            reader.edit(
                "domains/shop/transform/silver/orders.sql",
                lambda text: f"-- One row per order.\n{text}",
            )
        reader.type(commands)

    def stop(self) -> None:
        """Stop what runs in the server's project."""
        self.reader.type(STOP_THE_SERVER)

    def _do_cron_line(self, when: str, command: str) -> None:
        """Do what cron does at ``when``, with phlo's line for ``command`` and cron's bare shell."""
        jobs = subprocess.check_output(["sudo", "crontab", "-u", "phlo", "-l"], text=True)
        lines = [
            line
            for line in jobs.splitlines()
            if line.startswith(when) and f"-m phlo {command} " in line
        ]
        if len(lines) != 1:
            self.reader.problem(f"cron has {len(lines)} lines for {when} {command}: {jobs}")
            return
        script = self.reader.folder / "cron.sh"
        # In a crontab, a bare % ends the command and \\% is the character.
        script.write_text(
            lines[0][len(when) :].strip().replace(r"\%", "%") + "\n", encoding="utf-8"
        )
        script.chmod(0o644)
        bare = "env -i HOME=/home/phlo LOGNAME=phlo SHELL=/bin/sh PATH=/usr/bin:/bin"
        self.reader.type(f"cd / && sudo -u phlo {bare} sh {script}")

    def restart(self) -> None:
        """What a reboot does to the services, on a machine that must stay on."""
        self.reader.left_out.append("`sudo reboot`: cron's line for a start is done instead")
        self.type("exit")
        self.stop()
        self._do_cron_line("@reboot", "services start")
        self.reader.use_observatory("on the server")

    def backup_of_the_night(self) -> None:
        """Have phlo's helper make the backup, after cron has started it as on a reboot."""
        self.type(STOP_THE_HELPER)
        self._do_cron_line("@reboot", "helper start")
        self.type(BACKUP_OF_THE_NIGHT)
        if "20" not in self.type("uv run phlo backup list"):
            self.reader.problem("the nightly backup made no backup")

    def job_of_the_hour(self) -> None:
        """Do once what cron does each hour, exactly as its line says."""
        line = subprocess.check_output(["cat", "/etc/cron.d/shop-orders"], text=True)
        self.reader.type(f"sudo -u phlo sh -c {line.split(maxsplit=6)[6].strip()!r}")


def _command_blocks(text: str) -> list[re.Match[str]]:
    """The command blocks of a page, without scripts that the reader saves in a file."""
    files = [step.span() for step in STEP.finditer(text)]
    return [
        block
        for block in BLOCK.finditer(text)
        if not any(start < block.start() < end for start, end in files)
    ]


def _server_events(
    reader: Reader, server: Server, text: str
) -> list[tuple[int, Callable[[], object]]]:
    words = {
        "Leave the `phlo` user with `exit`, run `sudo reboot`": server.restart,
        "Every night at 02:00, well before the loads": server.backup_of_the_night,
        "It runs every hour and skips a day": server.job_of_the_hour,
    }
    return [
        *((text.index(said), act) for said, act in words.items()),
        *(
            (block.start(), lambda block=block: server.do_block(block))
            for block in _command_blocks(text)
        ),
    ]


def read_page(
    reader: Reader, page: str, *, server: Server | None = None, accounts: Accounts | None = None
) -> None:
    """Do everything a page says, from top to bottom."""
    print(f"\n=== {page}", flush=True)
    reader.page = page
    text = (COURSE / f"{page}.md").read_text(encoding="utf-8")
    events: list[tuple[int, Callable[[], object]]] = []
    for step in STEP.finditer(text):
        events.append((step.start(), lambda step=step: reader.do_step(step)))
    for words, act in IN_WORDS.items():
        if (at := text.find(words)) >= 0:
            events.append((at, lambda act=act: act(reader)))
    if page == SERVER_PAGE and server:
        events += _server_events(reader, server, text)
    elif page == ACCOUNTS_PAGE and accounts:
        events += [(text.index(said), act) for said, act in accounts.words(text).items()]
        for block in _command_blocks(text):
            events.append((block.start(), lambda block=block: accounts.do_block(block)))
    else:
        for block in _command_blocks(text):
            events.append((block.start(), lambda block=block: _do_block(reader, block)))
    for _at, act in sorted(events, key=lambda event: event[0]):
        act()


def _fails(commands: str, shown: str) -> bool:
    """Whether the page shows a command that fails. ``phlo why`` works, and tells of a failure."""
    return shown.startswith("✗") and "phlo why" not in commands


def _do_block(reader: Reader, block: re.Match[str]) -> None:
    commands, shown = block["code"], block["shown"] or ""
    roughly = bool(block["roughly"])
    for start, act in SPECIAL.items():
        if commands.startswith(start):
            return act(reader, commands, shown)
    if any(part in commands for part in OWN_NUMBERS):
        printed = reader.type(commands)
        rows = json.loads(printed[printed.index("{") :]) if "{" in printed else {}
        if '"city": "Leeds"' not in json.dumps(rows):
            reader.problem(f"the API gave no revenue per city: {printed[-2000:]}")
        return None
    reader.type(commands, fails=_fails(commands, shown), shown=shown, roughly=roughly)
    return None


def check_the_machines_own_python(reader: Reader) -> None:
    """Give the reader a Python that is too new, and see that phlo is not installed on it."""
    support = runpy.run_path(str(ROOT / "src" / "phlo" / "cli" / "python_support.py"))
    major, minor = support["NEWEST_SUPPORTED"]
    reader.page = "a Python that is too new"
    reader.type(f"uv python install --no-bin {major}.{minor + 1}")
    if f"{major}.{minor + 1}" not in (found := reader.type("uv python find")):
        reader.problem(
            f"uv does not choose the newest Python here, so this proves nothing: {found}"
        )
    first = (COURSE / "load-the-shop.md").read_text(encoding="utf-8")
    requirement = re.findall(r'uvx .*--from ("[^"]+")', first)[0]
    # The pages name a Python. Without that, phlo itself has to keep uv from this one.
    reader.type(f"uvx --from {requirement} phlo --version", shown="phlo, version")


def look_at_an_empty_shop(reader: Reader) -> None:
    """Use Observatory before anything is loaded, in a shop that is thrown away after."""
    first = _command_blocks((COURSE / "load-the-shop.md").read_text(encoding="utf-8"))[0]["code"]
    empty = dataclasses.replace(reader, folder=reader.folder / "empty", page="an empty shop")
    empty.folder.mkdir()
    empty.type(first)
    try:
        empty.type("uv run phlo services add observatory")
        empty.use_observatory("in an empty shop")
    finally:
        empty.type("uv run phlo services stop")


# A shop made with this phlo must still work after an update. It is the first that leaves
# the packages it adds free to move on: with an older one, Observatory stays pinned to the
# version it was added at. Move it on only when an update is meant to need more than UPDATE
# does: since then the project's code moved to a folder for each domain.
OLDER_PHLO = "e7e2aa3d7a7172070ba5730beebc3a43d7328048"
VERSION = re.compile(r'^(version = "\d+\.\d+\.)(\d+)"', re.MULTILINE)
UPDATE = """uv run phlo services stop
uv lock --upgrade
uv sync
uv run phlo migrate domains --write
uv run phlo services start"""


def update_an_older_shop(reader: Reader, repository: Path) -> None:
    """Make a shop with an older phlo, update it, and use Observatory in it."""
    _older_phlo_as_repository(repository)
    first = _command_blocks((COURSE / "load-the-shop.md").read_text(encoding="utf-8"))[0]["code"]
    older = dataclasses.replace(reader, folder=reader.folder / "older", page="an older shop")
    older.folder.mkdir()
    older.type(first)
    try:
        older.type("uv run phlo services add observatory")
        _checkout_as_repository(repository, later=True)
        older.type(UPDATE)
        older.use_observatory("in an older shop after an update")
    finally:
        older.type("uv run phlo services stop")
        # The chapters after this are about the checkout as it is.
        _checkout_as_repository(repository)


def _older_phlo_as_repository(folder: Path) -> None:
    """OLDER_PHLO's files as a repository."""
    have = ["git", "cat-file", "-e", f"{OLDER_PHLO}^{{commit}}"]
    if subprocess.run(have, cwd=ROOT, check=False).returncode:
        # CI's checkout has one commit.
        fetch = ["git", "fetch", "-q", "--depth=1", f"{GITHUB}.git", OLDER_PHLO]
        subprocess.run(fetch, cwd=ROOT, check=True)
    _clear(folder)
    archive = subprocess.check_output(["git", "archive", OLDER_PHLO], cwd=ROOT)
    subprocess.run(["tar", "-x"], cwd=folder, input=archive, check=True)
    _commit(folder)


def _checkout_as_repository(folder: Path, *, later: bool = False) -> Path:
    """This checkout's files as a repository. uv cannot use a shallow one, which CI has.

    ``later`` gives every package the version after its own, as a release does. Otherwise
    a shop that cannot take a new version would first show it in the release.
    """
    _clear(folder)
    files = subprocess.check_output(["git", "ls-files", "-z"], cwd=ROOT).decode().split("\0")
    for name in filter(None, files):
        if (ROOT / name).is_file():
            (folder / name).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(ROOT / name, folder / name)
    if later:
        for project in (folder / "pyproject.toml", *folder.glob("packages/*/pyproject.toml")):
            text = project.read_text(encoding="utf-8")
            project.write_text(VERSION.sub(_next_version, text, count=1), encoding="utf-8")
    _commit(folder)
    return folder


def _next_version(version: re.Match[str]) -> str:
    return f'{version[1]}{int(version[2]) + 1}"'


def _clear(folder: Path) -> None:
    for old in folder.iterdir():
        if old.name != ".git":
            shutil.rmtree(old) if old.is_dir() else old.unlink()


def _commit(folder: Path) -> None:
    git = ["git", "-c", "user.name=t", "-c", "user.email=t@example.com"]
    git += ["-c", "commit.gpgsign=false"]
    if not (folder / ".git").exists():
        subprocess.run([*git, "init", "-q", "-b", "main"], cwd=folder, check=True)
    for arguments in (["add", "-Af"], ["commit", "-qm", "phlo"]):
        subprocess.run([*git, *arguments], cwd=folder, check=True)


def _environment(folder: Path, *, published: bool) -> dict[str, str]:
    """A reader's own environment: nothing of this checkout, and a home that is empty."""
    # With CI set, phlo asks no questions, and the pages expect some.
    left_out = {"CI", "VIRTUAL_ENV", "PYTHONPATH", "UV_PYTHON", "UV_PROJECT_ENVIRONMENT"}
    kept = {
        name: value
        for name, value in os.environ.items()
        if name not in left_out and not name.startswith(("PHLO_", "GIT_", "XDG_"))
    }
    home = folder / "home"
    home.mkdir(exist_ok=True)
    settings = [
        ("user.name", "Reader"),
        ("user.email", "reader@example.com"),
        ("init.defaultBranch", "main"),
        ("commit.gpgsign", "false"),
    ]
    if not published:
        repository = folder / "phlo"
        if not repository.exists():
            repository.mkdir()
            _checkout_as_repository(repository)
        settings.append((f"url.{repository.as_uri()}.insteadOf", GITHUB))
        kept["UV_NO_GITHUB_FAST_PATH"] = "1"  # It would ask GitHub for the newest commit.
    for number, (name, value) in enumerate(settings):
        kept |= {f"GIT_CONFIG_KEY_{number}": name, f"GIT_CONFIG_VALUE_{number}": value}
    return kept | {
        "GIT_CONFIG_COUNT": str(len(settings)),
        "HOME": str(home),
        "COLUMNS": "200",
        # Like a Mac whose only Python is the newest one of Homebrew.
        "UV_PYTHON_PREFERENCE": "only-managed",
    }


def main() -> int:
    """Do the course and say what was not as the pages say."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--published", action="store_true", help="install phlo from GitHub itself")
    parser.add_argument(
        "--server",
        action="store_true",
        help="do chapter 5 too: this adds a user, /srv/shop and cron jobs here",
    )
    parser.add_argument(
        "--accounts",
        action="store_true",
        help="do chapter 7 too, with the accounts at R2 and MotherDuck in the environment",
    )
    parser.add_argument("--from", dest="first", help="continue a kept --folder at this page")
    parser.add_argument("--folder", type=Path, help="an empty folder to work in")
    parser.add_argument("--screenshots", type=Path, help="where the pictures of Observatory go")
    args = parser.parse_args()
    folder = args.folder or Path(tempfile.mkdtemp(prefix="phlo-course-"))
    folder.mkdir(parents=True, exist_ok=True)
    folder.chmod(0o755)  # PostgreSQL runs as another user when this one is root.
    reader = Reader(folder, _environment(folder, published=args.published))
    reader.screenshots = (args.screenshots or folder / "observatory-pages").absolute()
    if not args.first:
        check_the_machines_own_python(reader)
        if args.published:
            reader.left_out.append("an update of an older shop: run it without --published")
        else:
            update_an_older_shop(reader, folder / "phlo")
        look_at_an_empty_shop(reader)
    pages = json.loads((COURSE / "meta.json").read_text(encoding="utf-8"))["pages"]
    pages = pages[pages.index(args.first) :] if args.first else pages
    server = Server(reader) if args.server else None
    accounts = Accounts(reader, server) if args.accounts else None
    try:
        with messages(reader) as address:
            reader.environment["COURSE_ALERTS_URL"] = address
            for page in pages:
                if page == SERVER_PAGE and server:
                    read_page(reader, page, server=server)
                    reader.type(STOP_THE_SERVER)
                elif page == SERVER_PAGE:
                    reader.left_out.append(f"{page}: run it with --server on a Linux machine")
                elif page == ACCOUNTS_PAGE and not accounts:
                    reader.left_out.append(f"{page}: run it with --accounts, by hand")
                else:
                    read_page(reader, page, accounts=accounts)
            reader.use_observatory(
                "at the end", sends_a_file=True, storage=("Table files in .phlo/ducklake/data/",)
            )
    finally:
        if accounts:
            accounts.clean_up()
        if (reader.shop / ".phlo").is_dir():
            subprocess.run(
                ["uv", "run", "phlo", "services", "stop"],
                cwd=reader.shop,
                env=reader.environment,
                check=False,
            )
    print("\nNot run:" if reader.left_out else "\nEverything ran.")
    for part in reader.left_out:
        print(f"- {part}")
    print(f"\n{len(reader.problems)} problem(s)")
    for problem in reader.problems:
        print(f"- {problem}")
    return 1 if reader.problems else 0


if __name__ == "__main__":
    sys.exit(main())
