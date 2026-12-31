# puddle

A trial of phlo on one machine as one file. The program is written in [Blood](https://blood-lang.org) and comes in two sizes:

- The whole one has everything a puddle runs packed at its end: Python, phlo and its packages, the SQL engine, PostgreSQL and Observatory. It needs no internet.
- The small one is under 1 MB. It downloads the same pack the first time and checks its SHA-256.

```bash
puddle init shop --template online-shop
cd shop
uv run phlo services add observatory
```

`puddle` only sets things up. It unpacks once, into `~/.local/share/puddle`, and gives the new project a `.venv` made of hard links to that folder. If the machine has no uv, it puts uv in `~/.local/bin`. The project is then an ordinary uv project with a `pyproject.toml` and a `uv.lock`, so `uv add`, `uv run` and `uv sync` work as in any other. Nothing in the project calls `puddle`.

The Python of each project's `.venv` is a link to the shared folder. If you delete that folder, the next `uv run` makes the `.venv` again and needs the internet for it.

## State

It is built and tried on Linux (x86-64) and on a Mac with Apple silicon. macOS refuses a copy that a browser downloaded, because it is not signed with an Apple Developer ID; one that `curl` downloaded runs. `codesign` does not accept a program with a pack at its end, so only the small one could be signed as it is.

Blood 0.0.28 is "pre-alpha", and its authors say not to use its cryptography in production. For that reason the program leaves downloads to `curl`, and uses Blood's own SHA-256 only to check the pack.

## Build it

This needs Blood 0.0.28, clang, `strip` and uv (on a Mac also `codesign`), and the uv on PATH goes into the pack. The project has to be named `puddle-project`, since the program looks for that name in the lock.

```bash
uvx --python 3.13 --managed-python --from "phlo[puddle] @ git+https://github.com/phlohouse/phlo@main" phlo init puddle-project
cd puddle-project
uv sync --managed-python --python 3.13
uv run phlo services add observatory
uv run phlo services stop
cd ../phlo/puddle

BLOOD_CPU=generic blood build -o ../../program
python tree.py ../../puddle-project ../../tree
python pack.py pack ../../tree 0.21.0-dev ../../puddle.pack
python pack.py whole ../../program ../../puddle.pack ../../puddle
python pack.py small ../../program ../../puddle.pack https://example.com/puddle.pack ../../puddle-small
```

`PACK_PRESET=1` before `pack.py pack` packs in seconds, for a trial. `blood test` runs the tests.
