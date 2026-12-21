#!/bin/sh
# Run SQL with the bundled Trino CLI against this coordinator, the way phlo
# upgrade counts rows: over HTTPS when the stack runs TLS, and as the admin
# identity when query sign-in is on. Runs as root inside the container. The
# Trino image has no grep or awk, so files are read with shell builtins.
set -eu

https=false
while IFS= read -r line || [ -n "$line" ]; do
    if [ "$line" = http-server.https.enabled=true ]; then
        https=true
    fi
done </etc/trino/config.properties

if [ "$https" = true ]; then
    set -- --server https://localhost:8080 \
        --truststore-path /etc/phlo/tls/truststore.p12 --truststore-password changeit "$@"
else
    set -- --server http://localhost:8080 "$@"
fi

if [ "${PHLO_QUERY_AUTH:-}" = true ]; then
    # One identity per line: user, access and password, separated by tabs.
    tab=$(printf '\t')
    TRINO_PASSWORD=
    while IFS="$tab" read -r user _access password || [ -n "$user" ]; do
        if [ "$user" = admin ]; then
            TRINO_PASSWORD=$password
        fi
    done </run/secrets/phlo-query-identities
    export TRINO_PASSWORD
    set -- --user admin --password "$@"
fi

exec trino "$@"
