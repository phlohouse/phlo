#!/usr/bin/env bash
# Run a command up to three times, for steps that one dropped connection can end.
# Only wrap commands that fail because of the network, never a check whose answer matters.
set -uo pipefail

for attempt in 1 2 3; do
  "$@" && exit 0
  status=$?
  if [ "$attempt" -lt 3 ]; then
    echo "::warning::Attempt $attempt failed with status $status; trying again" >&2
    sleep "${RETRY_DELAY_SECONDS:-10}"
  fi
done
exit "$status"
