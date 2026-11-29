from types import SimpleNamespace

from infra import alerts


def test_failure_posts_to_webhook_only_when_configured(monkeypatch):
    posts = []
    monkeypatch.setattr("requests.post", lambda url, json, timeout: posts.append((url, json["text"])))
    context = {"ti": SimpleNamespace(dag_id="ingest", task_id="fetch_eia"), "exception": KeyError("EIA_API_KEY")}

    alerts.notify_failure(context)
    assert posts == []  # no webhook in dev

    monkeypatch.setenv("ALERT_WEBHOOK_URL", "https://hooks.example/x")
    monkeypatch.setenv("INFRA_ENV", "prod")
    alerts.notify_failure(context)
    assert posts == [("https://hooks.example/x", "Airflow (prod): ingest.fetch_eia failed: 'EIA_API_KEY'")]


def test_heartbeat_pings_only_when_configured(monkeypatch):
    pings = []
    monkeypatch.setattr("requests.get", lambda url, timeout: pings.append(url))
    alerts.heartbeat({})
    assert pings == []
    monkeypatch.setenv("HEARTBEAT_URL", "https://hc.example/abc")
    alerts.heartbeat({})
    assert pings == ["https://hc.example/abc"]


def test_report_posts_only_when_configured(monkeypatch):
    posts = []
    monkeypatch.setattr("requests.post", lambda url, json, timeout: posts.append((url, json["text"])))
    alerts.post_report("hello")
    assert posts == []
    monkeypatch.setenv("REPORT_WEBHOOK_URL", "https://hooks.example/r")
    alerts.post_report("x" * 5000)
    assert posts == [("https://hooks.example/r", "x" * 3000)]
