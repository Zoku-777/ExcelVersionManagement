#!/bin/sh
set -eu

# Refuse to start the production image with missing credentials instead of
# silently falling back to the development defaults from app/config.py.
if [ -z "${EVM_SECRET_KEY:-}" ] || [ -z "${EVM_ADMIN_PASSWORD:-}" ]; then
    echo "EVM_SECRET_KEY and EVM_ADMIN_PASSWORD must be set (see .env.example)." >&2
    exit 1
fi

# The container may start as root only to make an existing mounted data volume
# writable for the unprivileged application user (for example after upgrading
# from an older root-based image). The application itself never runs as root.
if [ "$(id -u)" -eq 0 ]; then
    data_dir="${EVM_DATA_DIR:-/data}"
    mkdir -p "$data_dir"
    chown -R app:app "$data_dir"
    exec gosu app "$@"
fi

exec "$@"
