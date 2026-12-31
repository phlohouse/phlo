#!/usr/bin/env bash
# Builds everything that a version of phlo needs to be downloaded, into FOLDER/files.
#
#     release.sh PROJECT FOLDER VERSION ADDRESS PACKS
#
# PROJECT is the one that tree.py takes. ADDRESS has a folder for each version and one called
# latest. PACKS is where the files will be, and stay.
set -euo pipefail

here=$(cd "$(dirname "$0")" && pwd)
project=$(realpath "$1") version=$3 address=$4 packs=$5
mkdir "$2"
folder=$(realpath "$2")
mkdir "$folder/files"

"$here/build.sh" "$project" "$folder"
cd "$folder/files"
for target in linux-x86_64 macos-arm64; do
    python3 "$here/pack.py" pack "../tree-$target" $target "$version" "$address" "phlo-$target.pack"
    python3 "$here/pack.py" small "../program-$target" "phlo-$target.pack" "$packs/phlo-$target.pack" .
    python3 "$here/pack.py" whole "../program-$target" "phlo-$target.pack" "phlo-$target-offline"
done
sed "s|@ADDRESS@|$address|" "$here/install" >install
sha256sum -- * >../SHA256SUMS
mv ../SHA256SUMS .
