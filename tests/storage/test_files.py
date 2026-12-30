"""Files are copied once, go on where a copy stopped, and are checked at the other end."""

from __future__ import annotations

import io
from contextlib import nullcontext
from types import SimpleNamespace
from typing import TYPE_CHECKING, Any, BinaryIO

import minio
import pytest
from hypothesis import settings
from hypothesis import strategies as st
from hypothesis.stateful import (
    RuleBasedStateMachine,
    invariant,
    precondition,
    rule,
    run_state_machine_as_test,
)
from minio.error import S3Error
from urllib3.exceptions import HTTPError

from phlo.capabilities.interfaces import FilesMoveError
from phlo.storage import files
from phlo.storage.files import Bucket, Folder, copy_files

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path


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


@pytest.mark.parametrize("arrives", [None, b"thr"])
def test_a_file_that_did_not_arrive_whole_is_told(
    source: Folder, tmp_path: Path, arrives: bytes | None
) -> None:
    class Loses(Folder):
        def write(self, name: str, content: BinaryIO, size: int) -> None:
            if name != "raw/items/1":
                super().write(name, content, size)
            elif arrives is not None:
                super().write(name, io.BytesIO(arrives), len(arrives))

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


class _Dies(io.BytesIO):
    """A file that gives half of itself, and then the process is stopped."""

    def read(self, size: int | None = -1) -> bytes:
        if self.tell():
            raise KeyboardInterrupt
        return super().read((len(self.getvalue()) + 1) // 2)


class _StopsAt(Folder):
    def __init__(self, path: Path, name: str) -> None:
        super().__init__(path)
        self.name = name

    def open(self, name: str) -> BinaryIO:
        content = (self.path / name).read_bytes()
        return _Dies(content) if name == self.name else io.BytesIO(content)


class _MoveThatStops(RuleBasedStateMachine):
    """Files come and go, and copies are stopped half-way and started again."""

    def __init__(self, root: Path) -> None:
        super().__init__()
        self.source, self.target = Folder(root / "old"), Folder(root / "new")
        self.source.path.mkdir()
        self.written: dict[str, bytes] = {}
        self.there: dict[str, bytes] = {}

    def _read(self, place: Folder) -> dict[str, bytes]:
        return {name: (place.path / name).read_bytes() for name in place.files()}

    @rule(folder=st.sampled_from(["raw", "raw/orders", "marts"]), content=st.binary(max_size=20))
    def write(self, folder: str, content: bytes) -> None:
        name = f"{folder}/{len(self.written)}.parquet"
        self.source.write(name, io.BytesIO(content), len(content))
        self.written[name] = content

    @precondition(lambda self: self.source.files())
    @rule(data=st.data())
    def tidy(self, data: st.DataObject) -> None:
        (self.source.path / data.draw(st.sampled_from(sorted(self.source.files())))).unlink()

    @rule()
    def copy(self) -> None:
        before = self._read(self.source)
        new = [
            name
            for name, content in before.items()
            if len(content) != len(self.there.get(name, b"")) or name not in self.there
        ]
        copied = copy_files(self.source, self.target, progress=print)
        assert (copied.files, copied.already_there) == (len(new), len(before) - len(new))
        assert self._read(self.source) == before
        assert before.items() <= self._read(self.target).items()

    @precondition(lambda self: self.source.files())
    @rule(data=st.data())
    def copy_is_stopped(self, data: st.DataObject) -> None:
        name = data.draw(st.sampled_from(sorted(self.source.files())))
        before = self._read(self.source)
        stops = self.written[name] and name not in self.there
        with pytest.raises(KeyboardInterrupt) if stops else nullcontext():
            copy_files(_StopsAt(self.source.path, name), self.target, progress=print)
        assert self._read(self.source) == before

    @invariant()
    def only_whole_files_are_there(self) -> None:
        self.there = self._read(self.target)
        assert self.there.items() <= self.written.items()


def test_a_copy_that_is_stopped_anywhere_goes_on_where_it_was(
    tmp_path_factory: pytest.TempPathFactory,
) -> None:
    run_state_machine_as_test(
        lambda: _MoveThatStops(tmp_path_factory.mktemp("move")),
        settings=settings(max_examples=settings().max_examples // 4, stateful_step_count=10),
    )


class _S3:
    """An S3 service in memory: one bucket, and keys that are written whole."""

    def __init__(self, **_: Any) -> None:
        self.objects: dict[str, bytes] = {}

    def put_object(self, _bucket: str, key: str, data: BinaryIO, length: int, **_: Any) -> None:
        content = data.read(length)
        assert len(content) == length, "minio refuses a body that is shorter than it says"
        self.objects[key] = content

    def list_objects(self, _bucket: str, prefix: str, recursive: bool) -> list[SimpleNamespace]:
        assert recursive
        return [
            SimpleNamespace(object_name=key, size=len(value), is_dir=key.endswith("/"))
            for key, value in self.objects.items()
            if key.startswith(prefix)
        ]

    def get_object(self, _bucket: str, key: str) -> io.BytesIO:
        if key not in self.objects:
            raise _s3_error("NoSuchKey")
        response = io.BytesIO(self.objects[key])
        response.release_conn = lambda: None
        return response

    def remove_object(self, _bucket: str, key: str) -> None:
        self.objects.pop(key, None)


@pytest.fixture
def s3(monkeypatch: pytest.MonkeyPatch) -> _S3:
    service = _S3()
    monkeypatch.setattr(minio, "Minio", lambda *_args, **_options: service)
    return service


def _lake(url: str = "s3://lake/shop/") -> Bucket:
    return Bucket(url, endpoint="https://nas:9000", region=None, keys=("a", "b"))


def test_a_lake_moves_to_a_bucket_and_back_unchanged(
    source: Folder, tmp_path: Path, s3: _S3
) -> None:
    others = {"shop-old/raw/orders/1": b"another lakehouse", "other": b"x"}
    s3.objects.update(others)
    s3.objects["shop/raw/"] = b""  # What a console makes to show a folder.
    bucket = _lake()

    assert _copy(source, bucket) == (3, 11, 0)
    back = Folder(tmp_path / "back")
    copied = copy_files(bucket, back, progress=print)

    assert copied.files == 3
    assert {n: (back.path / n).read_bytes() for n in back.files()} == {
        n: (source.path / n).read_bytes() for n in source.files()
    }
    assert others.items() <= s3.objects.items()
    assert s3.objects["shop/raw/orders/1"] == b"one"


def test_a_file_that_leaves_the_bucket_meanwhile_is_not_missed(tmp_path: Path, s3: _S3) -> None:
    class Tidied(Bucket):
        def files(self) -> dict[str, int]:
            found = super().files()
            s3.objects.pop("shop/gone", None)
            return found

    s3.objects.update({"shop/gone": b"old", "shop/kept": b"new"})
    bucket = Tidied("s3://lake/shop/", endpoint="https://nas:9000", region=None, keys=("a", "b"))
    target = Folder(tmp_path / "back")

    copy_files(bucket, target, progress=print)

    assert target.files() == {"kept": 3}


@pytest.mark.parametrize("listed", [True, False])
def test_trying_a_bucket_leaves_nothing_in_it(
    s3: _S3, monkeypatch: pytest.MonkeyPatch, listed: bool
) -> None:
    s3.objects["shop/kept"] = b"data"
    if listed:
        _lake().try_out()
    else:
        monkeypatch.setattr(s3, "list_objects", lambda *_args, **_options: [])
        with pytest.raises(FilesMoveError, match="was not there afterwards"):
            _lake().try_out()
    assert s3.objects == {"shop/kept": b"data"}
