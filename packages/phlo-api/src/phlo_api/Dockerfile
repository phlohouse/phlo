# Debian (glibc), matching the Dagster runtime, so native tools packages build
# in run in both images.
FROM python:3.12-slim@sha256:d348349087e79cfc52b4a3eda389c62ff9cee8f71f01cafb9e0f4e3e7eb70c14 AS phlo-runtime-base

FROM phlo-runtime-base AS phlo-build-context

WORKDIR /opt/phlo-build-context

COPY . .
RUN set -eux; \
    if [ -f entrypoint.sh ]; then entrypoint=entrypoint.sh; else entrypoint=phlo-api/entrypoint.sh; fi; \
    install -m 0755 "$entrypoint" /opt/phlo-build-context/phlo-api-entrypoint.sh; \
    mkdir -p /opt/phlo-build-context/wheelhouse /opt/phlo-build-context/certs

# Build stages that installed packages contribute to this image (`phlo
# services init` fills them in; the published image has none). They may build
# FROM phlo-runtime-base, which matches the runtime's glibc, and read extra
# certificate authorities from the phlo-build-context stage's certs/ directory.
# phlo:image-build-stages

FROM phlo-runtime-base AS runtime

WORKDIR /app

ARG PHLO_VERSION=
ARG PHLO_API_VERSION=
ARG PHLO_WHEELHOUSE=
# Set by `phlo services init` when phlo itself was installed from a git repository.
ARG PHLO_GIT_SOURCE=
ARG PHLO_API_EXTRAS=dagster,dlt,iceberg,nessie,trino
# Set by `phlo services init --dev`: the mounted workspace installs the
# providers when the container starts (see entrypoint.sh).
ARG PHLO_DEV_MODE=

ENV PHLO_API_EXTRAS=${PHLO_API_EXTRAS}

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
    && apt-get install -y --no-install-recommends ca-certificates gcc git libc6-dev \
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
# uv's cache goes in the same step: installed files are linked to it, so removing it in a
# later step hides them from vulnerability scanners.
RUN set -eux; \
    PHLO_REQUIREMENT="phlo"; \
    if [ -n "$PHLO_VERSION" ]; then PHLO_REQUIREMENT="phlo==$PHLO_VERSION"; fi; \
    PHLO_API_REQUIREMENT="phlo-api"; \
    if [ -n "${PHLO_API_EXTRAS:-}" ]; then PHLO_API_REQUIREMENT="phlo-api[$PHLO_API_EXTRAS]"; fi; \
    if [ -n "$PHLO_API_VERSION" ]; then PHLO_API_REQUIREMENT="$PHLO_API_REQUIREMENT==$PHLO_API_VERSION"; fi; \
    if [ -n "$PHLO_GIT_SOURCE" ]; then \
        uv pip install --system --prerelease if-necessary-or-explicit "phlo @ $PHLO_GIT_SOURCE" "phlo-api${PHLO_API_EXTRAS:+[$PHLO_API_EXTRAS]} @ $PHLO_GIT_SOURCE#subdirectory=packages/phlo-api"; \
    elif [ -n "$PHLO_WHEELHOUSE" ]; then \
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
    fi; \
    rm -rf /root/.cache/uv

# Fail on any requested extra the installed phlo-api does not publish: uv
# installs nothing for it, so its provider would be missing from the image. A
# development stack is the exception: its workspace phlo-api can publish extras
# the released one lacks, and the entrypoint installs those from the workspace.
RUN python -c 'import importlib.metadata as md, os, re, sys; norm = lambda name: re.sub(r"[-_.]+", "-", name).lower(); known = {norm(extra) for extra in md.metadata("phlo-api").get_all("Provides-Extra") or []}; missing = sorted({norm(extra) for extra in os.environ["PHLO_API_EXTRAS"].split(",") if extra.strip()} - known); dev = os.environ.get("PHLO_DEV_MODE") == "true"; missing and print("phlo-api", md.version("phlo-api"), "has no extras", missing, "; the workspace installs them at start" if dev else "; build with a phlo-api that publishes them or remove them from PHLO_API_EXTRAS", file=sys.stderr); sys.exit(1 if missing and not dev else 0)'

# Observatory commits notebooks to the project's git checkout (opt-in). The
# project is mounted from the host, often owned by another user than the API.
RUN git config --system --add safe.directory /app \
    && apt-get purge -y --auto-remove gcc libc6-dev \
    && rm -rf /var/lib/apt/lists/*

# Ship compiled bytecode. The API runs as a non-root user (999, or the host
# user on Linux) that cannot write __pycache__ into site-packages, so without
# this every worker compiles every module it imports, on every start.
RUN python -m compileall -q -j0 /usr/local/lib/python3.12/site-packages >/dev/null \
    || echo "Some modules could not be precompiled; they compile when imported."

COPY --from=phlo-build-context /opt/phlo-build-context/phlo-api-entrypoint.sh /usr/local/bin/phlo-api-entrypoint.sh

# Fixed ids: Compose hands the service its credentials file owned by 999:999.
# Made before the packages' steps, which can install something with a user of its own.
RUN groupadd --system --gid 999 phlo \
    && useradd --system --uid 999 --gid phlo --home-dir /app --no-create-home phlo

# Runtime steps that installed packages contribute (as root, before the image
# drops privileges); none in the published image.
# phlo:image-build-runtime

RUN chown -R phlo:phlo /app \
    && install -d -m 0700 -o phlo -g phlo /var/lib/phlo-preview

USER phlo

EXPOSE 4000

ENTRYPOINT ["/usr/local/bin/phlo-api-entrypoint.sh"]
CMD ["python", "-m", "uvicorn", "phlo_api.main:app", "--host", "0.0.0.0", "--port", "4000"]
