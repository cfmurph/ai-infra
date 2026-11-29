"""Monthly walk-forward backtest per forecast: how each candidate model would have done, per series.

Dynamic task mapping over (candidate, origin month): each task trains on only what was known at its origin.
"""
from datetime import datetime

from airflow.sdk import dag, task

from infra import alerts
from infra.config import Forecast, load

CFG = load()


def backtest_dag(fc: Forecast):
    @dag(dag_id=f"backtest_{fc.name}", schedule="@monthly", start_date=datetime(2026, 1, 1), catchup=False,
         max_active_runs=1, tags=["infra"], default_args=alerts.DEFAULT_ARGS)
    def _dag():
        @task
        def origins() -> list[str]:
            from infra import pipeline
            return pipeline.backtest_origins(fc)

        @task(map_index_template="{{ label }}")
        def evaluate(candidate: str, origin: str) -> list[dict]:
            from airflow.sdk import get_current_context

            from infra import pipeline
            get_current_context()["label"] = f"{candidate} from {origin[:7]}"
            return pipeline.backtest(fc, CFG, candidate, origin)

        @task
        def summarize(results: list[list[dict]]) -> int:
            from infra import pipeline
            return len(pipeline.save_backtest(fc, [row for rows in results for row in rows]))

        summarize(evaluate.expand(candidate=list(fc.candidates), origin=origins()))

    return _dag()


for fc in CFG.forecasts.values():
    backtest_dag(fc)
