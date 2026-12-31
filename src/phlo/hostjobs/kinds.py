"""The commands a page may ask the host to run, and what each may be told."""

from __future__ import annotations

import shlex
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Annotated, Any, Literal, Self

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    SecretStr,
    StringConstraints,
    model_validator,
)

from phlo.hostjobs import pages

# Never starts with a dash, so a name cannot become an option of the command.
# A name, and maybe extras and versions. Never an option, a file or an address.
_PACKAGE = Annotated[
    str,
    StringConstraints(
        max_length=200,
        pattern=r"^[A-Za-z0-9](?:[A-Za-z0-9._-]*[A-Za-z0-9])?(?:\[[A-Za-z0-9._,-]+\])?"
        r"(?:(?:[=!~]=|[<>]=?)[A-Za-z0-9.*+!]+(?:,(?:[=!~]=|[<>]=?)[A-Za-z0-9.*+!]+)*)?$",
    ),
]
_NAME = Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,127}$")]


# An asset's key, or its last part.
_ASSET = Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9_][A-Za-z0-9_./-]{0,511}$")]


# A table as the catalog names it: its schema, a dot and its own name.
_TABLE = Annotated[str, StringConstraints(pattern=r"^[^\s\x00-\x1f-][^\x00-\x1f]{0,254}$")]


class UnknownHostJob(ValueError):
    """Someone asked for work that is not on the list, or with details that do not fit."""


class _Details(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    @property
    def names_it(self) -> str:
        """What this is done to, for the audit log: a name, and never a value or a secret."""
        return ""


class Services(_Details):
    """Which services; at least one, because all of them would take the page away too."""

    services: list[_NAME] = Field(min_length=1, max_length=50)

    @property
    def names_it(self) -> str:
        return ", ".join(self.services)


class AWord(_Details):
    """What to look for among the packages."""

    word: _NAME

    @property
    def names_it(self) -> str:
        return self.word


class NewPackages(_Details):
    """Python packages by name, each with a version where one is needed, such as ``lxml>=5``."""

    packages: list[_PACKAGE] = Field(min_length=1, max_length=20)

    @property
    def names_it(self) -> str:
        return ", ".join(self.packages)


class ATool(_Details):
    """A tool someone may add or remove: the name of a service or of a group of them."""

    name: _NAME

    @property
    def names_it(self) -> str:
        return self.name


class AnAlertPlace(_Details):
    """A place for alerts, by the name that `alerts.look` gives it."""

    place: _NAME
    # What someone filled in for it, as JSON, where the place needs anything. Which of it is
    # secret is for the destination to know, so all of it is taken as such.
    values: SecretStr | None = Field(
        default=None,
        min_length=2,
        max_length=4000,
        title="What the place needs",
        description="Which things these are depends on the place.",
    )

    @property
    def names_it(self) -> str:
        return self.place


class AChange(_Details):
    """A change made in Observatory."""

    change: _NAME

    @property
    def names_it(self) -> str:
        return self.change


class AnUndo(AChange):
    """A change to undo, or one model of it."""

    model: _ASSET | None = None

    @property
    def names_it(self) -> str:
        return f"{self.model} of {self.change}" if self.model else self.change


class ATryName(_Details):
    """A try that exists."""

    name: _NAME

    @property
    def names_it(self) -> str:
        return self.name


class Nothing(_Details):
    """For what needs no details."""


class ABackup(_Details):
    """A backup that exists."""

    backup: _NAME

    @property
    def names_it(self) -> str:
        return self.backup


class ARestore(ABackup):
    """A backup to go back to, and whether to keep a backup of what is there now."""

    keep_current: bool = True


class ARestoredTable(ABackup):
    """A table to bring back from a backup, in its place or under another name beside it."""

    table: _TABLE
    as_name: _TABLE | None = None
    keep_current: bool = False

    @property
    def names_it(self) -> str:
        return f"{self.as_name or self.table} from {self.backup}"


class ABackupSchedule(_Details):
    """When backups are made by themselves, and for how long they are kept."""

    cron: Annotated[str, StringConstraints(pattern=r"^[0-9*][0-9A-Za-z*,/ -]{8,99}$")]
    keep_days: int = Field(ge=1, le=3650)

    @property
    def names_it(self) -> str:
        return self.cron


# A person fills these in on a card too, which says the title and the description.
_ACCESS_KEY = Annotated[
    SecretStr,
    Field(
        min_length=1,
        max_length=1000,
        title="Access key",
        description="The first half of the bucket's pair of keys, often called access key ID.",
    ),
]
_SECRET_KEY = Annotated[
    SecretStr,
    Field(
        min_length=1,
        max_length=1000,
        title="Secret key",
        description="The other half, often called secret access key. The service shows it once, "
        "when it makes the pair.",
    ),
]


class AnUpkeepTime(_Details):
    """One of phlo's own jobs, and when it runs. Without a time it does not."""

    job: str = Field(pattern=r"^[a-z][a-z-]{0,31}$")
    cron: str | None = Field(default=None, max_length=100, pattern=r"^[^-]")


class AnUpkeepWatch(_Details):
    """What phlo does about problems by itself, and whether it may."""

    job: Literal["look-into", "make-issues", "close-issues"]
    on: bool
    # Minutes for looking into problems, hours for making issues.
    after: int | None = Field(default=None, ge=0, le=8760)
    most: int | None = Field(default=None, ge=1, le=1000)
    tracker: str | None = Field(default=None, pattern=r"^[a-z][a-z0-9_-]{0,63}$")
    place: str | None = Field(default=None, max_length=512, pattern=r"^[^-\s]\S*$")


def _watch(details: AnUpkeepWatch) -> Command:
    if not details.on:
        return Command(["upkeep", "set", details.job, "--off", "--json"])
    unit = "h" if details.job == "make-issues" else "m"
    return Command(
        ["upkeep", "set", details.job]
        + ([] if details.after is None else ["--after", f"{details.after}{unit}"])
        + ([] if details.most is None else ["--most", str(details.most)])
        + ([] if details.place is None else ["--in", f"{details.tracker}:{details.place}"])
        + ["--json"]
    )


class ABucket(_Details):
    """Where a copy of every backup goes."""

    endpoint: Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9][A-Za-z0-9.:/_-]{0,254}$")]
    bucket: _NAME
    region: _NAME | None = None
    lock_days: int | None = Field(default=None, ge=1, le=36500)
    access_key: _ACCESS_KEY
    secret_key: _SECRET_KEY

    @property
    def names_it(self) -> str:
        return f"{self.endpoint}/{self.bucket}"


