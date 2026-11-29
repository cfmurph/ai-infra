"""Monthly report: a markdown summary of valuations, scenarios and NPV ranges, saved and optionally posted to chat."""
from datetime import datetime

from airflow.sdk import dag, task

from infra import alerts


@dag(dag_id="report", schedule="@monthly", start_date=datetime(2026, 1, 1), catchup=False, max_active_runs=1,
     tags=["infra"], default_args=alerts.DEFAULT_ARGS)
def report():
    @task
    def write_and_send() -> int:
        from infra import pipeline
        text = pipeline.monthly_report()
        alerts.post_report(text)
        return len(text)

    write_and_send()


report()
