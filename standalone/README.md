# phlo without installing anything first

A trial of phlo as a program of its own. It is written in [Blood](https://blood-lang.org) and comes in two sizes:

- The single file has everything packed at its end: Python, phlo and its packages, the SQL engine, PostgreSQL, Observatory and uv. It needs no internet.
- The launcher is under 1 MB. It downloads the same pack the first time and checks its SHA-256.

Both are called `phlo` and work the same way:

```bash
phlo init shop --template online-shop
cd shop
phlo services add observatory
phlo packages install phlo-files
```

`install` is an installer in the style of `curl -fsSL ADDRESS/install | bash`. It puts the launcher into `~/.phlo/bin`, lets it download and unpack everything with a progress bar, and adds that folder to the PATH of the shell. `--version 0.21.0` picks a version instead of the latest. `install --binary PATH` does the same with the single file and no internet, and `--no-modify-path` leaves the shell alone. To remove phlo, delete `~/.phlo` and `~/.local/share/phlo` and the line in the shell's settings.

`phlo self update` replaces the program with the newest one. It fetches the launcher from the address that is in the pack, lets it download and unpack its own pack, and only then puts it in place of the old one, so nothing changes when a step fails. The single file becomes the launcher when it updates. Projects keep the phlo that they have, and `phlo upgrade` upgrades one. A new version makes hard links to the files that it has in common with the one before, so it takes only the space of what changed: 11 MB instead of 1 GB in a trial with a newer phlo. The old version stays as long as a project uses its Python, and `phlo self update` removes it after that. `projects.txt` in each version says which projects to look at.

The pack is unpacked once, into `~/.local/share/phlo`. Right after that, `warm.py` does what the first command would otherwise wait for. `phlo init` gives a new puddle a `.venv` made of hard links to that folder. Every other command goes to the phlo in the project's own `.venv`, or outside a project to the phlo in the pack.

Nobody needs to install or type uv. phlo uses the one in the pack to install packages. For people who want it, `phlo init` also puts it in `~/.local/bin` if the machine has none.

The project is an ordinary uv project, and nothing in it knows about this program. `uv run phlo` runs the same phlo, and so does `phlo` in an activated `.venv`. In a project that was made another way, this program runs the phlo that the project has. If the project's folder was moved or copied, it gives the programs in `.venv` their new path. If the project has no `.venv` yet, it makes one, with uv where the pack is not enough. A puddle with dbt needs a little more than the pack has, and a pond or a lake much more, so uv downloads the rest.

## State

It is built and tried on Linux (x86-64) and on a Mac with Apple silicon. macOS refuses a copy that a browser downloaded, because it is not signed with an Apple Developer ID; one that `curl` downloaded runs. `codesign` does not accept a program with a pack at its end, so only the small one could be signed as it is.

Blood 0.0.28 is "pre-alpha", and its authors say not to use its cryptography in production. For that reason the program leaves downloads to `curl`, and uses Blood's own SHA-256 only to check the pack.

The same program in Go is in `go/`, to compare the two. `CGO_ENABLED=0 GOOS=darwin GOARCH=arm64 go build -trimpath -ldflags="-s -w"` builds it for a Mac on any machine, and `pack.py` takes it in place of the Blood one.

## Build it

This needs Blood 0.0.28, clang, `strip` and uv (on a Mac also `codesign`), and the uv on PATH goes into the pack. The project has to be named `phlo-project`, since the program looks for that name in the lock.

```bash
uvx --python 3.13 --managed-python --from "phlo[puddle] @ git+https://github.com/phlohouse/phlo@main" phlo init phlo-project
cd phlo-project
uv sync --managed-python --python 3.13
uv run phlo services add observatory
uv run phlo services stop
cd ../phlo/standalone

BLOOD_CPU=generic blood build -o ../../program
python tree.py ../../phlo-project ../../tree
python pack.py pack ../../tree 0.21.0-dev https://example.com ../../phlo.pack
python pack.py whole ../../program ../../phlo.pack ../../single/phlo
python pack.py small ../../program ../../phlo.pack https://example.com/0.21.0-dev/phlo-linux-x86_64.pack ../../launcher
```

`https://example.com` has `install`, a folder for each version with its launchers, and `latest` with the newest ones, where `phlo self update` looks. `@ADDRESS@` in `install` is to be replaced by it. The launchers are called `phlo-linux-x86_64` and `phlo-macos-arm64`. The pack can be anywhere else that takes large files, but has to stay there unchanged, because its launcher knows its address and SHA-256. `PHLO_INSTALL_ADDRESS` names another place for a trial, for `install` and for `phlo self update`.

`PACK_PRESET=1` before `pack.py pack` packs in seconds, for a trial. `blood test` runs the tests.
