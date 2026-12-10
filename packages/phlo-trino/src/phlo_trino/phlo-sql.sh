#!/bin/sh
# Run SQL with the bundled Trino CLI against this coordinator, the way phlo
# upgrade counts rows: over HTTPS when the stack runs TLS, and as the admin
# identity when query sign-in is on. Runs as root inside the container.
set -eu

if grep -q '^http-server.https.enabled=true' /etc/trino/config.properties; then
    set -- --server https://localhost:8080 \
        --truststore-path /etc/phlo/tls/truststore.p12 --truststore-password changeit "$@"
else
    set -- --server http://localhost:8080 "$@"
fi

if [ "${PHLO_QUERY_AUTH:-}" = true ]; then
    TRINO_PASSWORD=$(awk -F '\t' '$1 == "admin" { print $3 }' /run/secrets/phlo-query-identities)
    export TRINO_PASSWORD
    set -- --user admin --password "$@"
fi

exec trino "$@"
