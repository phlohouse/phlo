# Debian (glibc) is required, not Alpine (musl): ingestion providers such as
# phlo-sling execute external binaries that upstream publishes glibc-only. The
# Sling CLI fails under musl even with gcompat (fcntl64 relocation missing).
FROM python:3.12-slim@sha256:df5f432ededef71dda688441d1e57f631b2427541ac6cce5cf65da41745d3f76 AS phlo-runtime-base

FROM phlo-runtime-base AS phlo-build-context

WORKDIR /opt/phlo-build-context

COPY . .
# Placeholder lock metadata keeps non-uv builds working: generated stacks for
# projects without pyproject.toml/uv.lock copy empty files and retain the
# existing PyPI installation path.
RUN mkdir -p /opt/phlo-build-context/wheelhouse /opt/phlo-build-context/certs \
    && touch /opt/phlo-build-context/pyproject.toml /opt/phlo-build-context/uv.lock

# Build stages that installed packages contribute to this image (`phlo
# services init` fills them in; the published image has none). They may build
# FROM phlo-runtime-base, which matches the runtime's glibc, and read extra
# certificate authorities from the phlo-build-context stage's certs/ directory.
# phlo:image-build-stages

FROM phlo-runtime-base AS runtime

WORKDIR /opt/airflow

ARG PHLO_VERSION=""
ARG PHLO_DBT_VERSION=""
ARG PHLO_AIRFLOW_VERSION=""
# Development stacks install phlo-airflow from the mounted workspace when they
# start, so the image takes only Airflow itself (the workspace package may not
# be published yet).
ARG PHLO_DEV_MODE=""
ARG PHLO_WHEELHOUSE=""
# Set to "true" by `phlo services init` for uv-managed projects (both
# pyproject.toml and uv.lock present) so the image installs the locked
# dependency set instead of resolving a fresh graph at build time.
ARG PHLO_UV_LOCKED=""

# Install system dependencies and uv.
# gosu performs the entrypoint privilege drop.
# No C/C++/Rust toolchain: every pinned Python dependency ships manylinux
# wheels on glibc, so source builds are not expected in this image.
# Debian packages stay unpinned: the archive drops superseded versions at every
# trixie point release, so an exact version becomes a hard build failure for
# consumers running `phlo services start --build` weeks after the phlo release.
# `apt-get upgrade` below resolves the current point release even with a
# digest-pinned base, so package pins cost nothing but breakage.
# Extra certificate authorities (for example a corporate TLS-inspecting proxy)
# come from the project's .phlo/certs/*.crt; the directory is usually empty.
COPY --from=phlo-build-context /opt/phlo-build-context/certs/ /usr/local/share/ca-certificates/phlo/
ENV SSL_CERT_FILE=/etc/ssl/certs/ca-certificates.crt \
    REQUESTS_CA_BUNDLE=/etc/ssl/certs/ca-certificates.crt \
    PIP_CERT=/etc/ssl/certs/ca-certificates.crt
