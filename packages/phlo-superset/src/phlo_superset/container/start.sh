#!/bin/sh
# Starts Superset, once it has the driver for the project's query engine.
set -e

# The image has no driver for Trino. It is installed into Superset's own folder, which stays,
# as Superset's own compose setup does; what is there is replaced when the versions change.
# phlo's own driver, for the other engines, is beside this file.
drivers=/app/superset_home/drivers
if [ "$(cat "$drivers/.phlo-pins" 2>/dev/null)" != "$SUPERSET_PYTHON_DRIVER" ]; then
  rm -rf "$drivers"
  # Nothing to install when phlo's own driver does it, as after a move from Trino.
  if [ -n "$SUPERSET_PYTHON_DRIVER" ]; then
    # Each word is a package.
    # shellcheck disable=SC2086
    uv pip install --quiet --no-deps --python /app/.venv/bin/python --target "$drivers" \
      $SUPERSET_PYTHON_DRIVER
    printf '%s\n' "$SUPERSET_PYTHON_DRIVER" >"$drivers/.phlo-pins"
  fi
fi

superset db upgrade
superset fab create-admin --username "$SUPERSET_ADMIN_USER" --firstname Admin --lastname User \
  --email "$SUPERSET_ADMIN_EMAIL" --password "$SUPERSET_ADMIN_PASSWORD" || true
superset init
exec superset run -h 0.0.0.0 -p 8088 --with-threads
