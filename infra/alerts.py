"""Task defaults for every DAG: retries, a time limit, failure alerts to a chat webhook, and a "still alive" ping."""
import os
from datetime import timedelta

import requests


def notify_failure(context) -> None:
    url = os.environ.get("ALERT_WEBHOOK_URL")
    if not url:  # dev: Airflow's UI is the alert
        return
    ti = context["ti"]
    text = f"Airflow ({os.environ.get('INFRA_ENV', 'dev')}): {ti.dag_id}.{ti.task_id} failed: {context.get('exception')}"
    requests.post(url, json={"text": text[:3000]}, timeout=10)


def heartbeat(context) -> None:
    """Ping an outside monitor (e.g. healthchecks.io) after the weekly ingest succeeds.

    Failure alerts can't fire when Airflow itself is down; the outside monitor alerts when these pings stop.
    """
    url = os.environ.get("HEARTBEAT_URL")
    if url:
        requests.get(url, timeout=10)



def post_report(text: str) -> None:
    """Send the monthly report to a chat webhook when REPORT_WEBHOOK_URL is set (it is always saved under reports/)."""
    url = os.environ.get("REPORT_WEBHOOK_URL")
    if url:
        requests.post(url, json={"text": text[:3000]}, timeout=10)


DEFAULT_ARGS = {
    "on_failure_callback": notify_failure,  # runs after the last retry fails
    "retries": 2,  # the outside data APIs fail now and then
    "retry_delay": timedelta(minutes=5),
    "retry_exponential_backoff": True,
    "execution_timeout": timedelta(hours=1),  # a stuck task would block every later run (max_active_runs=1)
}
