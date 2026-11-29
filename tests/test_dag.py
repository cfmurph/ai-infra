from pathlib import Path

import pytest
from airflow.dag_processing.dagbag import DagBag

from infra import pipeline


@pytest.fixture(scope="module")
def bag():
    return DagBag(dag_folder=str(Path(__file__).parent.parent / "dags"))


def test_dags_load_and_are_wired_by_assets(cfg, bag):
    assert bag.import_errors == {}

    ingest = bag.dags["ingest"]
    assert set(ingest.task_ids) == {f"fetch_{s}" for s in cfg.sources}

    for name, fc in cfg.forecasts.items():
        forecast, monitor = bag.dags[f"forecast_{name}"], bag.dags[f"monitor_{name}"]
        assert forecast.task_ids == ["has_new_month", "train_evaluate_promote", "publish_forecasts"]
        assert {a.uri for a in forecast.timetable.asset_condition.objects} == {f"infra://raw/{s}" for s in fc.sources}
        assert [a.uri for a in monitor.timetable.asset_condition.objects] == [f"infra://forecasts/{name}"]

    assert bag.dags["value_projects"].task_ids == ["list_projects", "value", "save"]
    assert bag.dags["value_projects"].get_task("value").is_mapped


def test_reliability_defaults(bag):
    from infra import alerts
    for dag in bag.dags.values():
        for task in dag.tasks:
            assert task.execution_timeout is not None
            assert task.retries == (0 if task.task_id == "score_past_forecasts" else 2)
    assert bag.dags["ingest"].on_success_callback in (alerts.heartbeat, [alerts.heartbeat])


def test_force_param_skips_the_new_month_check(bag, monkeypatch):
    monkeypatch.setattr(pipeline, "has_new_month", lambda fc: False)
    task = bag.dags["forecast_commodity_price"].get_task("has_new_month")
    assert bag.dags["forecast_commodity_price"].params["force"] is False
    assert task.python_callable() is False
    assert task.python_callable(params={"force": True}) is True


def test_every_task_runs_its_pipeline_step(bag, monkeypatch):
    calls = []
    steps = ["ingest", "has_new_month", "train", "publish", "monitor", "value_project", "save_valuations"]
    for step in steps:
        monkeypatch.setattr(pipeline, step, lambda *args, _step=step, **kwargs: calls.append(_step) or [])
    context = {}
    monkeypatch.setattr("airflow.sdk.get_current_context", lambda: context)
    args = {"value": {"name": "copper_mine"}, "save": {"results": []}}
    for dag in bag.dags.values():
        for task in dag.tasks:
            task.python_callable(**args.get(task.task_id, {}))
    assert sorted(set(calls)) == sorted(steps)
    assert context["project_name"] == "copper_mine"  # the mapped task's UI label


def test_every_task_alerts_on_failure(bag):
    from infra import alerts
    assert all(t.on_failure_callback in (alerts.notify_failure, [alerts.notify_failure])
               for d in bag.dags.values() for t in d.tasks)
