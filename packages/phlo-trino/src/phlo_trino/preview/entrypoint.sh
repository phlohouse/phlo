#!/bin/bash
# Start the read-only preview Trino from the credentials phlo-api made for it.
# Runs as root only to copy those files into a private tmpfs owned by Trino's
# user, then drops to that user. Nothing here is writable by the query engine.
set -euo pipefail

source_dir=/var/lib/phlo-preview/server
templates=/etc/trino-preview
config=/etc/trino

# The Trino image has no grep or sed, so files are filtered with bash builtins.
# Print each line of a file, as `while read` sees it.
each_line() {
    local line
    while IFS= read -r line || [ -n "$line" ]; do
        printf '%s\n' "$line"
    done <"$1"
}

idle() {
    echo "trino-preview: $1" >&2
    touch "$config/disabled"
    exec chroot --skip-chdir --userspec=trino:trino --groups=trino / sleep infinity
}

expected="${PHLO_V1_PREVIEW_TARGETS:-}"
if [ -z "$expected" ]; then
    idle "no generated query preview is configured (phlo.yaml has no environments, or the project runs its own). Idle."
fi
# phlo-api starts alongside this container and writes the credentials first and
# the target list last, so wait until the list it wrote is the one expected.
for _ in $(seq 1 300); do
    if [ -s "$source_dir/targets" ] && [ "$(paste -sd, "$source_dir/targets")" = "$expected" ]; then
        break
    fi
    sleep 1
done
if [ "$(paste -sd, "$source_dir/targets" 2>/dev/null)" != "$expected" ]; then
    echo "trino-preview: phlo-api did not publish the expected query preview targets. Check phlo-api logs." >&2
    exit 1
fi

umask 077
mkdir -p "$config/catalog" "$config/preview" "$config/secrets"
cp "$templates/jvm.config" "$templates/node.properties" "$config/"
cp "$templates/access-control.properties" "$templates/password-authenticator.properties" \
    "$templates/resource-groups.properties" "$config/"
# The certificate is a PEM key and chain, so the keystore needs no password.
each_line "$templates/config.properties.template" | while IFS= read -r line; do
    case "$line" in
        http-server.https.keystore.key=*) ;;
        http-server.https.keystore.path=*) echo "http-server.https.keystore.path=/etc/trino/secrets/server.pem" ;;
        *) printf '%s\n' "$line" ;;
    esac
done >"$config/config.properties"
# Every user on this server is a preview identity, so all share the bounded group.
each_line "$templates/resource-groups.json" | while IFS= read -r line; do
    printf '%s\n' "${line/'"phlo_api_preview_(prod|staging)"'/'"phlo_api_preview_.*"'}"
done >"$config/preview/resource-groups.json"
# Column masks and row filters from phlo.yaml access_policies, when set, are added
# as the rules' "tables" so no Query page identity can read what they hide. The
# image has no JSON tool, so append to phlo-api's pretty-printed object.
build_rules() {
    local rules="$config/preview/access-control.json"
    if [ -f "$templates/table-rules.json" ]; then
        local source
        source="$(<"$source_dir/access-control.json")"
        if [[ "$source" == *'"tables"'* ]]; then
            echo "trino-preview: the preview rules already have table rules; cannot add access_policies." >&2
            return 1
        fi
        {
            # Every line but the last, the object's closing brace.
            local line lines=()
            while IFS= read -r line || [ -n "$line" ]; do
                lines+=("$line")
            done <"$source_dir/access-control.json"
            if ((${#lines[@]} > 1)); then
                printf '%s\n' "${lines[@]:0:${#lines[@]}-1}"
            fi
            printf '  ,"tables": '
            cat "$templates/table-rules.json"
            printf '}\n'
        } >"$rules.new"
    else
        cp "$source_dir/access-control.json" "$rules.new"
    fi
    chown trino:trino "$rules.new" 2>/dev/null || true
    mv "$rules.new" "$rules"
}
rules_stamp() {
    # The table rules exist only with access_policies; a missing file is a state.
    { cat "$source_dir/access-control.json"; cat "$templates/table-rules.json" 2>/dev/null || true; } | cksum
}
build_rules || exit 1
cp "$source_dir/password.db" "$config/secrets/preview-password.db"
cp "$source_dir/server.pem" "$config/secrets/server.pem"
cp "$source_dir/ca.pem" "$config/secrets/ca.pem"

# One read-only catalog per environment: the main Iceberg catalog pinned to
# that environment's Nessie ref.
catalog_of_ref() {
    local catalog="$1" ref="$2"
    {
        each_line /etc/trino-source/iceberg.properties | while IFS= read -r line; do
            case "$line" in
                iceberg.rest-catalog.prefix=* | iceberg.security=*) ;;
                *) printf '%s\n' "$line" ;;
            esac
        done
        echo "iceberg.rest-catalog.prefix=$ref"
        echo "iceberg.security=READ_ONLY"
    } >"$config/catalog/$catalog.properties"
}
# A view names its tables in the main Trino's catalog of the branch that it was
# made on, so that name has to mean the same here. No preview identity may read
# through it: the access rules leave it to the views.
catalog_of_ref iceberg main
while read -r catalog ref; do
    if ! [[ "$catalog" =~ ^[a-z_][a-z0-9_]*$ && "$ref" =~ ^[A-Za-z0-9._-]+$ ]]; then
        echo "trino-preview: refusing catalog '$catalog' for ref '$ref'." >&2
        exit 1
    fi
    if [ "$ref" != main ]; then
        catalog_of_ref "iceberg_$ref" "$ref"
    fi
    catalog_of_ref "$catalog" "$ref"
done <"$source_dir/targets"

# chmod first: once Trino owns it, root has no FOWNER to change its mode.
chmod 0755 "$config"
chown -R trino:trino "$config"
# Root rewrites the rules in here while Trino runs, and has no rights over a
# folder that belongs to somebody else.
chown root:root "$config/preview"
chmod 0755 "$config/preview"

# Compose copies the object-store credentials owned by the service user (root
# here), so hand them to Trino's user before dropping privileges.
if [ -f /run/secrets/trino-s3-credentials ]; then
    chown trino:trino /run/secrets/trino-s3-credentials
fi
# An Azure storage account's shared key, mounted as a file so it is not part of
# the container configuration. Catalogs read it as ${ENV:AZURE_STORAGE_ACCOUNT_KEY}.
if [ -r /run/secrets/phlo-azure-key ] && [ -s /run/secrets/phlo-azure-key ]; then
    AZURE_STORAGE_ACCOUNT_KEY="$(cat /run/secrets/phlo-azure-key)"
    export AZURE_STORAGE_ACCOUNT_KEY
fi
# Revoking access must not wait for a restart: when `phlo services init`
# rewrites the table rules (or phlo-api the preview rules), rebuild the merged
# file; Trino re-reads it every security.refresh-period. A rebuild that fails
# keeps the last good rules.
(
    stamp="$(rules_stamp)"
    while sleep 5; do
        current="$(rules_stamp)"
        if [ "$current" != "$stamp" ] && build_rules; then
            stamp="$current"
            echo "trino-preview: access rules changed; reloading them" >&2
        fi
    done
) &
TRINO_INTERNAL_SHARED_SECRET="$(head -c 48 /dev/urandom | base64 | tr -d '\n/+=')"
export TRINO_INTERNAL_SHARED_SECRET
exec chroot --skip-chdir --userspec=trino:trino --groups=trino / "$@"
