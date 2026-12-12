# Native transform releases target GNU libc, matching the Dagster runtime.
FROM python:3.12-slim@sha256:a6e34c598f2467ed0e9a8d349809fcd8b5c603269512df273a0bb1784edc11b1 AS phlo-build-context

WORKDIR /opt/phlo-build-context

ARG PHLO_TRANSFORM_BINARY=
ARG PHLO_TRANSFORM_SHA256=

COPY . .
RUN set -eux; \
    if [ -f entrypoint.sh ]; then entrypoint=entrypoint.sh; else entrypoint=phlo-api/entrypoint.sh; fi; \
    install -m 0755 "$entrypoint" /opt/phlo-build-context/phlo-api-entrypoint.sh; \
    mkdir -p /opt/phlo-build-context/wheelhouse /opt/phlo-build-context/certs /opt/phlo-native; \
    if [ -n "$PHLO_TRANSFORM_BINARY" ]; then \
        test -n "$PHLO_TRANSFORM_SHA256"; \
        printf '%s  %s\n' "$PHLO_TRANSFORM_SHA256" "$PHLO_TRANSFORM_BINARY" > /tmp/phlo-transform.sha256; \
        sha256sum -c /tmp/phlo-transform.sha256; \
        install -m 0755 "$PHLO_TRANSFORM_BINARY" /opt/phlo-native/phlo-transform; \
    fi

# phlo-transform's native engine, compiled from a pinned source revision when a
# project installs phlo-transform (`phlo services init` sets PHLO_TRANSFORM_REF
# from the installed package). Built on the runtime's own base image so the
# binary matches its glibc. Without the argument the stage is an empty
# directory and costs nothing.
FROM python:3.12-slim@sha256:a6e34c598f2467ed0e9a8d349809fcd8b5c603269512df273a0bb1784edc11b1 AS phlo-transform-build

ARG PHLO_TRANSFORM_REF=""
ARG PHLO_TRANSFORM_REPOSITORY="https://github.com/phlohouse/phlo-transform"
ARG PHLO_TRANSFORM_RUST_TOOLCHAIN="1.93.0"

COPY --from=phlo-build-context /opt/phlo-build-context/certs/ /usr/local/share/ca-certificates/phlo/
SHELL ["/bin/bash", "-o", "pipefail", "-c"]
# hadolint ignore=DL3008
RUN set -eux; \
    mkdir -p /opt/phlo-transform/bin; \
    if [ -n "$PHLO_TRANSFORM_REF" ]; then \
        [[ "$PHLO_TRANSFORM_REF" =~ ^[0-9a-f]{40}$ ]] || { echo "PHLO_TRANSFORM_REF must be a full commit SHA, got: $PHLO_TRANSFORM_REF" >&2; exit 1; }; \
        apt-get update; \
        apt-get install --yes --no-install-recommends build-essential ca-certificates curl git pkg-config; \
        update-ca-certificates; \
        export SSL_CERT_FILE=/etc/ssl/certs/ca-certificates.crt CARGO_HOME=/opt/cargo RUSTUP_HOME=/opt/rustup; \
        curl --proto '=https' --tlsv1.2 -sSf https://sh.rustup.rs \
            | sh -s -- -y --no-modify-path --profile minimal --default-toolchain "$PHLO_TRANSFORM_RUST_TOOLCHAIN"; \
        git init -q /tmp/phlo-transform; \
        git -C /tmp/phlo-transform fetch -q --depth 1 "$PHLO_TRANSFORM_REPOSITORY" "$PHLO_TRANSFORM_REF"; \
        git -C /tmp/phlo-transform checkout -q FETCH_HEAD; \
        /opt/cargo/bin/cargo install --locked --path /tmp/phlo-transform/crates/phlo-transform-cli --root /opt/phlo-transform; \
        /opt/phlo-transform/bin/phlo-transform --version; \
    fi

FROM python:3.12-slim@sha256:a6e34c598f2467ed0e9a8d349809fcd8b5c603269512df273a0bb1784edc11b1 AS runtime

WORKDIR /app

ARG PHLO_VERSION=
ARG PHLO_API_VERSION=
ARG PHLO_WHEELHOUSE=
ARG PHLO_API_EXTRAS=dagster,dlt,iceberg,nessie,trino

ENV PHLO_API_EXTRAS=${PHLO_API_EXTRAS}

RUN python -c 'import os; extras = set(filter(None, os.environ["PHLO_API_EXTRAS"].split(","))); unknown = extras - {"azure", "clickhouse", "clickstack", "dagster", "dlt", "duckdb", "ducklake", "files", "fivetran", "gcs", "grafana", "iceberg", "lineage", "loki", "minio", "nessie", "notebooks", "prometheus", "rustfs", "s3", "sling", "transform", "trino"}; assert not unknown, f"Unsupported API provider extras: {sorted(unknown)}"'

# Extra certificate authorities (for example a corporate TLS-inspecting proxy)
# come from the project's .phlo/certs/*.crt; the directory is usually empty.
COPY --from=phlo-build-context /opt/phlo-build-context/certs/ /usr/local/share/ca-certificates/phlo/
ENV SSL_CERT_FILE=/etc/ssl/certs/ca-certificates.crt \
    REQUESTS_CA_BUNDLE=/etc/ssl/certs/ca-certificates.crt \
    PIP_CERT=/etc/ssl/certs/ca-certificates.crt

