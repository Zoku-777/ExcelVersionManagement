#!/usr/bin/env bash
# Restore a backup produced by deploy/backup.sh. This replaces the live data.
set -Eeuo pipefail

ROOT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT_DIR"

if [[ $# -ne 1 ]]; then
    echo "Usage: bash deploy/restore.sh <backups/evm-backup-....tar.gz>" >&2
    exit 2
fi
archive="$1"
if [[ ! -f "$archive" ]]; then
    echo "Backup archive not found: $archive" >&2
    exit 1
fi
archive="$(realpath -- "$archive")"

if ! command -v docker >/dev/null 2>&1 || ! docker compose version >/dev/null 2>&1; then
    echo "Docker with the Compose v2 plugin is required." >&2
    exit 1
fi
if [[ ! -f .env ]]; then
    echo ".env is missing; deploy the service before restoring data." >&2
    exit 1
fi

payload="$(mktemp -d)"
cleanup() {
    rm -rf -- "$payload"
}
trap cleanup EXIT

tar -xzf "$archive" -C "$payload"
if [[ ! -f "${payload}/app.db" || ! -d "${payload}/projects" ]]; then
    echo "Invalid backup archive: app.db and projects/ are required." >&2
    exit 1
fi

echo "This will REPLACE the current database and all version snapshots with:"
echo "  $archive"
echo "Create a fresh backup first if you may need the current data."
printf "Type RESTORE to continue: "
read -r confirmation
if [[ "$confirmation" != "RESTORE" ]]; then
    echo "Restore cancelled."
    exit 1
fi

docker compose stop evm
if ! docker compose run --rm --no-deps --user "0:0" \
    -v "${payload}:/restore:ro" --entrypoint sh evm -c '
        set -eu
        rm -f /data/app.db /data/app.db-wal /data/app.db-shm
        rm -rf /data/projects
        cp /restore/app.db /data/app.db
        cp -R /restore/projects /data/projects
        chown -R 10001:10001 /data
    '; then
    echo "Restore failed. Starting the service with the current volume state; inspect backups and logs before retrying." >&2
    docker compose start evm >/dev/null 2>&1 || true
    exit 1
fi

docker compose start evm
docker compose ps
