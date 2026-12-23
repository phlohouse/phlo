#!/bin/sh
# Copy the whole project while nothing writes to it, and keep 14 days.
set -eu
umask 077
trap 'systemctl start phlo-shop' EXIT
systemctl stop phlo-shop
mkdir -p /var/backups/shop
tar -czf "/var/backups/shop/$(date +%F).tar.gz" -C /srv/shop \
    --exclude=./.venv --exclude=./.phlo/bin --exclude=./.phlo/duckdb .
find /var/backups/shop -name '*.tar.gz' -mtime +14 -delete
