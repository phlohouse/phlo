#!/usr/bin/env bash
# Builds the program and lays out what it packs, for Linux and for a Mac, into FOLDER.
#
#     build.sh PROJECT FOLDER
#
# PROJECT is the one that tree.py takes.
set -euo pipefail

here=$(cd "$(dirname "$0")" && pwd)
project=$(realpath "$1")
folder=$(realpath "$2")

for target in linux-x86_64 macos-arm64; do
    system=linux processor=amd64
    if [ $target = macos-arm64 ]; then system=darwin processor=arm64; fi
    (cd "$here" && CGO_ENABLED=0 GOOS=$system GOARCH=$processor go build -trimpath -ldflags="-s -w" -o "$folder/program-$target")
    python3 "$here/tree.py" "$project" $target "$folder/tree-$target" &
done
for job in $(jobs -p); do wait "$job"; done
