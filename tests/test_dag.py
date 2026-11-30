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
    for dag_id, task_id in [("scenarios", "value"), ("monte_carlo", "simulate"), ("backtest_commodity_price", "evaluate")]:
        assert bag.dags[dag_id].get_task(task_id).is_mapped
    for dag_id in ("value_projects", "scenarios", "monte_carlo"):  # one failed project mustn't block the save
        assert bag.dags[dag_id].get_task("save").trigger_rule == "all_done"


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
    steps = ["ingest", "has_new_month", "train", "publish", "monitor", "value_project", "save_valuations",
             "scenario_value", "save_scenarios", "simulate_batch", "save_monte_carlo", "backtest_origins", "backtest",
             "save_backtest", "prune_snapshots", "monthly_report"]
    for step in steps:
        monkeypatch.setattr(pipeline, step, lambda *args, _step=step, **kwargs: calls.append(_step) or [])
    contexts = []  # one per call, so the check below doesn't depend on the order DAGs load in
    monkeypatch.setattr("airflow.sdk.get_current_context", lambda: contexts.append({}) or contexts[-1])
    args = {("value_projects", "value"): {"name": "copper_mine"}, ("value_projects", "save"): {"results": []},
            ("scenarios", "value"): {"name": "copper_mine", "scenario": "low"}, ("scenarios", "save"): {"rows": []},
            ("monte_carlo", "simulate"): {"name": "copper_mine", "batch": 1}, ("monte_carlo", "save"): {"batches": []},
            ("backtest_commodity_price", "evaluate"): {"candidate": "damped_momentum", "origin": "2026-07-01"},
            ("backtest_commodity_price", "summarize"): {"results": [[]]}}
    for dag in bag.dags.values():
        for task in dag.tasks:
            result = task.python_callable(**args.get((dag.dag_id, task.task_id), {}))
            if task.task_type == "_BashDecoratedOperator":
                assert "KEEP_" not in result  # the retention constants were filled in
    assert sorted(set(calls)) == sorted(steps)
    labels = {v for c in contexts for v in c.values()}  # mapped tasks set their UI label
    assert labels == {"copper_mine", "copper_mine / low", "copper_mine / batch 1", "damped_momentum from 2026-07"}


def test_every_task_alerts_on_failure(bag):
    from infra import alerts
    assert all(t.on_failure_callback in (alerts.notify_failure, [alerts.notify_failure])
               for d in bag.dags.values() for t in d.tasks)
