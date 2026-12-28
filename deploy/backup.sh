#!/usr/bin/env bash
# Create an online-consistent backup of the SQLite database and all snapshots.
set -Eeuo pipefail

ROOT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT_DIR"

if ! command -v docker >/dev/null 2>&1 || ! docker compose version >/dev/null 2>&1; then
    echo "Docker with the Compose v2 plugin is required." >&2
    exit 1
fi
if [[ ! -f .env ]]; then
    echo ".env is missing. Start the service with bash deploy/deploy.sh up first." >&2
    exit 1
fi
if ! docker compose ps --status running --services 2>/dev/null | grep -qx 'evm'; then
    echo "The evm service is not running." >&2
    exit 1
fi

umask 077
backup_dir="${EVM_BACKUP_DIR:-${ROOT_DIR}/backups}"
mkdir -p -- "$backup_dir"
chmod 700 "$backup_dir"

tmp_dir="$(mktemp -d)"
cleanup() {
    rm -rf -- "$tmp_dir"
    docker compose exec -T evm rm -f /tmp/evm-backup.db >/dev/null 2>&1 || true
}
trap cleanup EXIT

# Use SQLite's backup API instead of copying the live file, so WAL contents are
# included and the backup is consistent while the application keeps serving.
docker compose exec -T evm rm -f /tmp/evm-backup.db >/dev/null
docker compose exec -T evm python - <<'PY'
import os
import sqlite3
from pathlib import Path

source_path = Path(os.environ.get("EVM_DB_PATH", "/data/app.db"))
target_path = Path("/tmp/evm-backup.db")
if target_path.exists():
    target_path.unlink()

source = sqlite3.connect(f"file:{source_path}?mode=ro", uri=True)
target = sqlite3.connect(target_path)
try:
    source.backup(target)
finally:
    target.close()
    source.close()
PY

docker compose cp evm:/tmp/evm-backup.db "${tmp_dir}/app.db" >/dev/null
docker compose cp evm:/data/projects "${tmp_dir}/projects" >/dev/null

stamp="$(date -u +%Y%m%dT%H%M%S%NZ)"
archive="${backup_dir}/evm-backup-${stamp}.tar.gz"
tmp_archive="${archive}.tmp"
tar -C "$tmp_dir" -czf "$tmp_archive" app.db projects
mv -- "$tmp_archive" "$archive"
chmod 600 "$archive"

echo "Backup created: $archive"
