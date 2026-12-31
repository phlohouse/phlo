# puddle

A trial of phlo on one machine as one file. The program is written in [Blood](https://blood-lang.org) and comes in two sizes:

- The whole one has everything a puddle runs packed at its end: Python, phlo and its packages, the SQL engine, PostgreSQL and Observatory. It needs no internet.
- The small one is under 1 MB. It downloads the same pack the first time and checks its SHA-256.

```bash
puddle init shop --template online-shop
cd shop
puddle start
```

Both work like uv. The pack is unpacked once, into `~/.local/share/puddle`. Each project gets a `.venv` of its own, made of hard links to that folder, with an ordinary `pyproject.toml` and `uv.lock`. So `puddle add PACKAGE` changes that project only, and uv works in it as in any other project. uv is not in the pack: the first `puddle add` downloads it.

## State

Only Linux on x86-64 is built and tried. Blood 0.0.28 is "pre-alpha", and its authors say not to use its cryptography in production. For that reason the program leaves downloads to `curl`, and uses Blood's own SHA-256 only to check the pack and uv.

## Build it

This needs Blood 0.0.28, clang, `strip` and uv. The project has to be named `puddle-project`, since the program looks for that name in the lock.

```bash
uvx --python 3.13 --managed-python --from "phlo[puddle] @ git+https://github.com/phlohouse/phlo@main" phlo init puddle-project
cd puddle-project
uv sync --no-dev --managed-python --python 3.13
uv run --no-dev phlo services add observatory
uv run --no-dev phlo services stop
cd ../phlo/puddle

BLOOD_CPU=generic blood build -o ../../program
python tree.py ../../puddle-project ../../tree ../../program
python pack.py pack ../../tree 0.21.0-dev ../../puddle.pack
python pack.py whole ../../program ../../puddle.pack ../../puddle
python pack.py small ../../program ../../puddle.pack https://example.com/puddle.pack ../../puddle-small
```

`PACK_PRESET=1` before `pack.py pack` packs in seconds, for a trial. `blood test` runs the tests.