_FOLDER = Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9][A-Za-z0-9._/-]{0,254}$")]


class AnR2Bucket(_Details):
    """A Cloudflare R2 bucket for the tables' files, by the address Cloudflare shows."""

    address: Annotated[str, StringConstraints(pattern=r"^https://[A-Za-z0-9.-]+/[A-Za-z0-9.-]+$")]
    folder: _FOLDER | None = None
    access_key: _ACCESS_KEY
    secret_key: _SECRET_KEY

    @property
    def names_it(self) -> str:
        return self.address


class AnS3Bucket(AnR2Bucket):
    """A bucket on Amazon S3, or at ``endpoint``, for the tables' files."""

    address: Annotated[str, StringConstraints(pattern=r"^s3://[A-Za-z0-9.-]+$")]
    region: _NAME
    endpoint: (
        Annotated[str, StringConstraints(pattern=r"^https?://[A-Za-z0-9.:\[\]-]{1,254}$")] | None
    ) = None


class ACatalogueService(_Details):
    """A service that the project's table store can keep its catalogue at."""

    service: _NAME

    @property
    def names_it(self) -> str:
        return self.service


class ACatalogueDatabase(ACatalogueService):
    """The database at the service for the lakehouse's catalogue, and an access token."""

    database: Annotated[str, StringConstraints(pattern=r"^[a-z][a-z0-9_]{0,62}$")] | None = None
    token: SecretStr = Field(
        min_length=1,
        max_length=4000,
        title="Access token",
        description="The service makes one in its settings. phlo signs in there with it.",
    )
    # Whether the service gets the bucket's keys, to read the tables itself.
    share_keys: bool = True

    @property
    def names_it(self) -> str:
        return f"{self.service}, {self.database}" if self.database else self.service


# As a model server or a company calls it, such as hf.co/someone/a-model:Q4_K_M.
_MODEL = Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9][A-Za-z0-9._:/@-]{0,199}$")]


class AModelHere(_Details):
    """A language model for this computer. Without a name, the one that phlo suggests."""

    model: _MODEL | None = None

    @property
    def names_it(self) -> str:
        return self.model or ""


class CompanyKey(_Details):
    """A company with language models, and a key for it unless the project has one."""

    company: Annotated[str, StringConstraints(pattern=r"^[a-z][a-z0-9_-]{0,63}$")]
    key: SecretStr | None = Field(
        default=None,
        min_length=1,
        max_length=4000,
        title="API key",
        description="The company makes one in your account there. Leave this empty when the "
        "project has a key for it already.",
    )

    @property
    def names_it(self) -> str:
        return self.company


class CompanyModel(CompanyKey):
    """One of its models."""

    model: _MODEL | None = None
    # Only for the chat, and not for SQL and drafts.
    only_chat: bool = False


class TurningOff(_Details):
    """Whether the model on this computer goes too."""

    delete_model: bool = False


class AMove(_Details):
    """A move to another stack, and what someone accepted before it."""

    to: _NAME
    # The stack still has the tables of before, and they are replaced.
    replace: bool = False
    # Some SQL reads differently there, and is fixed afterwards.
    ignore_sql: bool = False

    @property
    def names_it(self) -> str:
        return self.to


class ARelease(_Details):
    """A phlo release to upgrade to, or none for the newest."""

    to: Annotated[str, StringConstraints(pattern=r"^[0-9][0-9A-Za-z.]{0,31}$")] | None = None

    @property
    def names_it(self) -> str:
        return self.to or "the newest"


class AnUpgrade(_Details):
    """An upgrade that was planned."""

    token: Annotated[str, StringConstraints(pattern=r"^[0-9a-f]{16}$")]
    # The phlo it leads to, for pages that say what goes on.
    to: Annotated[str, StringConstraints(pattern=r"^[0-9][0-9A-Za-z.+-]{0,63}$")] | None = None

    @property
    def names_it(self) -> str:
        return self.token


# As an environment variable is named; the command refuses those that steer programs.
_SECRET = Annotated[str, StringConstraints(pattern=r"^[A-Za-z_][A-Za-z0-9_]{0,127}$")]


class SecretNames(_Details):
    """Passwords that phlo made, to swap for new ones."""

    names: list[_SECRET] = Field(min_length=1, max_length=200)

    @property
    def names_it(self) -> str:
        return ", ".join(self.names)


