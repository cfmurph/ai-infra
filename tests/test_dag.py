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

    assert bag.dags["value_projects"].task_ids == ["value"]


def test_every_task_runs_its_pipeline_step(bag, monkeypatch):
    calls = []
    for step in ["ingest", "has_new_month", "train", "publish", "monitor", "value_projects"]:
        monkeypatch.setattr(pipeline, step, lambda *args, _step=step, **kwargs: calls.append(_step) or [])
    for dag in bag.dags.values():
        for task in dag.tasks:
            task.python_callable()
    assert sorted(set(calls)) == ["has_new_month", "ingest", "monitor", "publish", "train", "value_projects"]


def test_every_task_alerts_on_failure(bag):
    from infra import alerts
    assert all(t.on_failure_callback in (alerts.notify_failure, [alerts.notify_failure])
               for d in bag.dags.values() for t in d.tasks)
