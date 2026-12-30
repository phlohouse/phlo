"""Byte-exact backup and restore of the stack's named data volumes.

Every named volume except PostgreSQL's (which is captured logically) is copied
as a tar stream through a throwaway, network-less helper container while the
services that use it are stopped. That covers the object store (lake data,
Iceberg metadata, users, policies and bucket settings) and any optional
service with its own volume. A content digest taken inside the volume before
backup and after restore proves the bytes came back unchanged.
"""

from __future__ import annotations

import hashlib
import tarfile
from collections.abc import Callable
from typing import TYPE_CHECKING, Any

from phlo.backup.capabilities import has_own_volumes
from phlo.backup.stack import POSTGRES_SERVICE, ComposeStack
from phlo.plugins.compose.tls import SETUP_IMAGE

if TYPE_CHECKING:
    from pathlib import Path

Progress = Callable[[str], None]

# Lists every regular file with its digest, in a stable order, then digests that
# listing. Busybox and GNU userlands produce the same output format.
_TREE_DIGEST = (
    "cd /volume && find . -type f -print0 | sort -z | xargs -0 -r sha256sum | sha256sum"
    " | cut -d' ' -f1 && find . -type f | wc -l"
)
_ARCHIVE = "tar -C /volume -cf - . | gzip -6"
# Copying a running service's volume: files may be added or removed while tar
# reads the tree. A file that vanished or changed is reported by tar and is not
# an error here (the digest is taken from the archive itself); anything else is.
_LIVE_ARCHIVE = (
    "{ tar -C /volume -cf - . 2>/tmp/tar.err; echo $? > /tmp/tar.rc; } | gzip -6; "
    'rc=$(cat /tmp/tar.rc); if [ "$rc" != 0 ]; then '
    "if grep -v -e 'No such file or directory' -e 'file changed as we read it' "
    "-e 'File removed before we read it' -e 'socket ignored' /tmp/tar.err >&2; "
    'then exit "$rc"; fi; fi'
)
_EXTRACT = "find /volume -mindepth 1 -delete && gunzip -c | tar -C /volume -xpf -"


def volumes_to_copy(stack: ComposeStack) -> dict[str, str]:
    """Return named volumes (key -> engine name) other than PostgreSQL's data."""
    model = stack.model()
    postgres = model.services.get(POSTGRES_SERVICE)
    skip = {
        mount.source for mount in (postgres.mounts if postgres else ()) if mount.type == "volume"
    }
    # Regenerated from .phlo/certs by phlo-tls-setup; it holds private keys.
    skip.add("phlo-tls")
    used = {
        mount.source
        for service in model.services.values()
        if has_own_volumes(service)
        for mount in service.mounts
        if mount.type == "volume"
    }
    return {
        key: name for key, name in sorted(model.volumes.items()) if key in used and key not in skip
    }


def helper_image(stack: ComposeStack) -> str:
    """Return an image that has a POSIX shell and tar, one the stack already uses if it can."""
    postgres = stack.model().services.get(POSTGRES_SERVICE)
    # Tools beside processes may have no such image: PostgreSQL is a process there.
    return postgres.image if postgres is not None and postgres.image else SETUP_IMAGE


def disk_usage(stack: ComposeStack, names: list[str]) -> int:
    """Bytes the named volumes use on disk, measured in one read-only helper.

    Absent volumes count as empty. The size of a volume's files is an upper
    bound for its compressed archive and for a logical dump of a database it
    holds, which is what a free-space check needs.
    """
    present = [name for name in names if stack.volume_exists(name)]
    if not present:
        return 0
    cmd = stack.helper_run_args()
    for index, name in enumerate(present):
        cmd += ["-v", f"{name}:/v/{index}:ro"]
    cmd += ["--entrypoint", "sh", helper_image(stack), "-c", "du -sk /v/*"]
    total = 0
    for line in stack.run(cmd).decode().splitlines():
        size = line.split("\t", 1)[0].strip()
        if size.isdigit():
            total += int(size) * 1024
    return total


def _digest(stack: ComposeStack, name: str, image: str) -> tuple[str, int]:
    output = stack.helper(name, _TREE_DIGEST, image=image, read_only=True).decode().split()
    return output[0], int(output[1])


def archive_digest(path: Path) -> tuple[str, int]:
    """The tree digest of a volume archive, in the same form ``_TREE_DIGEST`` prints.

    A volume copied while its service runs has no single moment to digest in
    place, so its evidence is computed from what the archive holds.
    """
    digests: dict[str, str] = {}
    with tarfile.open(path, "r:gz") as tar:
        for member in tar:
            name = member.name if member.name.startswith("./") else f"./{member.name}"
            if member.isreg():
                handle = tar.extractfile(member)
                digest = hashlib.sha256()
                while handle is not None and (block := handle.read(1024 * 1024)):
                    digest.update(block)
                digests[name] = digest.hexdigest()
            elif member.islnk():
                target = member.linkname
                target = target if target.startswith("./") else f"./{target}"
                if target in digests:
                    digests[name] = digests[target]
    listing = "".join(
        f"{digests[name]}  {name}\n" for name in sorted(digests, key=lambda item: item.encode())
    )
    return hashlib.sha256(listing.encode()).hexdigest(), len(digests)


def backup(
    stack: ComposeStack,
    destination: Path,
    progress: Progress,
    *,
    live: frozenset[str] = frozenset(),
) -> dict[str, Any]:
    """Archive every copied volume into ``destination``; return the evidence.

    Volumes named in ``live`` belong to running services that declared their
    state safe to copy online; their digest comes from the archive.
    """
    destination.mkdir(parents=True, exist_ok=True)
    image = helper_image(stack)
    records: dict[str, dict[str, Any]] = {}
    for key, name in volumes_to_copy(stack).items():
        if not stack.volume_exists(name):
            records[key] = {"name": name, "present": False}
            continue
        archive = destination / f"{key}.tar.gz"
        if key in live:
            progress(f"Copying volume {key} while its service runs")
            with archive.open("wb") as handle:
                stack.helper(name, _LIVE_ARCHIVE, image=image, read_only=True, stdout=handle)
            digest, files = archive_digest(archive)
        else:
            progress(f"Copying volume {key}")
            digest, files = _digest(stack, name, image)
            with archive.open("wb") as handle:
                stack.helper(name, _ARCHIVE, image=image, read_only=True, stdout=handle)
        records[key] = {
            "online": key in live,
            "name": name,
            "present": True,
            "file": archive.name,
            "tree_sha256": digest,
            "files": files,
        }
    return {"helper_image": image, "volumes": records}


def restore(
    stack: ComposeStack, source: Path, evidence: dict[str, Any], progress: Progress
) -> dict[str, Any]:
    """Replace each volume's contents with its archive; return restored digests."""
    image = helper_image(stack)
    current = stack.model().volumes
    restored: dict[str, dict[str, Any]] = {}
    for key, record in sorted(dict(evidence.get("volumes") or {}).items()):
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


def reconcile(evidence: dict[str, Any], restored: dict[str, Any]) -> list[str]:
    """Compare in-volume content digests with the backup's."""
    problems: list[str] = []
    actual = dict(restored.get("volumes") or {})
    for key, record in sorted(dict(evidence.get("volumes") or {}).items()):
        if not record.get("present"):
            continue
        got = actual.get(key)
        if got is None:
            problems.append(f"volume {key} was not restored")
        elif got.get("tree_sha256") != record.get("tree_sha256"):
            problems.append(f"volume {key} content differs from the backup")
    return problems