class ASecret(_Details):
    """A key of one's own."""

    name: _SECRET

    @property
    def names_it(self) -> str:
        return self.name


class ASecretValue(ASecret):
    """A key of one's own, and what it is from now on."""

    value: Annotated[
        SecretStr,
        Field(
            min_length=1,
            max_length=20_000,
            title="Password or key",
            description="phlo keeps it with the project's secrets, under the name above.",
        ),
    ]


class AccessSql(_Details):
    """Statements that change who may do what, who wrote them, and why."""

    sql: str = Field(min_length=1, max_length=64 * 1024)
    by: str = Field(min_length=1, max_length=320)
    why: str | None = Field(default=None, max_length=4000)


class SettingChanges(_Details):
    """New settings, each written as ``phlo settings set`` takes it."""

    changes: list[
        Annotated[
            str,
            StringConstraints(
                pattern=r"^[a-z][A-Za-z0-9_.-]{0,127}=[^\x00-\x1f]*$", max_length=1000
            ),
        ]
    ] = Field(min_length=1, max_length=100)

    @property
    def names_it(self) -> str:
        return ", ".join(change.partition("=")[0] for change in self.changes)


class AgentLevels(_Details):
    """What agents may do, each written as ``phlo agents set`` takes it."""

    levels: list[
        Annotated[str, StringConstraints(pattern=r"^[a-z][a-z0-9_.]{0,127}=(?:auto|ask|never)$")]
    ] = Field(min_length=1, max_length=500)

    @property
    def names_it(self) -> str:
        return ", ".join(self.levels[:20])


class TablesToTidy(_Details):
    """Tables to tidy, and how old a version must be to go."""

    tables: list[_TABLE] = Field(min_length=1, max_length=500)
    keep_days: int = Field(ge=1, le=3650)

    @property
    def names_it(self) -> str:
        return ", ".join(self.tables)


class ARun(_Details):
    """A run: its id, or the start of it."""

    run: _NAME

    @property
    def names_it(self) -> str:
        return self.run


class ASubject(_Details):
    """An asset or a run to explain."""

    subject: _ASSET

    @property
    def names_it(self) -> str:
        return self.subject


class AnAsset(_Details):
    """An asset of the project."""

    asset: _ASSET

    @property
    def names_it(self) -> str:
        return self.asset


class ALoad(AnAsset):
    """An asset to build again, for one partition of it where it has any."""

    partition: _NAME | None = None


_DAY = Annotated[str, StringConstraints(pattern=r"^\d{4}-\d{2}-\d{2}$")]


class ManyLoads(_Details):
    """Tables to load, for each day of a range where they are kept by day."""

    tables: list[_ASSET] = Field(min_length=1, max_length=50)
    first_day: _DAY | None = None
    last_day: _DAY | None = None
    # Also everything that is built from them.
    onwards: bool = False

    @model_validator(mode="after")
    def _whole_range(self) -> Self:
        if (self.first_day is None) != (self.last_day is None):
            raise ValueError("A range has a first and a last day")
        if self.first_day and self.last_day and self.last_day < self.first_day:
            raise ValueError("The last day is before the first")
        return self

    @property
    def names_it(self) -> str:
        return ", ".join(self.tables)


class AFileText(_Details):
    """A new text for a file of the project, or none to delete it."""

    path: Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9_][^\x00-\x1f\\]{0,511}$")]
    # The digest of the text that it replaces, or "new" where there is no file yet.
    was: Annotated[str, StringConstraints(pattern=r"^(?:[0-9a-f]{64}|new)$")]
    # Not kept with the job, because a file can be long. Whoever asked keeps it.
    content: SecretStr | None = Field(default=None, max_length=128 * 1024)

    @property
    def names_it(self) -> str:
        return self.path


class AShellCommand(_Details):
    """A command, as someone types it in a terminal."""

    command: str = Field(min_length=1, max_length=4000, pattern=r"^[^\x00]*\S[^\x00]*$")

    @property
    def names_it(self) -> str:
        return "a command"


class AClient(_Details):
    """A program that connects to the lakehouse, as ``phlo connect`` names it."""

    client: _NAME

    @property
    def names_it(self) -> str:
        return self.client


class AModel(_Details):
    """A model as the project's files have it now."""

    model: _ASSET

    @property
    def names_it(self) -> str:
        return self.model


class AStoragePlace(_Details):
    """Something beside the tables that takes up space, as ``phlo storage show`` names it."""

    place: Annotated[
        str, StringConstraints(pattern=r"^[a-z]+(?:-[a-z]+)*:[A-Za-z0-9][A-Za-z0-9_.-]{0,254}$")
    ]

    @property
    def names_it(self) -> str:
        return self.place


class AReviewedPlan(_Details):
    """The plan for sign-in that someone read, by the token that was printed with it."""

    token: Annotated[str, StringConstraints(pattern=r"^[0-9a-f]{64}$")]


@dataclass(frozen=True, slots=True)
class Command:
    """What to run after ``phlo``. A secret goes in on standard input, never as an argument."""

    arguments: list[str]
    secret_input: str | None = None


