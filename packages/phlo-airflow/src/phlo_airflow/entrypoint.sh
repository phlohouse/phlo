#!/bin/bash
# Phlo Airflow entrypoint (api-server, scheduler and dag-processor share it).
# Installs the mounted project, prepares Airflow, then drops privileges.

set -eo pipefail

# Lock-aware image builds install the locked dependency set into
# /opt/phlo-project-venv (PATH already prefers it); installs for the mounted
# project must land in that venv rather than the system interpreter.
if [ -d /opt/phlo-project-venv ]; then
    uv_target=(--python /opt/phlo-project-venv/bin/python)
    dev_python=/opt/phlo-project-venv/bin/python
else
    uv_target=(--system)
    dev_python=python
fi

if [ "$(id -u)" -ne 0 ]; then
    echo "Airflow bootstrap must start as root so it can install mounted project dependencies." >&2
    exit 1
fi

# Trust extra certificate authorities, such as a corporate TLS-inspecting proxy,
# placed in the project's .phlo/certs/ as PEM files named *.crt.
if compgen -G "/app/.phlo/certs/*.crt" > /dev/null; then
    mkdir -p /usr/local/share/ca-certificates/phlo
    cp /app/.phlo/certs/*.crt /usr/local/share/ca-certificates/phlo/
    update-ca-certificates > /dev/null
    export SSL_CERT_FILE=/etc/ssl/certs/ca-certificates.crt
    export REQUESTS_CA_BUNDLE=/etc/ssl/certs/ca-certificates.crt
    echo "Trusting extra certificate authorities from .phlo/certs"
fi

# If dev mode is enabled, sync dependencies from mounted pyproject.toml
if [ "$PHLO_DEV_MODE" = "true" ] && [ -f /opt/phlo-dev/pyproject.toml ]; then
    echo "Dev mode: syncing dependencies from pyproject.toml..."
    # Install phlo into the target Python environment, degrading through weaker
    # install modes (defaults extra -> editable -> non-editable). A total
    # failure only warns rather than aborting bootstrap.
    # The phlo extras the mounted project depends on (phlo[ducklake] for the local
    # stack); a project that names none gets the default stack.
    phlo_extras="$(python - <<'PY'
import re
import tomllib

try:
    with open("/app/pyproject.toml", "rb") as project_file:
        dependencies = tomllib.load(project_file).get("project", {}).get("dependencies", [])
except OSError:
    dependencies = []
extras = []
for dependency in dependencies:
    match = re.match(r"\s*phlo\s*\[([^\]]*)\]", dependency, re.IGNORECASE)
    if match:
        extras.extend(e.strip() for e in match.group(1).split(",") if e.strip())
print(",".join(dict.fromkeys(extras)) or "lakehouse-core,airflow")
PY
)"
    cd /opt/phlo-dev
    uv pip install "${uv_target[@]}" -e ".[${phlo_extras}]" 2>/dev/null || \
      uv pip install "${uv_target[@]}" -e . 2>/dev/null || \
      uv pip install "${uv_target[@]}" . || \
      echo "Warning: Could not sync dependencies"
    cd /opt/airflow
    echo "Dev mode: dependencies synced"
fi

# Optionally install extra local packages in dev mode
if [ "$PHLO_DEV_MODE" = "true" ] && [ -n "${PHLO_CATALOG_URL:-}" ] && [ -d /opt/phlo-dev/packages/phlo-catalog-plugin ]; then
    PHLO_DEV_EXTRA_PACKAGES="${PHLO_DEV_EXTRA_PACKAGES:+$PHLO_DEV_EXTRA_PACKAGES,}phlo-catalog-plugin"
fi
if [ "$PHLO_DEV_MODE" = "true" ] && [ -n "$PHLO_DEV_EXTRA_PACKAGES" ]; then
    echo "Dev mode: installing extra packages: $PHLO_DEV_EXTRA_PACKAGES"
    # One install for every package resolves once and builds the editable
    # packages in parallel (one install per package took about a second each).
    # If that fails, install them one at a time so one bad package only warns.
    # uv rebuilds a requested editable package on every install (about a
    # second each, on every container start). Code changes reach an editable
    # install without one, so a package already installed editable from the
    # same folder is skipped until its pyproject.toml (dependencies, entry
    # points) changes.
    dev_site_packages="$("$dev_python" -c 'import sysconfig; print(sysconfig.get_paths()["purelib"])')"
    current_editables="$("$dev_python" - /opt/phlo-dev/packages "$dev_site_packages" <<'PY'
import json
import sys
from pathlib import Path
from urllib.parse import unquote, urlparse

packages, site_packages = Path(sys.argv[1]), Path(sys.argv[2])
for record in site_packages.glob("*.dist-info/direct_url.json"):
    try:
        direct = json.loads(record.read_text())
        source = Path(unquote(urlparse(direct["url"]).path))
        current = (source / "pyproject.toml").stat().st_mtime <= record.stat().st_mtime
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        continue
    if direct.get("dir_info", {}).get("editable") and source.parent == packages and current:
        print(source.name)
PY
)"
    extra_requirements=()
    for pkg in ${PHLO_DEV_EXTRA_PACKAGES//,/ }; do
        if [ -z "$pkg" ]; then
            continue
        fi
        local_path="/opt/phlo-dev/packages/$pkg"
        if [ -d "$local_path" ] && grep -qxF -- "$pkg" <<< "$current_editables"; then
            continue
        elif [ -d "$local_path" ]; then
            extra_requirements+=(-e "$local_path")
        else
            extra_requirements+=("$pkg")
        fi
    done
    if [ "${#extra_requirements[@]}" -eq 0 ]; then
        echo "Dev mode: extra packages already installed"
    elif uv pip install "${uv_target[@]}" "${extra_requirements[@]}"; then
        for pkg in ${PHLO_DEV_EXTRA_PACKAGES//,/ }; do
            current_editables+=$'\n'"$pkg"
        done
    else
        for pkg in ${PHLO_DEV_EXTRA_PACKAGES//,/ }; do
            if [ -z "$pkg" ]; then
                continue
            fi
            local_path="/opt/phlo-dev/packages/$pkg"
            if [ -d "$local_path" ] && grep -qxF -- "$pkg" <<< "$current_editables"; then
                continue
            elif [ -d "$local_path" ]; then
                if uv pip install "${uv_target[@]}" -e "$local_path"; then
                    current_editables+=$'\n'"$pkg"
                else
                    echo "Warning: Could not install $pkg"
                fi
            else
                uv pip install "${uv_target[@]}" "$pkg" || echo "Warning: Could not install $pkg"
            fi
        done
    fi
fi

# Install the mounted user project so workflow imports and project dependencies
# are available before Airflow parses the DAG file.
# A restarted container keeps what it installed, so it skips the install (and
# the package index) until the project's dependency files change.
project_install_marker=/var/lib/phlo-project-installed
project_install_digest=""
if [ -f /app/pyproject.toml ]; then
    # uv.lock is optional; pipefail must not abort when it is absent.
    project_install_digest="$( { cat /app/pyproject.toml; cat /app/uv.lock 2>/dev/null || true; } | sha256sum | cut -d' ' -f1)"
fi
if [ -n "$project_install_digest" ] && [ "$PHLO_DEV_MODE" != "true" ] \
    && [ "$(cat "$project_install_marker" 2>/dev/null)" = "$project_install_digest" ]; then
    echo "Mounted Phlo project unchanged; skipping install"
elif [ -f /app/pyproject.toml ]; then
    echo "Installing mounted Phlo project..."
    # A generated project can declare an optional Phlo capability after the
    # stack has started (for example, phlo-pandera after creating an ingestion
    # workflow). Resolve only those direct workspace dependencies rather than
    # installing every package under /opt/phlo-dev.
    project_local_packages="$(python - <<'PY'
import re
import tomllib

with open("/app/pyproject.toml", "rb") as project_file:
    dependencies = tomllib.load(project_file).get("project", {}).get("dependencies", [])

for dependency in dependencies:
    match = re.match(r"[A-Za-z0-9][A-Za-z0-9._-]*", dependency)
    if match:
        name = match.group(0).lower()
        if name.startswith("phlo-"):
            print(name)
PY
)"
    while IFS= read -r package; do
        if [ -z "$package" ]; then
            continue
        fi
        local_path="/opt/phlo-dev/packages/$package"
        # Dev mode installed it editable above (or on an earlier start).
        if [ -d "$local_path" ] && grep -qxF -- "$package" <<< "${current_editables:-}"; then
            continue
        elif [ -d "$local_path" ]; then
            echo "Installing declared local package: $package"
            uv pip install "${uv_target[@]}" -e "$local_path"
        fi
    done <<< "$project_local_packages"
    # uv reads the mounted project's [tool.uv] configuration from its working
    # directory, not from the absolute editable target. Lock-aware builds keep
    # the locked dependency graph authoritative: install the project package
    # itself without re-resolving its dependencies.
    if [ -d /opt/phlo-project-venv ]; then
        (cd /app && uv pip install "${uv_target[@]}" --no-deps -e .)
    elif [ -f /tmp/phlo-url-requirements.txt ]; then
        (cd /app && uv pip install "${uv_target[@]}" --requirement /tmp/phlo-url-requirements.txt -e .)
    else
        (cd /app && uv pip install "${uv_target[@]}" -e .)
    fi
    echo "$project_install_digest" > "$project_install_marker"
    echo "Mounted Phlo project installed"
fi

# Development stacks mount the complete repository. Make the mounted source of
# each installed package importable even when the pinned runtime image runs as
# the unprivileged user and therefore cannot perform a system-wide editable
# install. Only installed packages: a package the project does not use would
# otherwise load its plugins (and warn that they are not configured) in every
# task, which neither a real install nor the Dagster stack does.
if [ "$PHLO_DEV_MODE" = "true" ] && [ -d /opt/phlo-dev ]; then
    installed_packages="$("$dev_python" - <<'PY' 2>/dev/null || true
import importlib.metadata

for dist in importlib.metadata.distributions():
    name = (dist.metadata["Name"] or "").lower().replace("_", "-")
    if name.startswith("phlo-"):
        print(name)
PY
)"
    for source_dir in /opt/phlo-dev/src /opt/phlo-dev/packages/*/src; do
        if [ ! -d "$source_dir" ]; then
            continue
        fi
        if [ "$source_dir" != /opt/phlo-dev/src ]; then
            package="$(basename "$(dirname "$source_dir")")"
            if ! grep -qx "$package" <<< "$installed_packages"; then
                continue
            fi
        fi
        export PYTHONPATH="$source_dir${PYTHONPATH:+:$PYTHONPATH}"
    done
