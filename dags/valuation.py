"""Re-value every project in projects.yaml whenever any forecast publishes new prices.

Dynamic task mapping: one `value` task per project, listed from projects.yaml at run time, so adding a project
needs no DAG change. `save` writes every project that succeeded, so one failing project (which alerts) doesn't hide
the others.
"""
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
    def list_projects() -> list[str]:
        from infra import project
        return list(project.load())

    @task(map_index_template="{{ project_name }}")  # the UI labels each mapped task with its project
    def value(name: str) -> dict:
        from airflow.sdk import get_current_context

        from infra import pipeline
        get_current_context()["project_name"] = name
        return pipeline.value_project(CFG, name)

    @task(trigger_rule="all_done")  # one failed project must not block saving the others (it still alerts)
    def save(results: list[dict]) -> int:
        from infra import pipeline
        return len(pipeline.save_valuations([r for r in results if r]))

    save(value.expand(name=list_projects()))


value_projects()
