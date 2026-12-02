"""Byte-exact backup and restore of the stack's named data volumes.

Every named volume except PostgreSQL's (which is captured logically) is copied
as a tar stream through a throwaway, network-less helper container while the
services that use it are stopped. That covers the object store (lake data,
Iceberg metadata, users, policies and bucket settings) and any optional
service with its own volume. A content digest taken inside the volume before
backup and after restore proves the bytes came back unchanged.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

from phlo.backup.stack import POSTGRES_SERVICE, ComposeStack

Progress = Callable[[str], None]

# Lists every regular file with its digest, in a stable order, then digests that
# listing. Busybox and GNU userlands produce the same output format.
_TREE_DIGEST = (
    "cd /volume && find . -type f -print0 | sort -z | xargs -0 -r sha256sum | sha256sum"
    " | cut -d' ' -f1 && find . -type f | wc -l"
)
_ARCHIVE = "tar -C /volume -cf - . | gzip -6"
_EXTRACT = "find /volume -mindepth 1 -delete && gunzip -c | tar -C /volume -xpf -"


def volumes_to_copy(stack: ComposeStack) -> dict[str, str]:
    """Return named volumes (key -> engine name) other than PostgreSQL's data."""
    model = stack.model()
    postgres = model.services.get(POSTGRES_SERVICE)
    skip = {
        mount.source for mount in (postgres.mounts if postgres else ()) if mount.type == "volume"
    }
    used = {
        mount.source
        for service in model.services.values()
        for mount in service.mounts
        if mount.type == "volume"
    }
    return {
        key: name for key, name in sorted(model.volumes.items()) if key in used and key not in skip
    }


def helper_image(stack: ComposeStack) -> str:
    """Return an image the stack already uses that has a POSIX shell and tar."""
    postgres = stack.model().services.get(POSTGRES_SERVICE)
    if postgres is None or not postgres.image:
        raise RuntimeError("the project's Compose files define no postgres image")
    return postgres.image


def _digest(stack: ComposeStack, name: str, image: str) -> tuple[str, int]:
    output = stack.helper(name, _TREE_DIGEST, image=image, read_only=True).decode().split()
    return output[0], int(output[1])


def backup(stack: ComposeStack, destination: Path, progress: Progress) -> dict[str, object]:
    """Archive every copied volume into ``destination``; return the evidence."""
    destination.mkdir(parents=True, exist_ok=True)
    image = helper_image(stack)
    records: dict[str, dict[str, object]] = {}
    for key, name in volumes_to_copy(stack).items():
        if not stack.volume_exists(name):
            records[key] = {"name": name, "present": False}
            continue
        progress(f"Copying volume {key}")
        digest, files = _digest(stack, name, image)
        archive = destination / f"{key}.tar.gz"
        with archive.open("wb") as handle:
            stack.helper(name, _ARCHIVE, image=image, read_only=True, stdout=handle)
        records[key] = {
            "name": name,
            "present": True,
            "file": archive.name,
            "tree_sha256": digest,
            "files": files,
        }
    return {"helper_image": image, "volumes": records}


def restore(
    stack: ComposeStack, source: Path, evidence: dict[str, object], progress: Progress
) -> dict[str, object]:
    """Replace each volume's contents with its archive; return restored digests."""
    image = helper_image(stack)
    current = stack.model().volumes
    restored: dict[str, dict[str, object]] = {}
    for key, record in sorted(dict(evidence.get("volumes") or {}).items()):  # type: ignore[call-overload]
        name = current.get(key, str(record["name"]))
        if not record.get("present"):
            if stack.volume_exists(name):
                progress(f"Emptying volume {key}")
                stack.helper(name, "find /volume -mindepth 1 -delete", image=image, read_only=False)
                restored[key] = {"tree_sha256": "", "files": 0, "present": False}
            continue
        progress(f"Restoring volume {key}")
        if not stack.volume_exists(name):
            stack.create_volume(key, name)
        with (source / str(record["file"])).open("rb") as handle:
            stack.helper(name, _EXTRACT, image=image, read_only=False, stdin=handle)
        digest, files = _digest(stack, name, image)
        restored[key] = {"tree_sha256": digest, "files": files, "present": True}
    return {"volumes": restored}


def reconcile(evidence: dict[str, object], restored: dict[str, object]) -> list[str]:
    """Compare in-volume content digests with the backup's."""
    problems: list[str] = []
    actual = dict(restored.get("volumes") or {})  # type: ignore[call-overload]
    for key, record in sorted(dict(evidence.get("volumes") or {}).items()):  # type: ignore[call-overload]
        if not record.get("present"):
            continue
        got = actual.get(key)
        if got is None:
            problems.append(f"volume {key} was not restored")
        elif got.get("tree_sha256") != record.get("tree_sha256"):
            problems.append(f"volume {key} content differs from the backup")
    return problems