fi

# Run from the mounted project root when available. User workflows often read
# local files relative to the project (for example data/*.csv), while
# AIRFLOW_HOME remains /opt/airflow for Airflow's own files.
if [ -n "$PHLO_PROJECT_PATH" ] && [ -d "$PHLO_PROJECT_PATH" ]; then
    cd "$PHLO_PROJECT_PATH"
fi

# Airflow's metadata database lives next to phlo's in the stack's PostgreSQL.
# The API server creates and migrates it; the scheduler and DAG processor start
# after it is healthy.
mkdir -p "${AIRFLOW_HOME:-/opt/airflow}" "${AIRFLOW_HOME:-/opt/airflow}/logs"
# Connections and variables are encrypted with a key derived from the
# generated AIRFLOW_SECRET (a Fernet key must be 32 url-safe base64 bytes).
if [ -z "${AIRFLOW__CORE__FERNET_KEY:-}" ] && [ -n "${AIRFLOW_SECRET:-}" ]; then
    AIRFLOW__CORE__FERNET_KEY="$(python -c 'import base64, hashlib, os; print(base64.urlsafe_b64encode(hashlib.sha256(("phlo-airflow-fernet:" + os.environ["AIRFLOW_SECRET"]).encode()).digest()).decode())')"
    export AIRFLOW__CORE__FERNET_KEY
