#!/bin/sh
# phlo-api container bootstrap. In dev mode the mounted phlo workspace is
# installed editable so container code matches host sources; otherwise this
# script is a pass-through that hands off to the image CMD.
set -e

# Development Compose stacks can run with the host UID, which has no writable
# home directory in this image. Keep uv's transient cache in /tmp so editable
# provider installation can complete before the API starts.
export UV_CACHE_DIR="${UV_CACHE_DIR:-/tmp/phlo-uv-cache}"
mkdir -p "$UV_CACHE_DIR"

install_editable() {
    log_path="$1"
    shift
    # Install output goes to a log file so success stays quiet; the log is
    # printed only when the install fails. Dev containers run as the unprivileged
    # application user, so install into the writable temporary workspace rather
    # than the image's system site-packages. Every workspace package goes into
    # one resolution, so a package that depends on another unreleased one takes
    # it from the workspace instead of looking for it on the index.
    if ! uv pip install --target "$DEV_INSTALL_ROOT/site-packages" --reinstall "$@" >"$log_path" 2>&1; then
        cat "$log_path"
        exit 1
    fi
}

PHLO_DEV_ROOT="${PHLO_DEV_ROOT:-/opt/phlo-dev}"

if [ "$PHLO_DEV_MODE" = "true" ] && [ -f "$PHLO_DEV_ROOT/pyproject.toml" ]; then
    echo "Dev mode: installing local phlo workspace packages..."
    # The development workspace is mounted read-only; setuptools needs to
    # write egg-info during editable installation, so install writable copies.
    DEV_INSTALL_ROOT="$(mktemp -d "${TMPDIR:-/tmp}/phlo-dev-install.XXXXXX")"
    mkdir -p "$DEV_INSTALL_ROOT/packages"
    mkdir -p "$DEV_INSTALL_ROOT/site-packages"
    # phlo-api's own provider dependencies, so they match the workspace phlo.
    packages="phlo-postgres phlo-pandera phlo-api"
    if [ -n "${PHLO_CATALOG_URL:-}" ] && [ -f "$PHLO_DEV_ROOT/packages/phlo-catalog-plugin/pyproject.toml" ]; then
        packages="$packages phlo-catalog-plugin"
    fi
    # Extras of phlo-api itself, as opposed to provider packages.
    api_extras=""
    for extra in $(printf '%s' "${PHLO_API_EXTRAS:-}" | tr ',' ' '); do
        case "$extra" in
            azure|clickhouse|dagster|dlt|duckdb|ducklake|files|fivetran|gcs|grafana|iceberg|lineage|loki|minio|nessie|prometheus|rustfs|s3|sling|transform|trino) packages="$packages phlo-$extra" ;;
            # ClickStack's provider depends on the exporter package, which must
            # come from the workspace too, so it is installed first.
            clickstack) packages="$packages phlo-otel phlo-clickstack" ;;
            notebooks) api_extras="${api_extras:+$api_extras,}$extra" ;;
            *) echo "Unsupported API provider extra: $extra" >&2; exit 1 ;;
        esac
    done
    export PYTHONPATH="$PHLO_DEV_ROOT/src:$DEV_INSTALL_ROOT/site-packages:${PYTHONPATH:-/app}"
    # Workspace paths hold no spaces, so a plain word list carries the arguments
    # and leaves "$@" (the image command) untouched.
    install_args=""
    for package in $packages; do
        if [ -f "$PHLO_DEV_ROOT/packages/$package/pyproject.toml" ]; then
            cp -R "$PHLO_DEV_ROOT/packages/$package" "$DEV_INSTALL_ROOT/packages/"
            chmod -R u+w "$DEV_INSTALL_ROOT/packages/$package"
            requirement="$DEV_INSTALL_ROOT/packages/$package"
            if [ "$package" = "phlo-api" ] && [ -n "$api_extras" ]; then
                requirement="${requirement}[${api_extras}]"
            fi
            install_args="$install_args -e $requirement"
            # Live sources shadow the copied build tree and installed distributions.
            export PYTHONPATH="$PHLO_DEV_ROOT/packages/$package/src:$PYTHONPATH"
        fi
    done
    if [ -n "$install_args" ]; then
        # shellcheck disable=SC2086
        install_editable /tmp/phlo-workspace-package-install.log $install_args
    fi
fi

# Generated stacks pair the API with a read-only preview Trino; make its TLS
# certificate and passwords before the API starts, so both agree on them.
if [ -n "${PHLO_V1_PREVIEW_STATE_DIR:-}" ]; then
    if ! python -m phlo_api.preview_bootstrap; then
        echo "The Query page stays unavailable until the preview setup above is fixed." >&2
    fi
fi

exec "$@"
