"""Weekly housekeeping so a long-running server doesn't fill up: old download snapshots and task logs.

Airflow's own run history is cleaned by deploy/clean-airflow-db.sh (cron on the VM): Airflow 3 tasks can't reach
Airflow's database, by design.
"""
from datetime import datetime

from airflow.sdk import dag, task

from infra import alerts

KEEP_SNAPSHOT_MONTHS = 12  # raw/<source>/fetched=*.parquet; latest.parquet is never deleted
KEEP_LOG_DAYS = 30         # task log files


@dag(dag_id="maintenance", schedule="@weekly", start_date=datetime(2026, 1, 1), catchup=False, max_active_runs=1,
     tags=["infra"], default_args=alerts.DEFAULT_ARGS)
def maintenance():
    @task
    def prune_snapshots() -> int:
        from infra import pipeline
        return pipeline.prune_snapshots(KEEP_SNAPSHOT_MONTHS)

    @task.bash
    def delete_old_logs() -> str:
        return (f'find "${{AIRFLOW_HOME:-/opt/airflow}}/logs" -type f -mtime +{KEEP_LOG_DAYS} -delete'
                ' && find "${AIRFLOW_HOME:-/opt/airflow}/logs" -mindepth 1 -type d -empty -delete')

    prune_snapshots()
    delete_old_logs()


maintenance()