fi
if [ -z "${AIRFLOW__API_AUTH__JWT_SECRET:-}" ] && [ -n "${AIRFLOW_SECRET:-}" ]; then
    export AIRFLOW__API_AUTH__JWT_SECRET="$AIRFLOW_SECRET"
fi
if [ -z "${AIRFLOW__API_AUTH__JWT_SECRET:-}" ]; then
    echo "AIRFLOW_SECRET is not set; run phlo services init to generate it." >&2
    exit 1
fi
if [ "${PHLO_AIRFLOW_ROLE:-}" = "api-server" ]; then
    python -m phlo_airflow.bootstrap create-database
    airflow db migrate
fi

# Signal that the bootstrap work is complete before the container drops
# privileges and starts Airflow. The host CLI waits for this marker.
touch /tmp/phlo-airflow-ready

# Drop privileges after the one-time bootstrap. Linux development stacks retain
# their host-owned project files; other stacks use the image's phlo account.
runtime_user="phlo"
runtime_home="/var/lib/phlo-runtime"
if [ -n "${PHLO_RUNTIME_UID:-}" ] && [ -n "${PHLO_RUNTIME_GID:-}" ]; then
    runtime_user="${PHLO_RUNTIME_UID}:${PHLO_RUNTIME_GID}"
    # Airflow asks for the running user's name (getpass.getuser), which fails
    # for a host uid the image has no account for. Give that uid an account.
    if ! getent passwd "$PHLO_RUNTIME_UID" > /dev/null; then
        echo "phlo-host:x:${PHLO_RUNTIME_UID}:${PHLO_RUNTIME_GID}:phlo host user:${runtime_home}:/usr/sbin/nologin" >> /etc/passwd
    fi
fi
# Numeric runtime users do not have a passwd entry, so gosu resets HOME to "/"
# when dropping privileges. Prepare an identity-owned home before the privilege
# drop rather than sharing /tmp with root bootstrap or exec processes, and pass
# it through explicitly.
mkdir -p "$runtime_home"
chown "$runtime_user" "$runtime_home"
chown -R "$runtime_user" "${AIRFLOW_HOME:-/opt/airflow}"
chmod 700 "$runtime_home"
# The root bootstrap above writes into the mounted project (the editable
# install's *.egg-info, uv's cache under .phlo). Hand what it left back to the
# host identity, or the host user's next install or run cannot write there.
# -xdev stays off nested mounts such as read-only secrets.
if [ -n "${PHLO_RUNTIME_UID:-}" ] && [ -n "$PHLO_PROJECT_PATH" ] && [ -d "$PHLO_PROJECT_PATH" ]; then
    find "$PHLO_PROJECT_PATH" -xdev -user 0 -print0 2>/dev/null \
        | xargs -0 -r chown -h "$runtime_user" 2>/dev/null || true
fi
exec gosu "$runtime_user" env HOME="$runtime_home" "$@"
