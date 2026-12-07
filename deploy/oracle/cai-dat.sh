#!/bin/bash
# One-time setup of an Oracle Cloud Always Free VM (Ubuntu 22.04/24.04, ARM A1) for Zalo AI.
# Run as the default "ubuntu" user:  bash cai-dat.sh
# Safe to run again. It installs Docker, adds swap, clones the repo to ~/zalo-personal-ai
# and prepares .env. It does NOT start the stack: copy the secrets first (docs/CHUYEN_LEN_ORACLE.md).
set -euo pipefail

REPO_URL=${REPO_URL:-https://github.com/website-lovable/zalo-personal-ai.git}
APP_DIR=${APP_DIR:-$HOME/zalo-personal-ai}

echo "== 1/5 System updates + automatic security updates"
sudo apt-get update -y
sudo DEBIAN_FRONTEND=noninteractive apt-get upgrade -y
sudo DEBIAN_FRONTEND=noninteractive apt-get install -y ca-certificates curl git unattended-upgrades
sudo dpkg-reconfigure -f noninteractive unattended-upgrades

echo "== 2/5 Docker Engine + Compose plugin"
if ! command -v docker >/dev/null; then
    curl -fsSL https://get.docker.com | sudo sh
fi
sudo usermod -aG docker "$USER"
sudo systemctl enable --now docker

echo "== 3/5 Swap 4 GB (safety net for builds and video processing)"
if ! swapon --show | grep -q /swapfile; then
    sudo fallocate -l 4G /swapfile
    sudo chmod 600 /swapfile
    sudo mkswap /swapfile
    sudo swapon /swapfile
    echo '/swapfile none swap sw 0 0' | sudo tee -a /etc/fstab >/dev/null
fi

echo "== 4/5 Time zone Asia/Ho_Chi_Minh"
sudo timedatectl set-timezone Asia/Ho_Chi_Minh

echo "== 5/5 Code"
if [ -d "$APP_DIR/.git" ]; then
    git -C "$APP_DIR" pull --ff-only
else
    git clone "$REPO_URL" "$APP_DIR"
fi
mkdir -p "$HOME/zalo-backups"
if [ ! -f "$APP_DIR/.env" ]; then
    cp "$APP_DIR/.env.example" "$APP_DIR/.env"
    chmod 600 "$APP_DIR/.env"
    echo "Created $APP_DIR/.env from the example: replace it with SONNGUYEN's .env (same ENCRYPTION_KEY)."
fi

cat <<MSG

Done. Log out and back in once (so the docker group applies), then:
  1. Put SONNGUYEN's .env into $APP_DIR/.env and add:
       COMPOSE_FILE=docker-compose.yml:docker-compose.override.yml:docker-compose.cloud.yml
       BACKUP_DIR=$HOME/zalo-backups
       PUBLIC_HOST=<host name served by the tunnel>
       CLOUDFLARE_TUNNEL_TOKEN=<token>
  2. cd $APP_DIR && docker compose up -d --build
No inbound port is needed: keep the VCN security list closed except SSH.
MSG
