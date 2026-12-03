#!/bin/sh
# Network rules for the notebook kernel host, then the host itself.
#
# PHLO_NOTEBOOK_KERNEL_NETWORK (phlo.yaml notebooks.kernel_network) picks the
# kernel policy:
#   sealed (default)  kernel users (20001-20064) may not open any connection:
#                     only replies to connections the host opened to them pass.
#   lakehouse         as sealed, but kernel users may reach this container's own
#                     Compose network (Trino, MinIO, Nessie, Postgres) and Docker's
#                     embedded DNS; the network gateway (the Docker host), loopback
#                     and the internet stay rejected.
#   open              no kernel rules.
# The host probes the result and refuses to start if it does not hold. The installer user (19999) may
# resolve names and reach public HTTP(S) package indexes, plus the configured
# package index and proxy, but no other private address. Any rule that cannot
# be installed stops the container: the host never runs kernels without them.
set -eu

KERNELS=20001-20064
INSTALLER=19999
MODE="${PHLO_NOTEBOOK_KERNEL_NETWORK:-sealed}"
case "$MODE" in
    sealed | lakehouse | open) ;;
    *)
        echo "Unknown PHLO_NOTEBOOK_KERNEL_NETWORK '$MODE'; use sealed, lakehouse or open (phlo.yaml notebooks.kernel_network)." >&2
        exit 1
        ;;
esac

kernel_rules() {
    "$1" -w -A OUTPUT -m owner --uid-owner "$KERNELS" -m conntrack --ctstate ESTABLISHED,RELATED -j ACCEPT
    "$1" -w -A OUTPUT -m owner --uid-owner "$KERNELS" -j REJECT
}

lakehouse_rules() {
    # Docker's embedded DNS, so service names resolve.
    iptables -w -A OUTPUT -m owner --uid-owner "$KERNELS" -m conntrack --ctstate ESTABLISHED,RELATED -j ACCEPT
    iptables -w -A OUTPUT -m owner --uid-owner "$KERNELS" -d 127.0.0.11 -p udp -j ACCEPT
    iptables -w -A OUTPUT -m owner --uid-owner "$KERNELS" -d 127.0.0.11 -p tcp -j ACCEPT
    networks=$(python -I /opt/phlo-kernels/notebook_gateway.py --print-lakehouse-networks)
    found=0
    for gateway in $(printf '%s\n' "$networks" | awk '$1 == "gateway" {print $2}'); do
        iptables -w -A OUTPUT -m owner --uid-owner "$KERNELS" -d "$gateway" -j REJECT
    done
    for subnet in $(printf '%s\n' "$networks" | awk '$1 == "net" {print $2}'); do
        iptables -w -A OUTPUT -m owner --uid-owner "$KERNELS" -d "$subnet" -j ACCEPT
        found=1
    done
    if [ "$found" = 0 ]; then
        echo "No Compose network found for lakehouse kernel networking; refusing to start." >&2
        exit 1
    fi
    iptables -w -A OUTPUT -m owner --uid-owner "$KERNELS" -j REJECT
}

allow_endpoint() {
    # allow_endpoint URL: let the installer reach this URL's host and port.
    url="$1"
    [ -n "$url" ] || return 0
    hostport=$(printf '%s' "$url" | sed -E 's#^[a-zA-Z]+://([^/@]*@)?([^/]+).*#\2#')
    host=${hostport%:*}
    port=${hostport##*:}
    if [ "$host" = "$hostport" ]; then
        case "$url" in https://*) port=443 ;; *) port=80 ;; esac
    fi
    for address in $(getent ahostsv4 "$host" | awk '{print $1}' | sort -u); do
        iptables -w -A OUTPUT -m owner --uid-owner "$INSTALLER" -p tcp -d "$address" --dport "$port" -j ACCEPT
    done
}

case "$MODE" in
    sealed) kernel_rules iptables ;;
    lakehouse) lakehouse_rules ;;
    open) echo "PHLO_NOTEBOOK_KERNEL_NETWORK=open: notebook kernels have normal network access." >&2 ;;
esac

iptables -w -A OUTPUT -m owner --uid-owner "$INSTALLER" -m conntrack --ctstate ESTABLISHED,RELATED -j ACCEPT
iptables -w -A OUTPUT -m owner --uid-owner "$INSTALLER" -p udp --dport 53 -j ACCEPT
iptables -w -A OUTPUT -m owner --uid-owner "$INSTALLER" -p tcp --dport 53 -j ACCEPT
allow_endpoint "${PHLO_NOTEBOOK_PACKAGE_INDEX:-}"
allow_endpoint "${HTTPS_PROXY:-}"
allow_endpoint "${HTTP_PROXY:-}"
for network in 10.0.0.0/8 172.16.0.0/12 192.168.0.0/16 169.254.0.0/16 100.64.0.0/10 127.0.0.0/8 0.0.0.0/8; do
    iptables -w -A OUTPUT -m owner --uid-owner "$INSTALLER" -d "$network" -j REJECT
done
iptables -w -A OUTPUT -m owner --uid-owner "$INSTALLER" -p tcp -m multiport --dports 80,443 -j ACCEPT
iptables -w -A OUTPUT -m owner --uid-owner "$INSTALLER" -j REJECT

if ip6tables -w -L OUTPUT >/dev/null 2>&1; then
    # lakehouse is IPv4 only: Compose networks are IPv4 and IPv6 stays sealed.
    [ "$MODE" = open ] || kernel_rules ip6tables
    ip6tables -w -A OUTPUT -m owner --uid-owner "$INSTALLER" -m conntrack --ctstate ESTABLISHED,RELATED -j ACCEPT
    for network in ::1/128 fc00::/7 fe80::/10; do
        ip6tables -w -A OUTPUT -m owner --uid-owner "$INSTALLER" -d "$network" -j REJECT
    done
    ip6tables -w -A OUTPUT -m owner --uid-owner "$INSTALLER" -p tcp -m multiport --dports 80,443 -j ACCEPT
    ip6tables -w -A OUTPUT -m owner --uid-owner "$INSTALLER" -j REJECT
elif [ "$MODE" != open ] && grep -qv ' lo$' /proc/net/if_inet6 2>/dev/null; then
    echo "IPv6 is configured but ip6tables is unavailable; refusing to start." >&2
    exit 1
fi

# Hand the token over in a root-only file and drop it from the environment the
# host and its children inherit.
token_dir="$(mktemp -d /tmp/phlo-host.XXXXXX)"
chmod 0700 "$token_dir"
( umask 077; printf '%s' "${PHLO_NOTEBOOK_GATEWAY_TOKEN:-}" > "$token_dir/token" )
index="${PHLO_NOTEBOOK_PACKAGE_INDEX:-}"
unset PHLO_NOTEBOOK_GATEWAY_TOKEN PHLO_NOTEBOOK_PACKAGE_INDEX

exec python -I /opt/phlo-kernels/notebook_gateway.py \
    --token-file "$token_dir/token" \
    --root /var/lib/phlo-kernels \
    --package-index "$index" \
    --kernel-network "$MODE"