# Match the existing GNU-native provider runtime rather than relying on musl shims.
# Apply Debian fixes even when the digest-pinned base predates them.
# hadolint ignore=DL3008
RUN apt-get update \
    && apt-get upgrade --no-install-recommends --yes \
    && apt-get install -y --no-install-recommends ca-certificates gcc libc6-dev \
    && rm -rf /var/lib/apt/lists/* \
    && update-ca-certificates \
    && pip install --no-cache-dir \
        "setuptools==83.0.0" \
        "wheel==0.47.0" \
        "uv==0.13.4"

COPY --from=phlo-build-context /opt/phlo-build-context/wheelhouse /opt/phlo-wheelhouse

# Phlo currently pins the unpublished observe packages by URL. uv requires
# transitive URL dependencies to be repeated as direct installation inputs.
# Keep the if block outside an && chain, which would disable set -e inside it.
# Dependencies resolve with if-necessary-or-explicit: some extras pull in
# packages that only publish pre-releases (OpenTelemetry semantic conventions).
RUN set -eux; \
    PHLO_REQUIREMENT="phlo"; \
    if [ -n "$PHLO_VERSION" ]; then PHLO_REQUIREMENT="phlo==$PHLO_VERSION"; fi; \
    PHLO_API_REQUIREMENT="phlo-api"; \
    if [ -n "${PHLO_API_EXTRAS:-}" ]; then PHLO_API_REQUIREMENT="phlo-api[$PHLO_API_EXTRAS]"; fi; \
    if [ -n "$PHLO_API_VERSION" ]; then PHLO_API_REQUIREMENT="$PHLO_API_REQUIREMENT==$PHLO_API_VERSION"; fi; \
    if [ -n "$PHLO_WHEELHOUSE" ]; then \
        test -d /opt/phlo-wheelhouse; \
        uv pip install --system --no-index --no-deps --reinstall --find-links /opt/phlo-wheelhouse "$PHLO_REQUIREMENT" "$PHLO_API_REQUIREMENT"; \
        python -c 'import importlib.metadata as md; print("\n".join(r.split(";", 1)[0].strip() for r in (md.metadata("phlo").get_all("Requires-Dist") or []) if " @ " in r))' > /tmp/phlo-url-requirements.txt; \
        uv pip install --system --prerelease if-necessary-or-explicit --find-links /opt/phlo-wheelhouse --requirement /tmp/phlo-url-requirements.txt "$PHLO_REQUIREMENT" "$PHLO_API_REQUIREMENT"; \
        uv pip install --system --no-index --no-deps --reinstall --find-links /opt/phlo-wheelhouse "$PHLO_REQUIREMENT" "$PHLO_API_REQUIREMENT"; \
    elif [ -n "$PHLO_VERSION" ]; then \
        uv pip install --system --no-deps --prerelease explicit "$PHLO_REQUIREMENT"; \
        python -c 'import importlib.metadata as md; print("\n".join(r.split(";", 1)[0].strip() for r in (md.metadata("phlo").get_all("Requires-Dist") or []) if " @ " in r))' > /tmp/phlo-url-requirements.txt; \
        uv pip install --system --prerelease if-necessary-or-explicit --requirement /tmp/phlo-url-requirements.txt "$PHLO_REQUIREMENT" "$PHLO_API_REQUIREMENT"; \
    else \
        uv pip install --system --no-deps phlo; \
        python -c 'import importlib.metadata as md; print("\n".join(r.split(";", 1)[0].strip() for r in (md.metadata("phlo").get_all("Requires-Dist") or []) if " @ " in r))' > /tmp/phlo-url-requirements.txt; \
        uv pip install --system --requirement /tmp/phlo-url-requirements.txt phlo "$PHLO_API_REQUIREMENT"; \
    fi

# Do not retain uv's downloaded archives in the runtime image; they are not needed to run Phlo.
RUN apt-get purge -y --auto-remove gcc libc6-dev \
    && rm -rf /var/lib/apt/lists/* /root/.cache/uv

# Ship compiled bytecode. The API runs as a non-root user (999, or the host
# user on Linux) that cannot write __pycache__ into site-packages, so without
# this every worker compiles every module it imports, on every start.
RUN python -m compileall -q -j0 /usr/local/lib/python3.12/site-packages >/dev/null \
    || echo "Some modules could not be precompiled; they compile when imported."

COPY --from=phlo-build-context /opt/phlo-build-context/phlo-api-entrypoint.sh /usr/local/bin/phlo-api-entrypoint.sh
COPY --from=phlo-build-context /opt/phlo-native/ /usr/local/bin/
COPY --from=phlo-transform-build /opt/phlo-transform/bin/ /usr/local/bin/

# Reject an unusable approved binary in the final runtime, not on the first save.
RUN if [ -f /usr/local/bin/phlo-transform ]; then phlo-transform --version; fi

# Fixed ids: Compose hands the service its credentials file owned by 999:999.
RUN groupadd --system --gid 999 phlo \
    && useradd --system --uid 999 --gid phlo --home-dir /app --no-create-home phlo \
    && chown -R phlo:phlo /app \
    && install -d -m 0700 -o phlo -g phlo /var/lib/phlo-preview

USER phlo

EXPOSE 4000

ENTRYPOINT ["/usr/local/bin/phlo-api-entrypoint.sh"]
CMD ["python", "-m", "uvicorn", "phlo_api.main:app", "--host", "0.0.0.0", "--port", "4000"]