@dataclass(frozen=True, slots=True)
class HostJobKind:
    """One entry of the list."""

    name: str
    title: str
    details: type[_Details]
    command: Callable[[Any], Command]
    # Changes the services or the project's files, so nothing else runs beside it.
    alone: bool = True
    # Only reads, and only for someone who has the page open: the newest answer is kept.
    looks: bool = False
    # Made to be read by a person, so what it prints is the answer. It gives no ``--json``.
    prints: bool = False
    # Hands out a shell or a password, so only while nobody at another computer can ask.
    only_here: bool = False
    # What it prints is a password, so it is deleted soon after.
    private: bool = False
    # Why a page may not have this done, or None when it may.
    refuses: Callable[[Path, Any], str | None] | None = None
    # Someone may stop it half way: it puts right what it began.
    stops: bool = False
    # Only answers a question for the page that asked, so no other page mentions it.
    tells: bool = False
    # Has a route of its own, which checks more than whether an administrator asks.
    own_route: bool = False


# Some take minutes to answer, and a page is not in a hurry.
_READY_WITHIN = "180"


def _chosen(details: Services) -> list[str]:
    return [word for name in details.services for word in ("--service", name)]


def _start(details: Services) -> Command:
    return Command(
        ["services", "start", *_chosen(details), "--ready-timeout", _READY_WITHIN, "--json"]
    )


def _restore(details: ARestore) -> Command:
    keep = ["--keep-current"] if details.keep_current else []
    return Command(["restore", details.backup, "--confirm", details.backup, *keep, "--json"])


def _restore_table(details: ARestoredTable) -> Command:
    other = ["--as", details.as_name] if details.as_name else []
    keep = ["--keep-current"] if details.keep_current else []
    chosen = ["--table", details.table, *other, "--confirm", details.backup]
    return Command(["restore", details.backup, *chosen, *keep, "--json"])


def _bucket(details: ABucket) -> Command:
    chosen = ["--endpoint", details.endpoint, "--bucket", details.bucket]
    if details.region:
        chosen += ["--region", details.region]
    if details.lock_days:
        chosen += ["--lock-days", str(details.lock_days)]
    keys = (details.access_key, details.secret_key)
    return Command(
        ["backup", "remote", "on", *chosen, "--stdin", "--json"],
        secret_input="\n".join(key.get_secret_value() for key in keys),
    )


def _files_to(kind: str) -> Callable[[AnR2Bucket], Command]:
    """Move the tables' files to a bucket of this ``kind``."""

    def command(details: AnR2Bucket) -> Command:
        chosen = ["--address", details.address]
        for name in ("region", "endpoint", "folder"):
            if value := getattr(details, name, None):
                chosen += [f"--{name}", value]
        keys = (details.access_key, details.secret_key)
        return Command(
            ["storage", "use", kind, *chosen, "--stdin", "--yes", "--json"],
            secret_input="\n".join(key.get_secret_value() for key in keys),
        )

    return command


def _to_catalogue_service(details: ACatalogueDatabase) -> Command:
    chosen = [
        *(["--database", details.database] if details.database else []),
        *([] if details.share_keys else ["--keep-keys"]),
    ]
    return Command(
        ["storage", "use", details.service, *chosen, "--stdin", "--yes", "--json"],
        secret_input=details.token.get_secret_value(),
    )


def _with_company(first: list[str], details: CompanyKey, *rest: str) -> Command:
    key = details.key.get_secret_value() if details.key else None
    return Command(
        ["assistant", *first, details.company, *rest, *(["--stdin"] if key else []), "--json"],
        secret_input=key,
    )


def _company_answers(details: CompanyModel) -> Command:
    model = ["--model", details.model] if details.model else []
    return _with_company(["chat" if details.only_chat else "use"], details, *model)


def _model_here(details: AModelHere) -> Command:
    model = ["--model", details.model] if details.model else []
    return Command(["assistant", "use", "here", *model, "--yes", "--json"])


def _move(details: AMove) -> Command:
    accepted = [
        *(["--replace"] if details.replace else []),
        *(["--ignore-sql"] if details.ignore_sql else []),
    ]
    return Command(["migrate", "stack", details.to, *accepted, "--yes", "--json"])


def _access(details: AccessSql) -> Command:
    why = [f"--why={details.why}"] if details.why else []
    # Not an argument, because it can be long and start with a dash.
    return Command(
        ["authz", "sql", "--stdin", f"--by={details.by}", *why, "--json"],
        secret_input=details.sql,
    )


def _first_command(details: ATool) -> Command:
    """What the tool itself says to run once it is in, such as ``phlo catalog sync``."""
    # Only this kind looks at the project's packages, which takes a while.
    from phlo.cli.commands.services.tool_use import cards_of

    for card in cards_of([details.name]).values():
        if card.first_command:
            return Command(shlex.split(card.first_command)[1:])
    raise UnknownHostJob(f"{details.name} needs no command before it is of use.")


def _tidy(details: TablesToTidy) -> Command:
    keep = ["--keep-days", str(details.keep_days)]
    return Command(["storage", "tidy", *details.tables, *keep, "--json"])


def _build_again(details: ALoad) -> Command:
    partition = ["--partition", details.partition] if details.partition else []
    return Command(["run", details.asset, *partition])


def _load_many(details: ManyLoads) -> Command:
    chosen = ",".join(f"{table}+" if details.onwards else table for table in details.tables)
    if details.first_day is None or details.last_day is None:
        return Command(["run", "--select", chosen])
    days = ["--start-date", details.first_day, "--end-date", details.last_day]
    return Command(["backfill", "--select", chosen, *days])


