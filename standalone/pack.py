"""Pack a folder for `phlo`, and join the program with it.

pack.py pack FOLDER VERSION ADDRESS OUT   FOLDER in the format that pack.blood reads
pack.py whole PROGRAM PACK OUT            the program with everything inside
pack.py small PROGRAM PACK URL FOLDER     the program that downloads PACK from URL, in FOLDER

ADDRESS has a folder for each version with its small programs, and `latest` with the newest ones.
What is at URL must stay as it is, because older programs go on using it.
"""

import hashlib
import lzma
import os
import platform
import shutil
import struct
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

CHUNK = 160 << 20
# How a program or library starts on Linux, and on a Mac for one or for several processors.
PROGRAMS = (b"\x7fELF", b"\xcf\xfa\xed\xfe", b"\xca\xfe\xba\xbe")

# 9e by default; PACK_PRESET=1 packs for a trial in seconds.
PRESET = int(os.environ.get("PACK_PRESET", 9 | lzma.PRESET_EXTREME))


def raw(data: bytes, x86: bool) -> bytes:
    """One LZMA stream without a header (lc 3, lp 0, pb 2)."""
    window = max(4096, min(len(data), 256 << 20))
    filters = [{"id": lzma.FILTER_LZMA1, "preset": PRESET, "dict_size": window}]
    if x86:
        filters.insert(0, {"id": lzma.FILTER_X86})
    return lzma.compress(data, lzma.FORMAT_RAW, filters=filters)


def is_program(path: Path) -> bool:
    with path.open("rb") as file:
        return file.read(4) in PROGRAMS


def is_x86(path: Path) -> bool:
    with path.open("rb") as file:
        head = file.read(20)
    return head[:4] == b"\x7fELF" and head[18:20] == b"\x3e\x00"


def chunks_of(folder: Path) -> list[list[Path]]:
    """Files that resemble each other side by side, so that they pack well."""
    files = [p for p in folder.rglob("*") if p.is_file() and not p.is_symlink()]
    # DuckDB's extensions each carry a copy of much of DuckDB, so they share one chunk.
    duckdb = [
        p for p in files if p.suffix == ".duckdb_extension" or "_duckdb" in p.name and is_program(p)
    ]
    chosen = set(duckdb)
    rest = [(not is_program(p), p.suffix, str(p), p) for p in files if p not in chosen]
    chunks, size, kind = [duckdb], CHUNK, None
    for other, _, _, path in sorted(rest):
        length = path.stat().st_size
        if other != kind or size + length > CHUNK:
            chunks.append([])
            size, kind = 0, other
        chunks[-1].append(path)
        size += length
    return [chunk for chunk in chunks if chunk]


def program_name() -> str:
    system = {"Linux": "linux", "Darwin": "macos"}[platform.system()]
    return f"phlo-{system}-{platform.machine()}"


def pack(folder: Path, version: str, address: str, out: Path) -> None:
    chunks = chunks_of(folder)

    def packed(chunk: list[Path]) -> tuple[bytes, int, bool, str]:
        data = b"".join(path.read_bytes() for path in chunk)
        x86 = is_x86(chunk[0])
        return raw(data, x86), len(data), x86, hashlib.sha256(data).hexdigest()

    # The largest first, so that no large one is left for the end.
    with ThreadPoolExecutor(os.cpu_count()) as pool:
        done = list(pool.map(packed, chunks))
    # Other files under the same version are another pack.
    mark = hashlib.sha256("".join(sha for *_, sha in done).encode()).hexdigest()[:8]
    lines, at = [f"id\t{version}-{mark}", f"program\t{address}/latest/{program_name()}"], 0
    with out.open("wb") as file:
        for chunk, (data, size, x86, sha) in zip(chunks, done, strict=True):
            file.write(data)
            lines.append(f"chunk\t{at}\t{len(data)}\t{size}\t{'x86' if x86 else 'none'}\t{sha}")
            at += len(data)
            start = 0
            for path in chunk:
                info = path.stat()
                mode = 0o755 if info.st_mode & 0o100 else 0o644
                lines.append(f"file\t{mode}\t{start}\t{info.st_size}\t{path.relative_to(folder)}")
                start += info.st_size
        for path in sorted(p for p in folder.rglob("*") if p.is_symlink()):
            lines.append(f"link\t{path.readlink()}\t{path.relative_to(folder)}")
        text = "\n".join(lines).encode()
        listing = raw(text, x86=False)
        file.write(listing)
        file.write(struct.pack("<QQQ", len(text), len(listing), at + len(listing)))
        file.write(hashlib.sha256(text).digest() + b"PHLOPACK")
    print(out, round(out.stat().st_size / 1e6, 1), "MB in", len(chunks), "chunks")


def whole(program: Path, packed: Path, out: Path) -> None:
    shutil.copy(program, out)
    with out.open("ab") as file, packed.open("rb") as source:
        shutil.copyfileobj(source, file)
    out.chmod(0o755)


def about(packed: Path) -> tuple[str, str]:
    """The id of a pack, and the address of the newest program."""
    data = packed.read_bytes()
    size, length = struct.unpack_from("<QQ", data, len(data) - 64)
    window = {"id": lzma.FILTER_LZMA1, "dict_size": max(4096, size)}
    text = lzma.decompress(data[-64 - length : -64], lzma.FORMAT_RAW, filters=[window])
    first, second = text.decode().split("\n", 2)[:2]
    return first.removeprefix("id\t"), second.removeprefix("program\t")


def small(program: Path, packed: Path, url: str, folder: Path) -> None:
    with packed.open("rb") as source:
        sha = hashlib.file_digest(source, "sha256").hexdigest()
    name, newest = about(packed)
    lines = [url, sha, name, str(packed.stat().st_size), newest]
    text = "\n".join(lines).encode()
    out = folder / newest.rpartition("/")[2]
    folder.mkdir(parents=True, exist_ok=True)
    out.write_bytes(program.read_bytes() + text + struct.pack("<Q", len(text)) + b"PHLOGETS")
    out.chmod(0o755)


if __name__ == "__main__":
    match sys.argv[1:]:
        case ["pack", folder, version, address, out]:
            pack(Path(folder), version, address, Path(out))
        case ["whole", program, packed, out]:
            whole(Path(program), Path(packed), Path(out))
        case ["small", program, packed, url, folder]:
            small(Path(program), Path(packed), url, Path(folder))
        case _:
            sys.exit(__doc__)
