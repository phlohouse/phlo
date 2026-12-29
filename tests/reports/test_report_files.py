"""Reports as files: their names, their settings and saving them."""

from __future__ import annotations

import threading
from pathlib import Path

import pytest

from phlo.config.source_files import project_files
from phlo.reports.files import (
    Editors,
    People,
    ReportChanged,
    ReportNotFound,
    ReportRefused,
    ReportSettings,
    delete_report,
    parse_settings,
    read_report,
    report_names,
    write_report,
)


def test_a_saved_report_reads_back_as_it_was(tmp_path):
    settings = ReportSettings(
        readers=People(users=("ana",), roles=("sales",)),
        editors=Editors(users=("bo",)),
        cron="0 7 * * *",
        deliver_to=("client",),
        pdf=True,
    )

    saved = write_report(tmp_path, "weekly", "# Weekly\r\n", settings, expected=None)

    assert read_report(tmp_path, "weekly") == saved
    assert report_names(tmp_path) == ["weekly"]


def test_a_report_with_nothing_set_needs_no_settings_file(tmp_path):
    first = write_report(
        tmp_path, "weekly", "# A", ReportSettings(readers=People(everyone=True)), expected=None
    )
    assert (
        tmp_path / "domains/shared/reports/weekly.yml"
    ).read_text() == "readers:\n  everyone: true\n"

    write_report(tmp_path, "weekly", "# A", ReportSettings(), expected=first.digest)

    assert not (tmp_path / "domains/shared/reports/weekly.yml").exists()
    # Nobody but its author and those who look after the project may open it.
    assert read_report(tmp_path, "weekly").settings.readers == People()


@pytest.mark.parametrize("name", ["Weekly", "../weekly", "a b", "1st", "", "a" * 65, "a.b"])
def test_a_name_that_is_not_a_plain_word_is_refused(tmp_path, name):
    with pytest.raises(ReportRefused, match="cannot be a report's name"):
        write_report(tmp_path, name, "# A", ReportSettings(), expected=None)


def test_files_that_reports_include_are_no_reports(tmp_path):
    folder = tmp_path / "domains/shared/reports"
    folder.mkdir(parents=True)
    for name in ("weekly.md", "_header.md", "Notes.md", "queries.yml"):
        (folder / name).write_text("# A", encoding="utf-8")
    (folder / "linked.md").symlink_to(folder / "weekly.md")

    assert report_names(tmp_path) == ["weekly"]
    with pytest.raises(ReportNotFound):
        read_report(tmp_path, "linked")


@pytest.mark.parametrize(
    ("text", "said"),
    [
        ("readers: [ana]", "readers"),
        ("editors: {everyone: true}", "name the people or roles"),
        ("cron: soon", "cron"),
        ("readers: {users: ['']}", "not empty"),
        ("readrs: {}", "readrs"),
        ("a: [", "not valid YAML"),
    ],
)
def test_wrong_settings_say_where(text, said):
    with pytest.raises(ReportRefused) as refused:
        parse_settings("weekly", text)

    assert "weekly.yml" in str(refused.value) and said in str(refused.value)


def test_a_save_does_not_undo_somebody_elses(tmp_path):
    opened = write_report(tmp_path, "weekly", "# A", ReportSettings(), expected=None)
    write_report(tmp_path, "weekly", "# B", ReportSettings(), expected=opened.digest)

    with pytest.raises(ReportChanged, match="changed since you opened it"):
        write_report(tmp_path, "weekly", "# C", ReportSettings(), expected=opened.digest)
    with pytest.raises(ReportChanged, match="already is a report"):
        write_report(tmp_path, "weekly", "# C", ReportSettings(), expected=None)
    with pytest.raises(ReportChanged):
        delete_report(tmp_path, "weekly", expected=opened.digest)

    assert read_report(tmp_path, "weekly").text == "# B"


def test_only_one_of_many_saves_at_once_counts(tmp_path):
    opened = write_report(tmp_path, "weekly", "# A", ReportSettings(), expected=None)
    start = threading.Barrier(8)
    saved: list[str] = []

    def save(text: str) -> None:
        start.wait()
        try:
            write_report(tmp_path, "weekly", text, ReportSettings(), expected=opened.digest)
            saved.append(text)
        except ReportChanged:
            pass

    threads = [threading.Thread(target=save, args=(f"# {n}",)) for n in range(8)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    assert saved == [read_report(tmp_path, "weekly").text]


def test_a_worker_notices_a_saved_report(tmp_path):
    before = project_files(tmp_path)
    write_report(tmp_path, "weekly", "# A", ReportSettings(pdf=True), expected=None)

    new = {Path(path).name for path in project_files(tmp_path).keys() - before.keys()}
    assert new == {"weekly.md", "weekly.yml"}


def test_a_deleted_report_is_gone_with_its_settings(tmp_path):
    saved = write_report(tmp_path, "weekly", "# A", ReportSettings(pdf=True), expected=None)

    delete_report(tmp_path, "weekly", expected=saved.digest)

    assert (
        report_names(tmp_path) == []
        and not (tmp_path / "domains/shared/reports/weekly.yml").exists()
    )
    with pytest.raises(ReportNotFound):
        delete_report(tmp_path, "weekly", expected=saved.digest)
