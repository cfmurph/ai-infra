"""Value every project under every price deck in projects.yaml `scenarios:` whenever forecasts update.

Dynamic task mapping over a cross-product: one `value` task per (project, scenario), both listed at run time.
"""
from datetime import datetime

from airflow.sdk import AssetAny, dag, task

from infra import alerts, assets
from infra.config import load

CFG = load()


@dag(dag_id="scenarios", schedule=AssetAny(*(assets.forecasts(n) for n in CFG.forecasts)),
     start_date=datetime(2026, 1, 1), catchup=False, max_active_runs=1, tags=["infra"],
     default_args=alerts.DEFAULT_ARGS)
def scenarios():
    @task
    def list_projects() -> list[str]:
        from infra import project
        return list(project.load())

    @task
    def list_scenarios() -> list[str]:
        from infra import project
        return list(project.settings("scenarios"))

    @task(map_index_template="{{ label }}")
    def value(name: str, scenario: str) -> dict:
        from airflow.sdk import get_current_context

        from infra import pipeline
        get_current_context()["label"] = f"{name} / {scenario}"
        return pipeline.scenario_value(CFG, name, scenario)

    @task(trigger_rule="all_done")  # one failed project must not block saving the others (it still alerts)
    def save(rows: list[dict]) -> int:
        from infra import pipeline
        return len(pipeline.save_scenarios([r for r in rows if r]))

    save(value.expand(name=list_projects(), scenario=list_scenarios()))


scenarios()