# hadolint ignore=DL3008
RUN apt-get update \
    && apt-get upgrade --no-install-recommends --yes \
    && apt-get install --yes --no-install-recommends \
        bash \
        ca-certificates \
        curl \
        git \
        gosu \
    && rm -rf /var/lib/apt/lists/* \
    && update-ca-certificates \
    && pip install --no-cache-dir "uv==0.14.0"

SHELL ["/bin/bash", "-o", "pipefail", "-c"]

# Copy only the artifact directory from the context stage; normal generated builds receive an
# empty directory and retain the existing PyPI installation path.
COPY --from=phlo-build-context /opt/phlo-build-context/wheelhouse /opt/phlo-wheelhouse

# Project lock metadata staged into the build context by `phlo services init`;
# empty placeholders keep non-uv builds unchanged.
COPY --from=phlo-build-context /opt/phlo-build-context/pyproject.toml \
    /opt/phlo-build-context/uv.lock /tmp/project/

# uv-managed projects install the locked dependency set, matching the versions
# `uv sync --locked --no-dev` produces in the repository and in CI. A stale or
# missing lockfile must fail the build rather than silently resolving an
# alternative dependency graph. `--no-install-project` keeps the project source
# out of the image because the project is bind-mounted at /app at runtime; the
# entrypoint installs the mounted project into this venv.
RUN set -e; \
    if [ "$PHLO_UV_LOCKED" = "true" ]; then \
        test -s /tmp/project/pyproject.toml || { \
            echo "PHLO_UV_LOCKED=true but pyproject.toml is missing or empty in the build context; run 'phlo services init' to stage project lock metadata" >&2; \
            exit 1; \
        }; \
        test -s /tmp/project/uv.lock || { \
            echo "PHLO_UV_LOCKED=true but uv.lock is missing or empty in the build context; run 'phlo services init' to stage project lock metadata" >&2; \
            exit 1; \
        }; \
        UV_PROJECT_ENVIRONMENT=/opt/phlo-project-venv \
            UV_PYTHON=/usr/local/bin/python \
            uv sync --locked --no-dev --no-install-project --directory /tmp/project; \
        rm -rf /root/.cache/uv /root/.cache/puccinialin /root/.cargo/registry; \
    fi

# Lock-aware builds take Airflow itself from the project lock (the project
# depends on phlo[...,airflow]); only the PostgreSQL metadata driver is an image
# requirement rather than a project dependency.
RUN set -e; \
    if [ "$PHLO_UV_LOCKED" = "true" ]; then \
        uv pip install --python /opt/phlo-project-venv/bin/python "apache-airflow-providers-postgres>=7.1.2" "psycopg2-binary>=2.9.13"; \
        rm -rf /root/.cache/uv /root/.cache/puccinialin /root/.cargo/registry; \
    fi

ENV PATH="/opt/phlo-project-venv/bin:${PATH}"

# Lock-aware builds take their entire runtime dependency set from the staged
# uv.lock, including phlo itself; the PyPI/wheelhouse resolution below must not
# run for them. phlo currently pins the unpublished observe packages by URL;
# uv requires transitive URL dependencies to be repeated as direct inputs, so
# the non-lock path reads those requirements from the installed phlo wheel.
# Keep install conditionals outside && chains so set -e applies inside them.
# Each step that installs also removes what uv cached. uv links installed files to the
# cache, so removing the cache in a later step hides them from vulnerability scanners.
# Airflow's OpenTelemetry pins name beta releases (opentelemetry-semantic-
# conventions 0.x bN), which "explicit" alone would refuse.
RUN set -e; \
    if [ "$PHLO_UV_LOCKED" != "true" ]; then \
    PHLO_AIRFLOW_REQUIREMENT="phlo-airflow[runtime]"; \
    if [ -n "$PHLO_AIRFLOW_VERSION" ]; then PHLO_AIRFLOW_REQUIREMENT="phlo-airflow[runtime]==$PHLO_AIRFLOW_VERSION"; fi; \
    if [ "$PHLO_DEV_MODE" = "true" ]; then PHLO_AIRFLOW_REQUIREMENT="apache-airflow>=3.4.1,<3.5"; fi; \
    PHLO_REQUIREMENT="phlo[lake]"; \
    if [ -n "$PHLO_VERSION" ]; then PHLO_REQUIREMENT="phlo[lake]==$PHLO_VERSION"; fi; \
    find_links=(); \
    if [ -n "$PHLO_WHEELHOUSE" ]; then find_links=(--find-links /opt/phlo-wheelhouse); fi; \
    uv pip install --system --prerelease if-necessary-or-explicit "${find_links[@]}" "$PHLO_REQUIREMENT" "$PHLO_AIRFLOW_REQUIREMENT" "apache-airflow-providers-postgres>=7.1.2" "psycopg2-binary>=2.9.13"; \
    # A release candidate's own wheels win over same-numbered ones from PyPI.
    if [ -n "$PHLO_WHEELHOUSE" ] && [ -n "$PHLO_VERSION" ]; then \
        uv pip install --system --no-index --no-deps --reinstall --find-links /opt/phlo-wheelhouse "phlo==$PHLO_VERSION"; \
    fi; \
    if [ -n "$PHLO_WHEELHOUSE" ] && [ -n "$PHLO_AIRFLOW_VERSION" ] && [ "$PHLO_DEV_MODE" != "true" ]; then \
        uv pip install --system --no-index --no-deps --reinstall --find-links /opt/phlo-wheelhouse "phlo-airflow==$PHLO_AIRFLOW_VERSION"; \
    fi; \
    fi; \
    rm -rf /root/.cache/uv /root/.cache/puccinialin /root/.cargo/registry

# Ship compiled bytecode. Airflow's processes drop to the host user on Linux,
# which cannot write __pycache__ into site-packages, so without this every
# run, step and sensor process compiles every module it imports.
RUN for packages in /usr/local/lib/python3.12/site-packages /opt/phlo-project-venv/lib/python3.12/site-packages; do \
        if [ -d "$packages" ]; then \
            python -m compileall -q -j0 "$packages" >/dev/null \
                || echo "Some modules in $packages could not be precompiled; they compile when imported."; \
        fi; \
    done

# Runtime steps that installed packages contribute (as root, before the
# entrypoint drops privileges); none in the published image.
# phlo:image-build-runtime

# Keep the entrypoint and the DAG file outside /opt/airflow so a mounted
# AIRFLOW_HOME never hides them.
COPY airflow/entrypoint.sh /usr/local/bin/phlo-airflow-entrypoint.sh
COPY airflow/phlo_dags.py /opt/phlo-airflow-dags/phlo_dags.py
RUN chmod +x /usr/local/bin/phlo-airflow-entrypoint.sh \
    && groupadd --system phlo \
    && useradd --system --gid phlo --no-create-home --home-dir /opt/airflow phlo \
    && chown -R phlo:phlo /opt/airflow

# The entrypoint installs the mounted project, then drops to the phlo account.
# Keep the image startup user explicit so a base-image change cannot bypass that
# bootstrap stage.
# hadolint ignore=DL3002
USER root

EXPOSE 8080

ENTRYPOINT ["/usr/local/bin/phlo-airflow-entrypoint.sh"]
CMD ["airflow", "api-server", "--port", "8080"]
