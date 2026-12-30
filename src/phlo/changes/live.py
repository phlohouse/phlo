"""Writing a change's files into the project, and writing them back."""

from __future__ import annotations

import os
import subprocess
import uuid
from typing import TYPE_CHECKING

from phlo.changes import records
from phlo.changes.model_files import checked_path, prepare, read
from phlo.changes.records import Change, ChangedFile, Outcome, PutLive, state_of
from phlo.exceptions import PhloConfigError

if TYPE_CHECKING:
    from pathlib import Path


def check_ready(root: Path, change: Change, *, review_required: bool) -> None:
    """Refuse a change that cannot go live, before anything is touched."""
    state = state_of(change, records.outcome(root, change.id))
    settled = {
        "live": "It is live already",
        "undone": "It was live and was undone. Start a new change",
        "thrown_away": "It was thrown away. Start a new change",
    }
    if state in settled:
        raise _no(change, settled[state])
    if state == "sent_back":
        raise _no(change, "The reviewer asked for a change")
    if review_required and state != "approved":
        raise _no(
            change,
            "This project needs an approval first (changes: review: required in phlo.yaml)",
            "Ask for a review on the change's page in Observatory",
        )
    moved = [file.path for file in change.files if read(root, file.path) != file.before]
    if moved:
        raise _no(
            change,
            f"{', '.join(moved)} changed since this was written",
            "Take the new version into the change on its page, then try it again",
        )


def put_live(root: Path, change: Change, *, by: str) -> Outcome:
    """Write the change's files. All of them, or none when one cannot be written."""
    prepare(root, [file.path for file in change.files])
    _write(root, change.files, back=False)
    outcome = Outcome(
        id=change.id,
        live=PutLive(
            by=by,
            at=records.now(),
            digest=change.digest,
            files=[
                file.model_copy(update={"model": file.model or change.model})
                for file in change.files
            ],
        ),
    )
    try:
        records.keep(root, outcome)
    except OSError:
        # Without the record nobody could undo it.
        _write(root, change.files, back=True)
        raise
    return outcome


def check_undo(
    root: Path, outcome: Outcome | None, change_id: str, model: str | None = None
) -> Outcome:
    """The outcome of a change that can be undone, or of which ``model`` can be, or a refusal."""
    if outcome is None or outcome.undone:
        why = "It was undone already" if outcome else "It is not live"
        raise PhloConfigError(message=f"{change_id} cannot be undone", suggestions=[why])
    files = _to_undo(outcome, model)
    if not files:
        raise PhloConfigError(
            message=f"{change_id} cannot be undone",
            suggestions=[f"{model} was undone already" if model else "Nothing of it is live"]
            if any(file.model == model for file in outcome.live.files)
            else [f"{model} did not go live with it"],
        )
    moved = [file.path for file in files if read(root, file.path) != file.content]
    if moved:
        raise PhloConfigError(
            message=f"{change_id} cannot be undone",
            suggestions=[
                f"{', '.join(moved)} changed again since then, and that would be lost",
                "Undo the later change first, or make a new one",
            ],
        )
    return outcome


def _to_undo(outcome: Outcome, model: str | None) -> list[ChangedFile]:
    return [file for file in outcome.still_live if model is None or file.model == model]


def undo(root: Path, outcome: Outcome, *, by: str, model: str | None = None) -> PutLive:
    """Write back what the files said before, of one ``model`` or of all that is still live."""
    files = _to_undo(outcome, model)
    _write(root, files, back=True)
    step = PutLive(by=by, at=records.now(), digest=outcome.live.digest, files=files)
    if model is None or len(files) == len(outcome.still_live):
        outcome.undone = step
    else:
        outcome.undone_models[model] = step
    try:
        records.keep(root, outcome)
    except OSError:
        # The record still says live, so the files must too.
        _write(root, files, back=False)
        raise
    return step


def commit(root: Path, paths: list[str], message: str) -> str:
    """Commit exactly these files, and return the commit's id."""
    _git(root, "add", "--", *paths)
    _git(root, "commit", "--quiet", "-m", message, "--", *paths)
    return _git(root, "rev-parse", "HEAD").strip()


def _git(root: Path, *arguments: str) -> str:
    try:
        done = subprocess.run(
            ["git", "-C", str(root), *arguments], capture_output=True, text=True, check=False
        )
    except FileNotFoundError as exc:
        raise PhloConfigError(message="Git is not installed on this computer") from exc
    if done.returncode:
        said = (done.stderr or done.stdout).strip().splitlines()
        raise PhloConfigError(message=said[-1] if said else "Git could not commit the change")
    return done.stdout


def _write(root: Path, files: list[ChangedFile], *, back: bool) -> None:
    """Write the new text of each file, or with ``back`` the old one. All or none."""
    targets = [(checked_path(root, file.path), file) for file in files]
    finished: list[tuple[Path, ChangedFile]] = []
    try:
        for target, file in targets:
            replace_text(target, file.before if back else file.content)
            finished.append((target, file))
    except OSError:
        for target, file in finished:
            replace_text(target, file.content if back else file.before)
        raise


def replace_text(target: Path, content: str | None) -> None:
    """Write a file at once, or delete it with None. Its permissions stay."""
    if content is None:
        target.unlink(missing_ok=True)
        return
    target.parent.mkdir(parents=True, exist_ok=True)
    mode = target.stat().st_mode & 0o777 if target.exists() else 0o644
    temporary = target.with_name(f".{target.name}.{uuid.uuid4().hex}")
    handle = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    try:
        with os.fdopen(handle, "wb") as file:
            file.write(content.encode("utf-8"))
        temporary.chmod(mode)
        temporary.replace(target)
    except BaseException:
        temporary.unlink(missing_ok=True)
        raise


def _no(change: Change, *why: str) -> PhloConfigError:
    return PhloConfigError(message=f"{change.id} cannot go live", suggestions=list(why))
