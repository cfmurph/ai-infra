"""Weekly: fetch every source in config.yaml. Each success updates that source's Asset, which triggers forecasts."""
from datetime import datetime

from airflow.sdk import dag, task

from infra import alerts, assets
from infra.config import load

CFG = load()


@dag(dag_id="ingest", schedule="@weekly", start_date=datetime(2026, 1, 1), catchup=False, max_active_runs=1,
     tags=["infra"], default_args=alerts.DEFAULT_ARGS, on_success_callback=alerts.heartbeat)
def ingest():
    # Not dynamic task mapping on purpose: each source must update only its own Asset, so a source that fails
    # validation never triggers forecasts. A mapped task shares one outlet list across all its instances.
    for source in CFG.sources:
        @task(task_id=f"fetch_{source}", outlets=[assets.raw(source)])
        def fetch(source: str = source) -> int:
            from infra import pipeline
            return pipeline.ingest(source, CFG)

        fetch()


ingest()
