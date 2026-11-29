"""Re-value every project in projects.yaml whenever any forecast publishes new prices."""
from datetime import datetime

from airflow.sdk import AssetAny, dag, task

from infra import alerts, assets
from infra.config import load

CFG = load()


@dag(dag_id="value_projects", schedule=AssetAny(*(assets.forecasts(n) for n in CFG.forecasts)),
     start_date=datetime(2026, 1, 1), catchup=False, max_active_runs=1, tags=["infra"],
     default_args=alerts.DEFAULT_ARGS)
def value_projects():
    @task
    def value() -> int:
        from infra import pipeline
        return len(pipeline.value_projects(CFG))

    value()


value_projects()
