"""Task failure alerts: post to a chat webhook (Slack or Google Chat incoming webhook) when ALERT_WEBHOOK_URL is set."""
import os

import requests


def notify_failure(context) -> None:
    url = os.environ.get("ALERT_WEBHOOK_URL")
    if not url:  # dev: Airflow's UI is the alert
        return
    ti = context["ti"]
    text = f"Airflow ({os.environ.get('INFRA_ENV', 'dev')}): {ti.dag_id}.{ti.task_id} failed: {context.get('exception')}"
    requests.post(url, json={"text": text[:3000]}, timeout=10)


DEFAULT_ARGS = {"on_failure_callback": notify_failure}
