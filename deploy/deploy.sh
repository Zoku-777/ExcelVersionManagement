#!/usr/bin/env bash
# Build and manage the Docker Compose deployment.
set -Eeuo pipefail

ROOT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT_DIR"

usage() {
    cat <<'EOF'
Usage: bash deploy/deploy.sh [up|update|down|restart|logs|status]

  up       Create .env on first use, build the image and start the service (default)
  update   Rebuild with the latest base image and recreate the container
  down     Stop and remove the container (the evm-data volume is kept)
  restart  Restart the application container
  logs     Follow application logs
  status   Show container and health status
EOF
}

require_docker() {
    if ! command -v docker >/dev/null 2>&1; then
        echo "Docker is not installed. Run deploy/ubuntu22/install-docker.sh first." >&2
        exit 1
    fi
    if ! docker compose version >/dev/null 2>&1; then
        echo "The Docker Compose v2 plugin is missing. Run deploy/ubuntu22/install-docker.sh first." >&2
        exit 1
    fi
}

random_hex() {
    local bytes="$1"
    if command -v openssl >/dev/null 2>&1; then
        openssl rand -hex "$bytes" | tr -d '\r\n'
    elif command -v python3 >/dev/null 2>&1; then
        python3 -c "import secrets; print(secrets.token_hex(int('${bytes}')))"
    else
        echo "Neither openssl nor python3 is available to generate secrets." >&2
        return 1
    fi
}

ensure_env() {
    if [[ -f .env ]]; then
        return 0
    fi
    if [[ ! -f .env.example ]]; then
        echo ".env.example is missing; cannot create .env." >&2
        exit 1
    fi

    local secret admin_password
    secret="$(random_hex 32)"
    admin_password="$(random_hex 16)"

    umask 077
    cp .env.example .env
    sed -i "s/^EVM_SECRET_KEY=.*/EVM_SECRET_KEY=${secret}/" .env
    sed -i "s/^EVM_ADMIN_PASSWORD=.*/EVM_ADMIN_PASSWORD=${admin_password}/" .env
    chmod 600 .env

    echo "Created .env with a random JWT secret and initial admin password."
    echo "Initial login: ${EVM_ADMIN_USERNAME:-Admin} / ${admin_password}"
    echo "Save that password now; it is read only when the administrator is first created."
}

command="${1:-up}"
if [[ $# -gt 1 ]]; then
    usage >&2
    exit 2
fi

case "$command" in
    up)
        require_docker
        ensure_env
        docker compose up -d --build --remove-orphans
        docker compose ps
        echo
        echo "Published address: $(docker compose port evm 8000 2>/dev/null || echo 'not available yet')"
        echo "Follow startup logs: bash deploy/deploy.sh logs"
        ;;
    update)
        require_docker
        ensure_env
        docker compose build --pull
        docker compose up -d --remove-orphans
        docker compose ps
        ;;
    down)
        require_docker
        docker compose down
        ;;
    restart)
        require_docker
        docker compose restart evm
        docker compose ps
        ;;
    logs)
        require_docker
        docker compose logs -f --tail=200 evm
        ;;
    status)
        require_docker
        docker compose ps
        ;;
    -h|--help|help)
        usage
        ;;
    *)
        usage >&2
        exit 2
        ;;
esac
