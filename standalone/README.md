# phlo without installing anything first

phlo as a program of its own. It is written in Go and comes in two sizes:

- The single file has everything packed at its end: Python, phlo and its packages, the SQL engine, PostgreSQL, Observatory and uv. It needs no internet.
- The launcher is 2 MB. It downloads the same pack the first time and checks its SHA-256.

Both are called `phlo` and work the same way:

```bash
phlo init shop --template online-shop
cd shop
phlo services add observatory
phlo packages install phlo-files
```

`install` is what `curl -fsSL https://phlohouse.com/install | bash` runs. It puts the launcher into `~/.phlo/bin`, lets it download and unpack everything with a progress bar, and adds that folder to the PATH of the shell. `--version 0.21.0` picks a version instead of the latest. `install --binary PATH` does the same with the single file and no internet, and `--no-modify-path` leaves the shell alone. To remove phlo, delete `~/.phlo` and `~/.local/share/phlo` and the line in the shell's settings.

`phlo self update` replaces the program with the newest one. It fetches the launcher from the address that is in the pack, lets it download and unpack its own pack, and only then puts it in place of the old one, so nothing changes when a step fails. The single file becomes the launcher when it updates. Projects keep the phlo that they have, and `phlo upgrade` upgrades one. A new version makes hard links to the files that it has in common with the one before, so it takes only the space of what changed: 11 MB instead of 1 GB in a trial with a newer phlo. The old version stays as long as a project uses its Python, and `phlo self update` removes it after that. `projects.txt` in each version says which projects to look at.

The pack is unpacked once, into `~/.local/share/phlo`. Right after that, `warm.py` does what the first command would otherwise wait for. `phlo init` gives a new puddle a `.venv` made of hard links to that folder. Every other command goes to the phlo in the project's own `.venv`, or outside a project to the phlo in the pack.

Nobody needs to install or type uv. phlo uses the one in the pack to install packages. For people who want it, `phlo init` also puts it in `~/.local/bin` if the machine has none.

The project is an ordinary uv project, and nothing in it knows about this program. `uv run phlo` runs the same phlo, and so does `phlo` in an activated `.venv`. In a project that was made another way, this program runs the phlo that the project has. If the project's folder was moved or copied, it gives the programs in `.venv` their new path. If the project has no `.venv` yet, it makes one, with uv where the pack is not enough. A puddle with dbt needs a little more than the pack has, and a pond or a lake much more, so uv downloads the rest.

## State

It is tried on Linux (x86-64) and on a Mac with Apple silicon. macOS refuses a copy that a browser downloaded, because it is not signed with an Apple Developer ID; one that `curl` downloaded runs. `codesign` does not accept a program with a pack at its end, so only the launcher could be signed as it is.

The program uses only Go's standard library, which has no LZMA, so `lzma.go` unpacks it. Downloads are left to `curl`, which knows the proxies and certificates of the machine and keeps the program 4 MB smaller.

## Publish it

Each release of phlo ends with it (`release-promotion.yml` calls `standalone.yml`). `release.sh` packs the packages that are on PyPI by then, and the files become the GitHub release `program-<version>`: the packs, the launchers, the single files (`-offline`), the installer and `SHA256SUMS`. phlohouse.com gets the installer and the launchers from there. Published files never change, because each launcher knows the SHA-256 of its pack.

To try a change to this, run **Standalone phlo** by hand on its branch, with a version such as `0.21.0-preview.1` and without "publish". It builds everything and leaves a draft release without the packs, for you to delete.

## Build it

Both versions are built on Linux. This needs Go, uv, curl and `strip`. The project has to be named `phlo-project`, since the program looks for that name in the lock.

```bash
uvx --python 3.13 --managed-python --from "phlo[puddle] @ git+https://github.com/phlohouse/phlo@main" phlo init phlo-project
cd phlo-project
uv sync --managed-python --python 3.13
uv run phlo services add observatory
uv run phlo services stop
cd ../phlo/standalone

CGO_ENABLED=0 GOOS=darwin GOARCH=arm64 go build -trimpath -ldflags="-s -w" -o ../../program
python tree.py ../../phlo-project macos-arm64 ../../tree
python pack.py pack ../../tree macos-arm64 0.21.0-dev https://example.com ../../phlo.pack
python pack.py whole ../../program ../../phlo.pack ../../single
python pack.py small ../../program ../../phlo.pack https://example.com/0.21.0-dev/phlo-macos-arm64.pack ../../launcher
```

For Linux it is `GOOS=linux GOARCH=amd64` and `linux-x86_64`. `tree.py` downloads Python, the packages, the SQL engine and DuckDB's extensions for that system. Only the packages that come from Git are taken from the project, and those have no programs in them.

`https://example.com` has `install`, a folder for each version with its launchers, and `latest` with the newest ones, where `phlo self update` looks. `@ADDRESS@` in `install` is to be replaced by it. The launchers are called `phlo-linux-x86_64` and `phlo-macos-arm64`. The pack can be anywhere else that takes large files, but has to stay there unchanged, because its launcher knows its address and SHA-256. `PHLO_INSTALL_ADDRESS` names another place for a trial, for `install` and for `phlo self update`.

`try.sh` builds both, installs the Linux one from a local server, makes projects, updates and cleans up. CI runs it for each change here (`.github/workflows/standalone.yml`). It packs with `PACK_PRESET=1`, which takes seconds instead of minutes.
