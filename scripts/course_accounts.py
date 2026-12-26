"""Do the course's extra chapter with real accounts at Cloudflare R2 and MotherDuck.

``run_course.py --accounts`` uses this, and only a person starts that. The accounts are for
tests: what the chapter leaves there is deleted, also after a chapter that went wrong. Their
keys come from the variables that ``.github/workflows/course.yml`` sets.
"""

from __future__ import annotations

import json
import os
import re
from collections.abc import Callable
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from run_course import Reader, Server

NEEDED = (
    "R2_TEST_ACCOUNT_ID",
    "R2_TEST_ACCESS_KEY_ID",
    "R2_TEST_SECRET_ACCESS_KEY",
    "MOTHERDUCK_TEST_TOKEN",
)
# The names that the page gives to what a reader makes.
BUCKET, ACCOUNT, DATABASE = "my-shop", "ACCOUNT_ID", "shop"

REVENUE = "uv run phlo semantic query --metric revenue"

# What a program of MotherDuck's own user does; phlo and its settings are not in it.
AT_MOTHERDUCK = """
import json, os, sys
import duckdb

conn = duckdb.connect()
conn.execute("INSTALL motherduck; LOAD motherduck")
conn.execute(f"SET motherduck_token = '{os.environ['MOTHERDUCK_TEST_TOKEN']}'")
conn.execute("ATTACH 'md:'")
"""
ASK = """
conn.execute("ATTACH IF NOT EXISTS 'md:shop'")
rows = conn.execute(sys.argv[1]).fetchall()
print("ROWS " + json.dumps([[str(value) for value in row] for row in rows]))
"""
CLEAN_UP = """
from phlo.storage.files import Bucket

listed = "SELECT name FROM md_information_schema.databases"
if "shop" in {name for (name,) in conn.execute(listed).fetchall()}:
    conn.execute("DROP DATABASE shop CASCADE")
conn.execute('DROP SECRET IF EXISTS "phlo_shop_files" FROM motherduck')
bucket = Bucket(
    f"s3://{os.environ['R2_TEST_BUCKET']}/shop/",
    endpoint=f"https://{os.environ['R2_TEST_ACCOUNT_ID']}.r2.cloudflarestorage.com",
    region="auto",
    keys=(os.environ["R2_TEST_ACCESS_KEY_ID"], os.environ["R2_TEST_SECRET_ACCESS_KEY"]),
)
files = list(bucket.files())
for name in files:
    bucket.remove(name)
print(f"Deleted {len(files)} files and the database shop")
"""


class Accounts:
    """The reader's accounts, and the numbers that must not change on the way."""

    def __init__(self, reader: Reader, server: Server | None) -> None:
        """Take the keys from the environment; without them nothing here can be done."""
        if missing := [name for name in NEEDED if not os.environ.get(name)]:
            raise SystemExit(f"--accounts needs {', '.join(missing)}")
        self.reader, self.server = reader, server
        self.bucket = os.environ.get("R2_TEST_BUCKET") or "phlo-test"
        reader.environment["R2_TEST_BUCKET"] = self.bucket
        self.revenue: list[str] = []
        self.seen: list[list[list[str]]] = []

    def words(self, text: str) -> dict[str, Callable[[], object]]:
        """What the chapter says in words, and what a reader then does."""
        [question] = re.findall(r"```sql\n(.*?)\n```", text, re.DOTALL)
        return {
            "In Observatory, **Lakehouse** and then **Storage** says the same": self.observatory,
            "Run this there, in a new cell": lambda: self.ask(question),
            "Then run the query of step 5 in MotherDuck again": lambda: self.ask(question),
            "Look there with `uv run phlo storage show`": self.look_at_the_server,
        }

    def do_block(self, block: re.Match[str]) -> None:
        """Do one block of the chapter, with the accounts in the place of the page's names."""
        reader, commands = self.reader, block["code"]
        shown = (block["shown"] or "").replace(BUCKET, self.bucket)
        shown = shown.replace(ACCOUNT, os.environ["R2_TEST_ACCOUNT_ID"])
        at_r2 = f"https://{os.environ['R2_TEST_ACCOUNT_ID']}.r2.cloudflarestorage.com"
        if commands == "uv run phlo storage use r2":
            replies = {
                "S3 API address": f"{at_r2}/{self.bucket}",
                "Access key ID": os.environ["R2_TEST_ACCESS_KEY_ID"],
                "Secret access key": os.environ["R2_TEST_SECRET_ACCESS_KEY"],
                r"Move them\?": "y",
            }
            reader.answer(commands, replies, shown=shown)
        elif commands == "uv run phlo storage use motherduck":
            token = os.environ["MOTHERDUCK_TEST_TOKEN"]
            reader.answer(commands, {"access token": token, r"Go on\?": "y"}, shown=shown)
        elif commands.startswith("uv run phlo storage use motherduck --back"):
            for command, question in zip(
                commands.splitlines(), (r"Go on\?", r"Move them\?"), strict=True
            ):
                reader.answer(command, {question: "y"})
        elif commands == REVENUE:
            self.compare(reader.type(commands).split()[-1])
        elif "git tag" in commands or commands.startswith("sudo"):
            if self.server is None:
                first = commands.splitlines()[0]
                reader.left_out.append(f"`{first}`: it needs the server of chapter 5")
            elif "git tag" in commands:
                reader.type(commands)
            else:
                self.server.is_phlo = False  # The reader signs in to the server again.
                self.server.type(commands, reply="y")
        else:
            reader.type(commands, shown=shown)

    def compare(self, revenue: str) -> None:
        """The number stays the same through both moves, and grows with the day of step 6."""
        self.revenue.append(revenue)
        print(f"  the revenue is {revenue}", flush=True)
        same = len(set(self.revenue)) == 1
        if same != (len(self.revenue) < 3):
            self.reader.problem(f"the revenue was {', then '.join(self.revenue)}")

    def ask(self, question: str) -> None:
        """Let MotherDuck answer, and compare it with what the project itself says."""
        printed = self._program(AT_MOTHERDUCK + ASK, question)
        found = re.findall(r"^ROWS (.*)$", printed, re.MULTILINE)
        rows = json.loads(found[0]) if found else []
        print(f"  MotherDuck says {rows}", flush=True)
        here = self.reader.type(f'uv run phlo duckdb query "{question.replace("shop.", "", 1)}"')
        if len(rows) != 3 or [line.split() for line in here.splitlines()[-3:]] != rows:
            self.reader.problem(f"MotherDuck says {rows}, and the project says {here}")
        if rows in self.seen:
            self.reader.problem("MotherDuck does not see the day that was loaded")
        self.seen.append(rows)

    def observatory(self) -> None:
        """Use every page with the tables in the cloud."""
        self.reader.use_observatory("with the tables in the cloud")

    def look_at_the_server(self) -> None:
        """The version that was put live uses the same tables."""
        if self.server is None:
            return
        printed = self.server.type(f"uv run phlo storage show\n{REVENUE}\nexit")
        if "the MotherDuck database shop" not in printed:
            self.reader.problem(f"the server does not use MotherDuck: {printed}")

    def clean_up(self) -> None:
        """Delete what the reader made, as the page says at its end."""
        self._program(AT_MOTHERDUCK + CLEAN_UP)

    def _program(self, code: str, *arguments: str) -> str:
        file = self.reader.folder / "at_the_accounts.py"
        file.write_text(code, encoding="utf-8")
        words = " ".join(f'"{argument}"' for argument in arguments)
        return self.reader.type(f"uv run python {file} {words}".strip())
