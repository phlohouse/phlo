#!/usr/bin/env bash
# Builds phlo for Linux and for a Mac out of PROJECT, and goes through the Linux one as a person
# would: install a version, make a project, update, remove the old version.
#
#     try.sh PROJECT FOLDER
#
# PROJECT is the one that tree.py takes. FOLDER is new, and keeps what was built.
set -euo pipefail

here=$(cd "$(dirname "$0")" && pwd)
project=$(realpath "$1")
mkdir "$2"
cd "$2"
folder=$PWD
export PACK_PRESET=${PACK_PRESET:-1}

step() { printf '\n== %s\n' "$*"; }
fail() {
    echo "failed: $*" >&2
    exit 1
}

step "Build"
for target in linux-x86_64 macos-arm64; do
    system=linux processor=amd64
    if [ $target = macos-arm64 ]; then system=darwin processor=arm64; fi
    (cd "$here" && CGO_ENABLED=0 GOOS=$system GOARCH=$processor go build -trimpath -ldflags="-s -w" -o "$folder/program-$target")
    python3 "$here/tree.py" "$project" $target "tree-$target" &
done
for job in $(jobs -p); do wait "$job"; done

step "Pack"
cp -al tree-linux-x86_64 newer
echo "# newer" | cat newer/site/phlo/__init__.py - >changed
mv changed newer/site/phlo/__init__.py
mkdir -p site/files
python3 -c 'import socket; s = socket.socket(); s.bind(("127.0.0.1", 0)); print(s.getsockname()[1])' >port
address=http://127.0.0.1:$(cat port)
put() { # tree, target, version
    python3 "$here/pack.py" pack "$1" "$2" "$3" "$address" "site/files/$3-$2.pack"
    python3 "$here/pack.py" small "program-$2" "site/files/$3-$2.pack" "$address/files/$3-$2.pack" "site/$3"
}
put tree-linux-x86_64 linux-x86_64 1.0.0
put newer linux-x86_64 2.0.0
put tree-macos-arm64 macos-arm64 1.0.0
python3 "$here/pack.py" whole program-linux-x86_64 site/files/1.0.0-linux-x86_64.pack single
cp -R site/2.0.0 site/latest
sed "s|@ADDRESS@|$address|" "$here/install" >site/install

python3 -m http.server "$(cat port)" --bind 127.0.0.1 --directory site >server.log 2>&1 &
server=$!
trap 'kill $server' EXIT
curl -fsS --retry 20 --retry-connrefused --retry-delay 1 -o /dev/null "$address/install"

mkdir home
export HOME=$folder/home SHELL=/bin/bash
# As on a machine without uv. No phlo that is there may answer.
PATH=$HOME/.phlo/bin:/usr/bin:/bin
unset VIRTUAL_ENV XDG_DATA_HOME PYTHONPATH
versions() { find "$HOME/.local/share/phlo" -mindepth 1 -maxdepth 1 -printf '%f\n' | cut -d- -f1 | sort | xargs; }

step "Install a version"
curl -fsSL "$address/install" | bash -s -- --version 1.0.0
[ "$(versions)" = 1.0.0 ] || fail "not version 1.0.0 but $(versions)"

step "Make a project"
cd "$HOME"
phlo init shop
(cd shop && phlo doctor)
# Which phlo runs in a shell that activated the project's environment.
activated() { (cd "$1" && bash -c '. .venv/bin/activate && command -v phlo'); }
[ "$(activated shop)" = "$HOME/shop/.venv/bin/phlo" ] || fail "activating shop gives $(activated shop)"

step "Update"
phlo self update
[ "$(versions)" = "1.0.0 2.0.0" ] || fail "the project's version is gone: $(versions)"
phlo init other
mv shop moved
for name in moved other; do
    (cd $name && phlo doctor)
    [ "$(activated $name)" = "$HOME/$name/.venv/bin/phlo" ] || fail "activating $name gives $(activated $name)"
done

step "Remove the version that no project uses"
rm -r moved
phlo self update
[ "$(versions)" = 2.0.0 ] || fail "the old version is still there: $(versions)"

step "Observatory, from the single file"
mkdir "$folder/home2"
export HOME=$folder/home2
"$folder/single" init shop
cd shop
"$folder/single" services add observatory
"$folder/single" services stop
step "Everything works"
