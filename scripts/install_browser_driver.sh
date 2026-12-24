#!/usr/bin/env bash
# Install the browser driver that acceptance scripts use, with a browser for it.
# This is tooling for a job that is thrown away, not a dependency of phlo.
#
# GitHub's x64 and Mac runners already have Chrome. Installing another one also fetched 70 MB of
# fonts from the Ubuntu mirror, which once took 18 of a job's 25 minutes.
set -euo pipefail

here="${BASH_SOURCE[0]%/*}"
if [ "$(uname -s)" = "Darwin" ]; then
  browser="/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
elif [ "$HOSTTYPE" = "aarch64" ]; then
  "$here/retry.sh" sudo apt-get update
  "$here/retry.sh" sudo apt-get install --yes libnss3-tools
  "$here/retry.sh" npx --yes playwright@1.65.1 install --with-deps chromium
  browser="$(find "$HOME/.cache/ms-playwright" -path '*/chrome-linux*/chrome' -type f -perm -u+x | head -n 1)"
else
  browser="$(command -v google-chrome || true)"
fi
if [ ! -x "$browser" ]; then
  echo "::error::This runner has no browser for the acceptance checks" >&2
  exit 1
fi
"$browser" --version
echo "AGENT_BROWSER_EXECUTABLE_PATH=$browser" >> "$GITHUB_ENV"
"$here/retry.sh" npm install --global agent-browser@0.38.1
