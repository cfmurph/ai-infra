#!/usr/bin/env bash
# Weekly (cron, installed by bootstrap-vm.sh): delete Airflow's records of runs older than 90 days.
# Runs outside Airflow because Airflow 3 hides its database from tasks by design.
set -euo pipefail
cd "$(dirname "$0")"
docker compose -f docker-compose.yaml -f docker-compose.prod.yaml --env-file envs/prod.env exec -T airflow-scheduler \
  bash -c 'airflow db clean --clean-before-timestamp "$(date -u -d "-90 days" +%Y-%m-%dT%H:%M:%S)" --skip-archive --yes'