def _write_file(details: AFileText) -> Command:
    content = details.content.get_secret_value() if details.content else None
    # After the options, so that no path can become one.
    return Command(
        [
            *("approved", "write", "--was", details.was, "--json"),
            *(["--delete"] if content is None else []),
            *("--", details.path),
        ],
        secret_input=content,
    )


# Where the plan for sign-in waits in the project to be read and applied.
_SIGN_IN_PLAN = "upgrade-plan.json"

KINDS: dict[str, HostJobKind] = {
    kind.name: kind
    for kind in (
        HostJobKind(
            name="services.restart",
            title="Restart services",
            details=Services,
            command=lambda details: Command(["services", "restart", *_chosen(details), "--json"]),
        ),
        HostJobKind(
            name="services.stop",
            title="Stop services",
            details=Services,
            command=lambda details: Command(["services", "stop", *_chosen(details), "--json"]),
            refuses=lambda root, details: pages.why_not_stop(root, details.services),
        ),
        HostJobKind(
            name="services.start.chosen",
            title="Start services",
            details=Services,
            command=_start,
        ),
        HostJobKind(
            name="alerts.on",
            title="Turn alerts on",
            details=AnAlertPlace,
            command=lambda details: Command(
                ["alerts", "on", "--place", details.place, "--stdin", "--json"],
                secret_input=details.values.get_secret_value() if details.values else "{}",
            ),
        ),
        HostJobKind(
            name="alerts.look",
            title="Look at where alerts can go",
            details=Nothing,
            command=lambda _details: Command(["alerts", "places", "--json"]),
            alone=False,
            looks=True,
        ),
        HostJobKind(
            name="alerts.off",
            title="Turn alerts off",
            details=Nothing,
            command=lambda _details: Command(["alerts", "off", "--json"]),
        ),
        HostJobKind(
            name="alerts.address.off",
            title="Stop sending alerts to the address",
            details=Nothing,
            command=lambda _details: Command(["alerts", "off", "--address", "--json"]),
        ),
        HostJobKind(
            name="alerts.observatory.on",
            title="Show alerts in Observatory",
            details=Nothing,
            command=lambda _details: Command(["alerts", "on", "--observatory", "--json"]),
        ),
        HostJobKind(
            name="alerts.observatory.off",
            title="Stop showing alerts in Observatory",
            details=Nothing,
            command=lambda _details: Command(["alerts", "off", "--observatory", "--json"]),
        ),
        HostJobKind(
            name="alerts.test",
            title="Send a test alert",
            details=Nothing,
            command=lambda _details: Command(["alerts", "test", "--json"]),
            alone=False,
        ),
        HostJobKind(
            name="changes.try",
            title="Try a change on a copy",
            details=AChange,
            command=lambda details: Command(["try", "run", "--change", details.change, "--json"]),
            alone=False,
            own_route=True,
        ),
        HostJobKind(
            name="changes.live",
            title="Put a change live",
            details=AChange,
            command=lambda details: Command(["change", "live", details.change, "--yes", "--json"]),
            own_route=True,
        ),
        HostJobKind(
            name="changes.undo",
            title="Undo a change",
            details=AnUndo,
            command=lambda details: Command(
                [
                    *("change", "undo", details.change, "--yes", "--json"),
                    *(["--model", details.model] if details.model else []),
                ]
            ),
            own_route=True,
        ),
        HostJobKind(
            name="tries.discard",
            title="Delete a try's copy",
            details=ATryName,
            command=lambda details: Command(["try", "discard", details.name, "--yes", "--json"]),
            alone=False,
            own_route=True,
        ),
        HostJobKind(
            name="backups.look",
            title="Look at the backups",
            details=Nothing,
            command=lambda _details: Command(["backup", "status", "--json"]),
            alone=False,
            looks=True,
        ),
        HostJobKind(
            name="backups.create",
            title="Back up the lakehouse",
            details=Nothing,
            command=lambda _details: Command(["backup", "create", "--json"]),
            stops=True,
        ),
        HostJobKind(
            name="backups.run",
            title="Make the scheduled backup",
            details=Nothing,
            command=lambda _details: Command(["backup", "run", "--json"]),
            stops=True,
        ),
        HostJobKind(
            name="backups.check",
            title="Check a backup",
            details=ABackup,
            command=lambda details: Command(["backup", "verify", details.backup, "--json"]),
            alone=False,
            stops=True,
        ),
        HostJobKind(
            name="backups.restore",
            title="Go back to a backup",
            details=ARestore,
            command=_restore,
        ),
        HostJobKind(
            name="backups.table",
            title="Get one table from a backup",
            details=ARestoredTable,
            command=_restore_table,
        ),
        HostJobKind(
            name="backups.schedule.on",
            title="Back up on a schedule",
            details=ABackupSchedule,
            command=lambda details: Command(
                [
                    *("backup", "schedule", "enable", "--cron", details.cron),
                    *("--keep-days", str(details.keep_days), "--json"),
                ]
            ),
        ),
        HostJobKind(
            name="backups.schedule.off",
            title="Stop backing up on a schedule",
            details=Nothing,
            command=lambda _details: Command(["backup", "schedule", "disable", "--json"]),
        ),
        HostJobKind(
            name="backups.remote.on",
            title="Send backups to a bucket",
            details=ABucket,
            command=_bucket,
        ),
        HostJobKind(
            name="backups.remote.off",
            title="Keep backups here only",
            details=Nothing,
            command=lambda _details: Command(["backup", "remote", "off", "--json"]),
        ),
        HostJobKind(
            name="tools.look",
            title="Look at the tools",
            details=Nothing,
            command=lambda _details: Command(["services", "tools", "--json"]),
            alone=False,
            looks=True,
        ),
        HostJobKind(
            name="tools.add.look",
            title="Look at what adding a tool changes",
            details=ATool,
            command=lambda details: Command(["services", "add", details.name, "--check", "--json"]),
            alone=False,
            looks=True,
        ),
        HostJobKind(
            name="tools.remove.look",
            title="Look at what removing a tool changes",
            details=ATool,
            command=lambda details: Command(
                ["services", "remove", details.name, "--check", "--json"]
            ),
            alone=False,
            looks=True,
        ),
        HostJobKind(
            name="tools.add",
            title="Add a tool",
            details=ATool,
            command=lambda details: Command(["services", "add", details.name, "--json"]),
        ),
        HostJobKind(
            name="tools.remove",
            title="Remove a tool",
            details=ATool,
            command=lambda details: Command(
                ["services", "remove", details.name, "--yes", "--json"]
            ),
        ),
        HostJobKind(
            name="tools.first",
            title="Make a tool ready to use",
            details=ATool,
            command=_first_command,
            prints=True,
        ),
        HostJobKind(
            name="storage.look",
            title="Look at what takes up space",
            details=Nothing,
            command=lambda _details: Command(["storage", "show", "--json"]),
            alone=False,
            looks=True,
        ),
        HostJobKind(
            name="storage.tidy",
            title="Tidy tables",
            details=TablesToTidy,
            # It deletes files that a backup may be copying.
            command=_tidy,
        ),
        HostJobKind(
            name="storage.tidy.all",
            title="Tidy every table",
            details=Nothing,
            command=lambda _details: Command(["storage", "tidy", "--all", "--json"]),
        ),
        HostJobKind(
            name="retention.run",
            title="Delete old data",
            details=Nothing,
            command=lambda _details: Command(["retention", "run", "--json"]),
        ),
        HostJobKind(
            name="storage.use.r2",
            title="Keep the tables' files in Cloudflare R2",
            details=AnR2Bucket,
            command=_files_to("r2"),
        ),
        HostJobKind(
            name="storage.use.s3",
            title="Keep the tables' files in a bucket",
            details=AnS3Bucket,
            command=_files_to("s3"),
        ),
        HostJobKind(
            name="storage.use.here",
            title="Keep the tables' files in the project",
            details=Nothing,
            command=lambda _details: Command(["storage", "use", "here", "--yes", "--json"]),
        ),
        HostJobKind(
            name="storage.use.catalogue",
            title="Keep the lakehouse's catalogue at a service",
            details=ACatalogueDatabase,
            command=_to_catalogue_service,
        ),
        HostJobKind(
            name="storage.use.catalogue.back",
            title="Bring the lakehouse's catalogue back into the project",
            details=ACatalogueService,
            command=lambda details: Command(
                ["storage", "use", details.service, "--back", "--yes", "--json"]
            ),
        ),
        HostJobKind(
            name="moves.look",
            title="Look at the stacks",
            details=Nothing,
            command=lambda _details: Command(["migrate", "stacks", "--json"]),
            alone=False,
            looks=True,
        ),
        HostJobKind(
            name="moves.go",
            title="Move to another stack",
            details=AMove,
            command=_move,
        ),
        HostJobKind(
            name="moves.undo",
            title="Go back to the stack before",
            details=Nothing,
            command=lambda _details: Command(["migrate", "stack", "--undo", "--yes", "--json"]),
        ),
        HostJobKind(
            name="secrets.look",
            title="Look at the passwords and keys",
            details=Nothing,
            command=lambda _details: Command(["secrets", "list", "--details", "--json"]),
            alone=False,
            looks=True,
        ),
        HostJobKind(
            name="secrets.swap",
            title="Swap passwords for new ones",
            details=SecretNames,
            command=lambda details: Command(
                ["secrets", "rotate", *details.names, "--yes", "--json"]
            ),
        ),
        HostJobKind(
            name="secrets.swap.undo",
            title="Put the old passwords back",
            details=Nothing,
            command=lambda _details: Command(["secrets", "rotate", "--rollback", "--json"]),
        ),
        HostJobKind(
            name="secrets.set",
            title="Save a key",
            details=ASecretValue,
            command=lambda details: Command(
                ["secrets", "set", details.name, "--stdin", "--apply", "--json"],
                secret_input=details.value.get_secret_value(),
            ),
        ),
        HostJobKind(
            name="secrets.remove",
            title="Remove a key",
            details=ASecret,
            command=lambda details: Command(
                ["secrets", "unset", details.name, "--yes", "--apply", "--json"]
            ),
        ),
        HostJobKind(
            name="secrets.encrypt",
            title="Encrypt the passwords",
            details=Nothing,
            command=lambda _details: Command(["secrets", "encrypt", "--json"]),
        ),
        HostJobKind(
            name="settings.look",
            title="Look at the settings",
            details=Nothing,
            command=lambda _details: Command(["settings", "list", "--json"]),
            alone=False,
            looks=True,
        ),
        HostJobKind(
            name="settings.set.look",
            title="Look at what new settings change",
            details=SettingChanges,
            command=lambda details: Command(
                ["settings", "set", *details.changes, "--check", "--json"]
            ),
            alone=False,
            looks=True,
        ),
        HostJobKind(
            name="settings.set",
            title="Change settings",
            details=SettingChanges,
            command=lambda details: Command(["settings", "set", *details.changes, "--json"]),
        ),
        HostJobKind(
            name="agents.set",
            title="Change what agents may do",
            details=AgentLevels,
            command=lambda details: Command(["agents", "set", *details.levels, "--json"]),
            # The API knows which actions there are, and which of them always wait for a person.
            own_route=True,
        ),
        HostJobKind(
            name="assistant.look",
            title="Look at who can help in Observatory",
            details=Nothing,
            command=lambda _details: Command(["assistant", "show", "--json"]),
            alone=False,
            looks=True,
        ),
        HostJobKind(
            name="assistant.models",
            title="Try a key for a language model",
            details=CompanyKey,
            command=lambda details: _with_company(["models"], details),
            alone=False,
            tells=True,
        ),
        HostJobKind(
            name="assistant.use.here",
            title="Set up a language model on this computer",
            details=AModelHere,
            command=_model_here,
        ),
        HostJobKind(
            name="assistant.use.company",
            title="Use a company's language model",
            details=CompanyModel,
            command=_company_answers,
        ),
        HostJobKind(
            name="assistant.chat.none",
            title="Have no chat",
            details=Nothing,
            command=lambda _details: Command(["assistant", "chat", "none", "--json"]),
        ),
        HostJobKind(
            name="assistant.off",
            title="Turn Flo off",
            details=TurningOff,
            command=lambda details: Command(
                [
                    "assistant",
                    "off",
                    *(["--delete-model"] if details.delete_model else []),
                    "--json",
                ]
            ),
        ),
        HostJobKind(
            name="access.change",
            title="Change who may do what",
            details=AccessSql,
            command=_access,
            own_route=True,
        ),
        HostJobKind(
            name="upgrades.look",
            title="Look at the upgrades",
            details=Nothing,
            command=lambda _details: Command(["upgrade", "status", "--json"]),
            alone=False,
            looks=True,
        ),
        HostJobKind(
            name="upkeep.set",
            title="Change when phlo does its own jobs",
            details=AnUpkeepTime,
            command=lambda details: Command(
                ["upkeep", "set", details.job]
                + (["--at", details.cron] if details.cron else ["--off"])
                + ["--json"]
            ),
        ),
        HostJobKind(
            name="upkeep.watch",
            title="Change what phlo does about problems",
            details=AnUpkeepWatch,
            command=_watch,
        ),
        HostJobKind(
            name="upgrades.check",
            title="Look for a phlo update",
            details=Nothing,
            command=lambda _details: Command(["upgrade", "check", "--json"]),
            alone=False,
            tells=True,
        ),
        HostJobKind(
            name="upgrades.plan",
            title="Look for a newer phlo",
            details=ARelease,
            command=lambda details: Command(
                ["upgrade", "plan", *(["--to", details.to] if details.to else []), "--json"]
            ),
            stops=True,
            tells=True,
        ),
        HostJobKind(
            name="upgrades.apply",
            title="Upgrade phlo",
            details=AnUpgrade,
            command=lambda details: Command(["upgrade", "apply", details.token, "--json"]),
            stops=True,
        ),
        HostJobKind(
            name="upgrades.rollback",
            title="Go back to the phlo before",
            details=AnUpgrade,
            command=lambda details: Command(
                ["upgrade", "rollback", details.token, "--confirm", details.token, "--json"]
            ),
        ),
        HostJobKind(
            name="runs.log",
            title="Show what a run said",
            details=ARun,
            command=lambda details: Command(["logs", "--run", details.run, "--no-color"]),
            alone=False,
            prints=True,
            stops=True,
            tells=True,
        ),
        HostJobKind(
            name="runs.diff",
            title="Compare a run with the last good one",
            details=ARun,
            command=lambda details: Command(["logs", "--run", details.run, "--diff", "--no-color"]),
            alone=False,
            prints=True,
            stops=True,
            tells=True,
        ),
        HostJobKind(
            name="runs.debug",
            title="Show everything a run said",
            details=ARun,
            command=lambda details: Command(
                ["logs", "--run", details.run, "--verbose", "--no-color"]
            ),
            alone=False,
            prints=True,
            stops=True,
            tells=True,
        ),
        HostJobKind(
            name="runs.again",
            title="Build an asset again",
            details=ALoad,
            command=_build_again,
            alone=False,
            prints=True,
            stops=True,
        ),
        HostJobKind(
            name="runs.many",
            title="Load tables",
            details=ManyLoads,
            command=_load_many,
            alone=False,
            prints=True,
            stops=True,
        ),
        HostJobKind(
            name="files.write",
            title="Change a file of the project",
            details=AFileText,
            command=_write_file,
            only_here=True,
            own_route=True,
        ),
        HostJobKind(
            name="commands.run",
            title="Run a command",
            details=AShellCommand,
            command=lambda details: Command(["approved", "run"], secret_input=details.command),
            prints=True,
            only_here=True,
            own_route=True,
            stops=True,
        ),
        HostJobKind(
            name="tries.show",
            title="Show a try again",
            details=ATryName,
            command=lambda details: Command(["try", "inspect", details.name]),
            alone=False,
            prints=True,
            tells=True,
        ),
        HostJobKind(
            name="runs.why",
            title="Say why something failed",
            details=ASubject,
            command=lambda details: Command(["why", details.subject, "--no-color"]),
            alone=False,
            prints=True,
            stops=True,
            tells=True,
        ),
        HostJobKind(
            name="changes.show",
            title="Show a change",
            details=AChange,
            command=lambda details: Command(["change", "show", details.change]),
            alone=False,
            prints=True,
            tells=True,
        ),
        HostJobKind(
            name="models.try",
            title="Try a model on a copy",
            details=AModel,
            command=lambda details: Command(["try", "run", details.model]),
            alone=False,
            prints=True,
        ),
        HostJobKind(
            name="exports.deliver",
            title="Send an exported file again",
            details=AnAsset,
            command=lambda details: Command(["exports", "deliver", details.asset]),
            prints=True,
        ),
        HostJobKind(
            name="storage.clear",
            title="Delete what nothing uses",
            details=AStoragePlace,
            command=lambda details: Command(["storage", "clear", details.place, "--yes"]),
            prints=True,
        ),
        HostJobKind(
            name="secrets.show",
            title="Show a password",
            details=ASecret,
            command=lambda details: Command(["secrets", "get", details.name]),
            alone=False,
            prints=True,
            only_here=True,
            private=True,
            tells=True,
        ),
        HostJobKind(
            name="connect.show",
            title="Show how to connect, with passwords",
            details=AClient,
            command=lambda details: Command(["connect", details.client, "--show-secrets"]),
            alone=False,
            prints=True,
            only_here=True,
            private=True,
            tells=True,
        ),
        HostJobKind(
            name="terminal.on",
            title="Turn on terminals",
            details=Nothing,
            command=lambda _details: Command(["settings", "set", "terminal.enabled=true"]),
            prints=True,
            only_here=True,
        ),
        HostJobKind(
            name="secrets.vaults",
            title="Say how to use a vault",
            details=Nothing,
            command=lambda _details: Command(["secrets", "use", "--help"]),
            alone=False,
            prints=True,
            tells=True,
        ),
        HostJobKind(
            name="services.ports",
            title="Show the ports",
            details=Nothing,
            command=lambda _details: Command(["services", "ports"]),
            alone=False,
            prints=True,
            tells=True,
        ),
        HostJobKind(
            name="packages.search",
            title="Look for packages",
            details=AWord,
            command=lambda details: Command(["packages", "search", details.word]),
            alone=False,
            prints=True,
            tells=True,
        ),
        HostJobKind(
            name="packages.add.look",
            title="Look at what installing packages changes",
            details=NewPackages,
            command=lambda details: Command(
                ["packages", "install", *details.packages, "--check", "--json"]
            ),
            alone=False,
            looks=True,
        ),
        HostJobKind(
            name="packages.add",
            title="Install Python packages",
            details=NewPackages,
            command=lambda details: Command(
                ["packages", "install", *details.packages, "--restart", "--json"]
            ),
            # Their code runs with all that the project may do, as a command would.
            only_here=True,
        ),
        HostJobKind(
            name="sign_in.plan",
            title="Plan sign-in",
            details=Nothing,
            command=lambda _details: Command(
                ["services", "upgrade", "--auth", "--output", _SIGN_IN_PLAN]
            ),
            prints=True,
            tells=True,
        ),
        HostJobKind(
            name="sign_in.apply",
            title="Add sign-in",
            details=AReviewedPlan,
            command=lambda details: Command(
                [
                    *("services", "upgrade", "--auth"),
                    *("--apply", _SIGN_IN_PLAN, "--confirm", details.token),
                ]
            ),
            prints=True,
        ),
        HostJobKind(
            name="services.start",
            title="Start the lakehouse",
            details=Nothing,
            command=lambda _details: Command(["services", "start"]),
            prints=True,
        ),
        HostJobKind(
            name="upgrades.packages",
            title="Upgrade phlo",
            details=AnUpgrade,
            command=lambda details: Command(["upgrade", "packages", details.token, "--json"]),
            stops=True,
        ),
    )
}


