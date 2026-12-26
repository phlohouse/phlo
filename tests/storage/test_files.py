"""Files are copied once, go on where a copy stopped, and are checked at the other end."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any, BinaryIO

import pytest
from minio.error import S3Error
from urllib3.exceptions import HTTPError

from phlo.capabilities.interfaces import FilesMoveError
from phlo.storage import files
from phlo.storage.files import Bucket, Folder, copy_files


@pytest.fixture(autouse=True)
def _no_waiting(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(files, "sleep", lambda _seconds: None)


@pytest.fixture
def source(tmp_path: Path) -> Folder:
    for name, text in {
        "raw/orders/1": "one",
        "raw/orders/2": "two",
        "raw/items/1": "three",
    }.items():
        path = tmp_path / "old" / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
    return Folder(tmp_path / "old")


def _copy(source: Folder, target: Folder) -> tuple[int, int, int]:
    copied = copy_files(source, target, progress=print)
    return copied.files, copied.bytes, copied.already_there


def test_a_second_copy_takes_only_what_is_new(source: Folder, tmp_path: Path) -> None:
    target = Folder(tmp_path / "new")
    assert _copy(source, target) == (3, 11, 0)
    (source.path / "raw/orders/3").write_text("four")
    (target.path / "raw/orders/1").write_text("half a file")
    assert _copy(source, target) == (2, 7, 2)
    assert target.files() == source.files()
    assert (target.path / "raw/orders/1").read_text() == "one"


class Flaky(Folder):
    """A place where writing goes wrong for a while."""

    def __init__(self, path: Path, write: Callable[[int], None]) -> None:
        super().__init__(path)
        self.tries: dict[str, int] = {}
        self.before = write

    def write(self, name: str, content: BinaryIO, size: int) -> None:
        self.tries[name] = self.tries.get(name, 0) + 1
        self.before(self.tries[name])
        super().write(name, content, size)


def test_a_broken_connection_is_tried_again(source: Folder, tmp_path: Path) -> None:
    def breaks(attempt: int) -> None:
        if attempt < 3:
            raise ConnectionResetError("reset")

    target = Flaky(tmp_path / "new", breaks)
    assert _copy(source, target) == (3, 11, 0)
    assert set(target.tries.values()) == {3}


def test_a_file_that_never_arrives_stops_the_copy(source: Folder, tmp_path: Path) -> None:
    def breaks(_attempt: int) -> None:
        raise ConnectionResetError("reset by peer")

    with pytest.raises(FilesMoveError, match="could not be copied: reset by peer"):
        _copy(source, Flaky(tmp_path / "new", breaks))


def test_a_file_that_did_not_arrive_whole_is_told(source: Folder, tmp_path: Path) -> None:
    class Loses(Folder):
        def write(self, name: str, content: BinaryIO, size: int) -> None:
            if name != "raw/items/1":
                super().write(name, content, size)

    with pytest.raises(FilesMoveError, match="1 files did not arrive whole, such as raw/items/1"):
        _copy(source, Loses(tmp_path / "new"))


def test_a_file_that_is_deleted_meanwhile_is_not_missed(source: Folder, tmp_path: Path) -> None:
    class Tidied(Folder):
        def open(self, name: str) -> BinaryIO:
            (self.path / "raw/orders/2").unlink(missing_ok=True)
            return super().open(name)

    target = Folder(tmp_path / "new")
    copy_files(Tidied(source.path), target, progress=print)
    assert set(source.files()) <= set(target.files())


def _s3_error(code: str) -> S3Error:
    answer: Any = None
    return S3Error(answer, code, "The words of the service.", "lake", "", "")


@pytest.mark.parametrize(
    ("error", "said"),
    [
        (_s3_error("NoSuchBucket"), "nas:9000 has no bucket called lake. Make it there first"),
        (_s3_error("SignatureDoesNotMatch"), "did not accept the access key and secret key"),
        (_s3_error("AccessDenied"), "The key may not write to lake"),
        (_s3_error("SlowDown"), "would not write to lake: The words of the service"),
        (
            HTTPError("connection to nas: Connection refused"),
            "nas:9000 could not be reached: Connection refused",
        ),
    ],
)
def test_what_a_service_refuses_is_said_in_words(
    monkeypatch: pytest.MonkeyPatch, error: Exception, said: str
) -> None:
    bucket = Bucket("s3://lake/shop/", endpoint="https://nas:9000", region="auto", keys=("a", "b"))

    def refuse(*_: Any, **__: Any) -> None:
        raise error

    monkeypatch.setattr(bucket._client, "put_object", refuse)
    with pytest.raises(FilesMoveError) as told:
        bucket.try_out()
    assert said in str(told.value)
