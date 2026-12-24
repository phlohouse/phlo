"""A page's request goes to the host, runs once as the listed command, and is answered."""

from __future__ import annotations

import json
import os
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import uuid4

import pytest
from pydantic import SecretStr

from phlo.hostjobs import helper as helper_module
from phlo.hostjobs import kinds, store
from phlo.hostjobs.helper import Helper
from phlo.process_lock import lock_file, lock_is_free


class _Password(kinds._Details):
    password: SecretStr


@pytest.fixture
def root(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A project whose ``phlo`` is a small script that says what it was given."""
    (tmp_path / ".phlo").mkdir()
    package = tmp_path / "fake" / "phlo"
    package.mkdir(parents=True)
    (package / "__init__.py").touch()
    (package / "__main__.py").write_text(
        "import json, os, pathlib, sys, time\n"
        "words, given = sys.argv[1:], sys.stdin.read()\n"
        "print('working on it', file=sys.stderr, flush=True)\n"
        "if 'hinted' in words: print('Warning: Trino is slow.', file=sys.stderr, flush=True)\n"
        "started = time.time()\n"
        "if 'slow' in words: time.sleep(0.6)\n"
        "failed = 'broken' in words\n"
        "data = {'words': words, 'given': given, 'job': os.environ['UNDER_PHLO_HOST_JOB'],\n"
        "        'started': started, 'ended': time.time()}\n"
        "if 'refused' in words:\n"
        "    answer = {'data': None, 'errors': ['It is refused.'], 'warnings': ['Trying...']}\n"
        "    sys.exit(json.dumps(answer))\n"
        "print('Something said first')\n"
        "answer = {'data': data, 'errors': ['It is broken.'] if failed else [],\n"
        "          'warnings': ['Dagster is slow.'] if 'warned' in words else []}\n"
        "print(json.dumps(answer, indent=2))\n"
        "sys.exit(failed)\n"
    )
    monkeypatch.setenv("PYTHONPATH", str(tmp_path / "fake"))
    monkeypatch.setattr(helper_module, "_LOOK_EVERY", 0.02)
    monkeypatch.setitem(
        kinds.KINDS,
        "say",
        kinds.HostJobKind(
            name="say",
            title="Say",
            details=kinds.Services,
            command=lambda details: kinds.Command(["say", *details.services]),
            alone=False,
        ),
    )
    monkeypatch.setitem(
        kinds.KINDS,
        "secret",
        kinds.HostJobKind(
            name="secret",
            title="Secret",
            details=_Password,
            command=lambda details: kinds.Command(
                ["secret"], secret_input=details.password.get_secret_value()
            ),
        ),
    )
    return tmp_path


def _work(root: Path) -> None:
    """Let a helper take what is waiting and finish it."""
    helper = Helper(root)
    helper._close_left_open()
    until = time.monotonic() + 20
    while time.monotonic() < until:
        helper._finish()
        helper._take()
        if not helper._running and not list(store.requests(root)):
            return
        time.sleep(0.02)
    raise AssertionError("The helper did not finish.")


def _done(root: Path, job: store.Job) -> store.Job:
    found = store.find(root, job.id)
    assert found is not None
    return found


def test_a_request_runs_the_listed_command_and_is_answered(root: Path) -> None:
    asked = store.ask(root, "services.restart", {"services": ["trino", "dagster"]}, "dana")
    assert _done(root, asked).state == "waiting"

    _work(root)

    job = _done(root, asked)
    assert (job.state, job.asked_by, job.said) == ("done", "dana", None)
    assert job.result["words"] == (
        ["services", "restart", "--service", "trino", "--service", "dagster", "--json"]
    )
    assert job.result["job"] == job.id
    assert store.lines(root, job.id) == ["working on it"]
    assert not list(store.requests(root))


def test_a_command_that_fails_says_why(root: Path) -> None:
    asked = store.ask(root, "say", {"services": ["broken"]}, "dana")
    _work(root)
    job = _done(root, asked)
    assert (job.state, job.said) == ("failed", "It is broken.")


def test_a_command_that_is_done_with_a_warning_passes_it_on(root: Path) -> None:
    warned = store.ask(root, "say", {"services": ["warned"]}, "sam")
    fine = store.ask(root, "say", {"services": ["fine"]}, "sam")
    _work(root)

    assert (_done(root, warned).state, _done(root, warned).said) == ("done", "Dagster is slow.")
    assert _done(root, fine).said is None


def test_a_warning_a_command_only_said_is_passed_on_too(root: Path) -> None:
    asked = store.ask(root, "say", {"services": ["hinted"]}, "sam")
    _work(root)
    assert _done(root, asked).said == "Trino is slow."


@pytest.mark.parametrize(
    ("kind", "words"),
    [
        ("tools.add", ["services", "add", "superset", "--json"]),
        ("tools.add.look", ["services", "add", "superset", "--check", "--json"]),
        ("tools.remove", ["services", "remove", "superset", "--yes", "--json"]),
        ("tools.remove.look", ["services", "remove", "superset", "--check", "--json"]),
    ],
)
def test_a_tool_is_named_and_only_looked_at_with_a_check(kind: str, words: list[str]) -> None:
    entry = kinds.KINDS[kind]
    assert entry.command(entry.details(name="superset")).arguments == words
    assert entry.looks is ("--check" in words)
    with pytest.raises(ValueError):
        entry.details(name="--yes")


def test_tables_to_tidy_are_named_and_never_an_option() -> None:
    entry = kinds.KINDS["storage.tidy"]
    details = entry.details(tables=["raw.orders", "gold.sales by day"], keep_days=30)
    assert entry.command(details).arguments == (
        ["storage", "tidy", "raw.orders", "gold.sales by day", "--keep-days", "30", "--json"]
    )
    # A backup may be copying the files that tidying deletes.
    assert entry.alone
    for refused in ({"tables": ["--local"]}, {"tables": []}, {"keep_days": 0}):
        with pytest.raises(ValueError):
            entry.details(**{"tables": ["raw.orders"], "keep_days": 7, **refused})


@pytest.mark.parametrize(
    ("details", "words"),
    [
        ({"to": "pond"}, ["pond"]),
        (
            {"to": "lake", "replace": True, "ignore_sql": True},
            ["lake", "--replace", "--ignore-sql"],
        ),
    ],
)
def test_a_move_passes_on_what_was_accepted(details: dict, words: list[str]) -> None:
    entry = kinds.KINDS["moves.go"]
    command = entry.command(entry.details(**details)).arguments
    assert command == ["migrate", "stack", *words, "--yes", "--json"]


def test_an_answer_among_the_lines_is_taken_out_of_them(root: Path) -> None:
    asked = store.ask(root, "say", {"services": ["refused"]}, "dana")
    _work(root)
    job = _done(root, asked)
    assert (job.state, job.said) == ("failed", "It is refused.")
    assert store.lines(root, job.id) == ["working on it", "Trying..."]


def test_a_secret_reaches_the_command_and_is_kept_nowhere(root: Path) -> None:
    asked = store.ask(root, "secret", {"password": "hunter2"}, "dana")
    assert asked.details == {"password": None}
    waiting = store.find(root, asked.id)
    assert waiting is not None and waiting.details == {"password": None}

    helper = Helper(root)
    helper._take()

    # Only the command, whose answer it is here, still knows it.
    kept = [path for path in (root / ".phlo").rglob("*") if path.is_file()]
    assert kept
    assert not any("hunter2" in path.read_text() for path in kept if path.suffix != ".answer")
    while helper._running:
        helper._finish()
    assert _done(root, asked).state == "done"


@pytest.mark.parametrize(
    ("kind", "details"),
    [
        ("shell", {"services": ["trino"]}),
        ("services.restart", {"services": []}),
        ("services.restart", {"services": ["--volumes"]}),
        ("services.restart", {"services": ["trino"], "volumes": True}),
        ("secret", {"password": ["hunter2"]}),
    ],
)
def test_only_what_is_on_the_list_runs(root: Path, kind: str, details: dict) -> None:
    with pytest.raises(kinds.UnknownHostJob) as said:
        store.ask(root, kind, details, "dana")
    assert "hunter2" not in str(said.value)

    # The same, written past the API's check: the host checks for itself.
    job_id = uuid4().hex
    request = {"id": job_id, "kind": kind, "details": details, "asked_by": "x"}
    store.write_private(
        root / store.REQUESTS / f"{job_id}.json",
        json.dumps({**request, "asked_at": datetime.now(UTC).isoformat()}),
    )
    _work(root)
    job = store.find(root, job_id)
    assert job is not None and job.state == "refused"
    assert "hunter2" not in job.model_dump_json()


@pytest.mark.skipif(os.name == "nt", reason="needs symbolic links")
def test_a_request_that_is_a_link_is_thrown_away_unread(root: Path) -> None:
    elsewhere = root / "elsewhere.json"
    job_id = uuid4().hex
    elsewhere.write_text(
        json.dumps(
            {
                "id": job_id,
                "kind": "say",
                "details": {"services": ["hello"]},
                "asked_by": "x",
                "asked_at": datetime.now(UTC).isoformat(),
            }
        )
    )
    folder = root / store.REQUESTS
    folder.mkdir(parents=True)
    (folder / f"{job_id}.json").symlink_to(elsewhere)
    _work(root)
    assert store.find(root, job_id) is None
    assert elsewhere.exists()


@pytest.mark.skipif(os.name == "nt", reason="needs symbolic links")
@pytest.mark.parametrize("part", [store.REQUESTS, store.REQUESTS.parent])
def test_a_link_in_place_of_the_folder_of_requests_leads_nowhere(root: Path, part: Path) -> None:
    keep = root / "host-jobs"
    keep.mkdir()
    (keep / "settings.json").write_text("{}")
    link = root / part
    link.parent.mkdir(parents=True, exist_ok=True)
    link.symlink_to(keep if part == store.REQUESTS else root, target_is_directory=True)
    assert list((root / store.REQUESTS).glob("*.json"))
    assert not list(store.requests(root))
    store.discard(root, "settings.json")
    assert (keep / "settings.json").exists()


def test_a_change_to_the_services_runs_alone_and_in_turn(root: Path) -> None:
    order = [
        store.ask(root, "say", {"services": ["slow", "one"]}, "dana"),
        store.ask(root, "say", {"services": ["slow", "two"]}, "dana"),
        store.ask(root, "services.restart", {"services": ["slow"]}, "dana"),
        store.ask(root, "say", {"services": ["three"]}, "dana"),
    ]
    _work(root)
    one, two, alone, three = (_done(root, job).result for job in order)
    assert two["started"] < one["ended"]  # side by side
    assert alone["started"] >= max(one["ended"], two["ended"])
    assert three["started"] >= alone["ended"]


def test_a_job_that_was_cut_off_says_so(root: Path) -> None:
    job = store.ask(root, "say", {"services": ["hello"]}, "dana")
    (root / store.REQUESTS / f"{job.id}.json").unlink()
    job.state = "running"
    store.keep(root, job)
    _work(root)
    found = _done(root, job)
    assert found.state == "interrupted"
    assert found.said and "stopped before" in found.said


def test_old_records_go(root: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(helper_module, "_KEPT_JOBS", 2)
    jobs = [store.ask(root, "say", {"services": [f"n{number}"]}, "dana") for number in range(4)]
    _work(root)
    assert all(store.lines(root, job.id) for job in jobs)
    Helper(root)._close_left_open()
    assert len(store.recent(root)) == 2
    assert len(list((root / store.RECORDS).glob("*.log"))) == 2


def test_the_helper_is_there_only_while_it_says_so() -> None:
    now = datetime.now(UTC)
    state = store.HelperState(seen_at=now, version="1", process=1)
    assert state.is_there
    assert not state.model_copy(update={"leaving": True}).is_there
    assert not state.model_copy(update={"seen_at": now - timedelta(minutes=1)}).is_there


@pytest.mark.filterwarnings("ignore:subprocess .* is still running:ResourceWarning")
def test_one_helper_runs_until_it_is_asked_to_go(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (tmp_path / ".phlo").mkdir()
    monkeypatch.delenv(helper_module.JOB_ENV, raising=False)

    def wait(for_what) -> None:
        until = time.monotonic() + 30
        while not for_what():
            assert time.monotonic() < until, (tmp_path / store.RECORDS / "helper.log").read_text()
            time.sleep(0.05)

    def there() -> bool:
        state = store.helper_state(tmp_path)
        return bool(state and state.is_there)

    lock = tmp_path / store.RECORDS / "helper.lock"
    helper_module.ensure_running(tmp_path)
    try:
        wait(there)
        first = store.helper_state(tmp_path)
        helper_module.ensure_running(tmp_path)
        # A second one started by hand finds the first and goes.
        assert helper_module.main([str(tmp_path)]) == 0
        second = store.helper_state(tmp_path)
        assert first and second and first.process == second.process
    finally:
        assert helper_module.ask_to_leave(tmp_path)
        assert not there()
    wait(lambda: lock_is_free(lock))
    assert not there()
    assert not helper_module.ask_to_leave(tmp_path)


def test_a_command_the_helper_runs_leaves_the_helper_alone(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv(helper_module.JOB_ENV, "x")
    monkeypatch.setattr(helper_module.subprocess, "Popen", lambda *_a, **_k: pytest.fail("started"))
    assert helper_module.ensure_running(tmp_path)
    assert not helper_module.ask_to_leave(tmp_path)


def test_a_lock_is_held_by_one_process_at_a_time(tmp_path: Path) -> None:
    path = tmp_path / "one.lock"
    assert lock_is_free(path)
    with path.open("a+") as handle:
        assert lock_file(handle)
        assert not lock_is_free(path)
    assert lock_is_free(path)


@pytest.fixture
def looking(root: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setitem(
        kinds.KINDS,
        "look",
        kinds.HostJobKind(
            name="look",
            title="Look",
            details=kinds.Nothing,
            command=lambda _details: kinds.Command(["look"]),
            alone=False,
            looks=True,
        ),
    )
    Helper(root)._say()
    return root


def test_a_look_is_answered_from_the_newest_one(looking: Path) -> None:
    assert store.look(looking, "look", {}, "dana") == (None, True)
    # A second page asks while the host has yet to answer.
    assert store.look(looking, "look", {}, "sam") == (None, True)
    assert len(list(store.requests(looking))) == 1
    _work(looking)

    answer, again = store.look(looking, "look", {}, "dana")
    assert answer is not None and answer.result["words"] == ["look"]
    assert again is False
    # What people did is a list of changes, not of pages that were open.
    assert store.recent(looking) == []


def test_the_host_looks_again_after_a_change_and_keeps_the_newest_answer(looking: Path) -> None:
    store.look(looking, "look", {}, "dana")
    _work(looking)
    store.ask(looking, "say", {"services": ["changed"]}, "dana")
    _work(looking)

    before, again = store.look(looking, "look", {}, "dana")
    assert before is not None and again is True
    _work(looking)
    after, again = store.look(looking, "look", {}, "dana")
    assert after is not None and after.id != before.id and again is False
    assert store.find(looking, before.id) is None


def test_an_old_answer_stands_when_the_host_is_gone(
    looking: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    store.look(looking, "look", {}, "dana")
    _work(looking)
    monkeypatch.setattr(store, "_LOOK_AGAIN_AFTER", timedelta(0))
    (looking / store.RECORDS / "helper.json").unlink()
    answer, again = store.look(looking, "look", {}, "dana")
    assert answer is not None and again is False
    assert not list(store.requests(looking))


def test_an_answer_of_another_version_is_not_shown(looking: Path) -> None:
    store.look(looking, "look", {}, "dana")
    _work(looking)
    before, _ = store.look(looking, "look", {}, "dana")
    assert before is not None
    store.keep(looking, before.model_copy(update={"version": "0.0.1"}))
    assert store.look(looking, "look", {}, "dana") == (None, True)


def test_an_answer_is_not_a_line_of_the_log_while_the_job_runs(root: Path) -> None:
    log = root / store.RECORDS / "a-job.log"
    log.parent.mkdir(parents=True, exist_ok=True)
    log.write_text('Trying...\n{"data": null, "errors": ["It is refused."]}\n')
    assert store.lines(root, "a-job") == ["Trying..."]