def kind_of(name: str) -> HostJobKind:
    """The entry with this name."""
    try:
        return KINDS[name]
    except KeyError:
        raise UnknownHostJob(f"phlo does not run {name!r} for a page.") from None


def checked(name: str, details: dict[str, Any]) -> tuple[HostJobKind, _Details]:
    """The entry with this name and its details, once they fit."""
    kind = kind_of(name)
    try:
        return kind, kind.details.model_validate(details)
    except ValueError as exc:
        raise UnknownHostJob(f"{kind.title}: {_said(exc)}") from None


def _said(exc: ValueError) -> str:
    errors = getattr(exc, "errors", None)
    if not callable(errors):
        return str(exc)
    # Without the value, which may be a password.
    return "; ".join(
        f"{'.'.join(str(part) for part in error['loc'])}: {error['msg']}" for error in errors()[:3]
    )


def shown(details: _Details) -> dict[str, Any]:
    """The details as they may be kept and shown: a secret says only that it was there."""
    return {
        name: None if isinstance(getattr(details, name), SecretStr) else value
        for name, value in details.model_dump(mode="json").items()
    }


def written(details: _Details) -> dict[str, Any]:
    """The details with their secrets, for the request that the host deletes on reading."""
    return {
        name: value.get_secret_value()
        if isinstance(value := getattr(details, name), SecretStr)
        else dumped
        for name, dumped in details.model_dump(mode="json").items()
    }
