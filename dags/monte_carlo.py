"""NPV ranges (P10/P50/P90) per project from random price, fuel and capex draws, whenever forecasts update.

Dynamic task mapping over (project, batch): the runs in projects.yaml `monte_carlo:` are split into batches that run
in parallel; `save` combines them.
"""
from datetime import datetime

from airflow.sdk import AssetAny, dag, task

from infra import alerts, assets
from infra.config import load

CFG = load()


@dag(dag_id="monte_carlo", schedule=AssetAny(*(assets.forecasts(n) for n in CFG.forecasts)),
     start_date=datetime(2026, 1, 1), catchup=False, max_active_runs=1, tags=["infra"],
     default_args=alerts.DEFAULT_ARGS)
def monte_carlo():
    @task
    def list_projects() -> list[str]:
        from infra import project
        return list(project.load())

    @task
    def list_batches() -> list[int]:
        from infra import project
        return list(range(project.settings("monte_carlo")["batches"]))

    @task(map_index_template="{{ label }}")
    def simulate(name: str, batch: int) -> dict:
        from airflow.sdk import get_current_context

        from infra import pipeline
        get_current_context()["label"] = f"{name} / batch {batch}"
        return pipeline.simulate_batch(CFG, name, batch)

    @task(trigger_rule="all_done")  # one failed project must not block saving the others (it still alerts)
    def save(batches: list[dict]) -> int:
        from infra import pipeline
        return len(pipeline.save_monte_carlo([r for r in batches if r]))

    save(simulate.expand(name=list_projects(), batch=list_batches()))


monte_carlo()
