#!/usr/bin/env bash
# Install Docker Engine, Buildx and the Compose v2 plugin from Docker's apt repo.
# Targets Ubuntu 22.04 (jammy); run as root, for example:
#   sudo bash deploy/ubuntu22/install-docker.sh
set -Eeuo pipefail

if [[ "${EUID}" -ne 0 ]]; then
    echo "Run this script as root (for example: sudo $0)." >&2
    exit 1
fi
if [[ ! -r /etc/os-release ]]; then
    echo "/etc/os-release not found; this installer only supports Ubuntu." >&2
    exit 1
fi

# shellcheck disable=SC1091
. /etc/os-release
if [[ "${ID:-}" != "ubuntu" ]]; then
    echo "This installer supports Ubuntu only (found: ${ID:-unknown})." >&2
    exit 1
fi
if [[ "${VERSION_ID:-}" != "22.04" ]]; then
    echo "Warning: this script targets Ubuntu 22.04; detected ${VERSION_ID:-unknown}." >&2
fi
if [[ -z "${VERSION_CODENAME:-}" ]]; then
    echo "Cannot determine the Ubuntu codename from /etc/os-release." >&2
    exit 1
fi

export DEBIAN_FRONTEND=noninteractive

apt-get update
apt-get install -y ca-certificates curl gnupg
install -m 0755 -d /etc/apt/keyrings
curl -fsSL https://download.docker.com/linux/ubuntu/gpg \
    -o /etc/apt/keyrings/docker.asc
chmod a+r /etc/apt/keyrings/docker.asc

echo "deb [arch=$(dpkg --print-architecture) signed-by=/etc/apt/keyrings/docker.asc] https://download.docker.com/linux/ubuntu ${VERSION_CODENAME} stable" \
    > /etc/apt/sources.list.d/docker.list

apt-get update
apt-get install -y \
    docker-ce \
    docker-ce-cli \
    containerd.io \
    docker-buildx-plugin \
    docker-compose-plugin

systemctl enable --now docker

if [[ -n "${SUDO_USER:-}" && "${SUDO_USER}" != "root" ]]; then
    usermod -aG docker "${SUDO_USER}"
    echo "Added ${SUDO_USER} to the docker group. Log out and back in for it to take effect."
fi

docker --version
docker compose version
