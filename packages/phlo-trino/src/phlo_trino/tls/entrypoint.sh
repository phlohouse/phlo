#!/bin/sh
# Prepare persistent catalog permissions, then run the command as Trino's user.
set -eu

# Internal TLS: Trino secures its internal HTTP traffic with a shared secret.
# A single-node coordinator needs only a value nobody else knows, so make a new
# one per start and keep it out of every file.
if [ -z "${TRINO_INTERNAL_SECRET:-}" ]; then
    TRINO_INTERNAL_SECRET=$(od -An -tx1 -N32 /dev/urandom | tr -d ' \n')
    export TRINO_INTERNAL_SECRET
fi

prepare_config_access() {
    # Catalog paths live in a runtime-writable directory. Never follow replacements
    # into root-private files on restart. Validate every path before changing any.
    for config in "$@"; do
        if [ -L "$config" ] || [ ! -f "$config" ]; then
            printf 'Trino config must be a regular file, not a symlink: %s\n' "$config" >&2
            exit 1
        fi
    done

    # A restrictive host umask can make generated config private to the host UID.
    # Keep that owner, granting Trino read access without exposing config to others.
    # The parent must not be writable by Trino: it contains this root-run script.
    chgrp trino /etc/trino
    chmod g+rx,go-w /etc/trino
    for config in "$@"; do
        chgrp trino "$config"
        chmod g+r,g-w "$config"
    done
}

# An Azure storage account's shared key, mounted as a file so it is not part of
# the container configuration. Catalogs read it as ${ENV:AZURE_STORAGE_ACCOUNT_KEY}.
if [ -r /run/secrets/phlo-azure-key ] && [ -s /run/secrets/phlo-azure-key ]; then
    AZURE_STORAGE_ACCOUNT_KEY="$(cat /run/secrets/phlo-azure-key)"
    export AZURE_STORAGE_ACCOUNT_KEY
fi

if [ "$(id -u)" = 0 ]; then
    prepare_config_access \
        /etc/trino/config.properties \
        /etc/trino/jvm.config \
        /etc/trino/node.properties \
        /etc/trino/catalog/iceberg.properties \
        /etc/trino/catalog/iceberg_dev.properties \
        /etc/trino/catalog/delta.properties \
        /etc/trino/QueryIdentities.java

    # Files phlo.yaml settings add (access_policies, query_auth) exist only then.
    for config in /etc/trino/access-control.properties /etc/trino/access-control.json \
        /etc/trino/password-authenticator.properties /etc/trino/group-provider.properties; do
        if [ -e "$config" ] || [ -L "$config" ]; then
            prepare_config_access "$config"
        fi
    done

    # Query sign-in: Trino accepts only the stack's identities. Their passwords
    # arrive in a file only root can read and become hashes in a directory only
    # Trino's user can read; the passwords themselves are never written anywhere.
    if [ "${PHLO_QUERY_AUTH:-}" = true ]; then
        identities=/run/secrets/phlo-query-identities
        auth_dir=/run/phlo-query-auth
        if [ ! -f "$identities" ]; then
            echo "trino: query_auth is on but $identities is missing; run phlo services init" >&2
            exit 1
        fi
        rm -rf "$auth_dir"
        mkdir -m 0700 "$auth_dir"
        (umask 077 && java /etc/trino/QueryIdentities.java "$identities" "$auth_dir")
        chown -R trino:trino "$auth_dir"
        chmod 0500 "$auth_dir"
        chmod 0400 "$auth_dir"/*
    fi

    # Preserve the bind mount's group so the host can still regenerate config.
    # Leave all other catalog files and their permissions unchanged.
    chown trino /etc/trino/catalog
    chmod u+rwx,g+rwx,o-w /etc/trino/catalog
    # Compose copies the object-store credentials owned by the service user (root
    # here), so hand them to Trino's user before dropping privileges.
    if [ -f /run/secrets/trino-s3-credentials ]; then
        chown trino:trino /run/secrets/trino-s3-credentials
    fi
    exec chroot --skip-chdir --userspec=trino:trino --groups=trino / "$@"
fi

exec "$@"
