#!/usr/bin/env bash
# One-time setup of the PROD VM (Ubuntu 22.04/24.04 on ARM: Oracle Cloud Always Free or Hetzner CAX21).
# Run on the VM as the deploy user:  bash bootstrap-vm.sh
set -euo pipefail

# Docker Engine + compose plugin (official convenience script).
curl -fsSL https://get.docker.com | sudo sh
sudo usermod -aG docker "$USER"

# Where CI copies the compose files and writes envs/prod.env.
sudo mkdir -p /opt/infra/envs /opt/infra/logs /opt/infra/config
sudo chown -R "$USER" /opt/infra
# Airflow runs as uid 50000 inside the containers and writes logs/config here.
sudo chown -R 50000:0 /opt/infra/logs /opt/infra/config

# Host firewall: SSH only. The website and API go out through the Cloudflare Tunnel; every container port is bound
# to localhost. Oracle images already allow only SSH in iptables.
if command -v ufw >/dev/null; then
  sudo ufw allow 22/tcp && sudo ufw --force enable
fi

# Weekly cleanup of Airflow's run history (Sundays 03:00); the script is copied by each deploy. It logs outside
# /opt/infra/logs, which belongs to Airflow's container user and isn't writable by this user.
( crontab -l 2>/dev/null | grep -v clean-airflow-db.sh; echo "0 3 * * 0 bash /opt/infra/clean-airflow-db.sh >> /opt/infra/clean-airflow-db.log 2>&1" ) | crontab -

echo "Done. Log out and back in so the docker group applies, then run a deploy from GitHub Actions."
