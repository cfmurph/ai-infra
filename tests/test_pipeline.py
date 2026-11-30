import types

import pandas as pd
import pytest

from infra import pipeline, storage
from infra.sources import SOURCES


def _source(df, problem=None):
    def validate(data, regions, today=None):
        if problem:
            raise ValueError(problem)
    return types.SimpleNamespace(NAME="fake", fetch=lambda regions: df, validate=validate)


def test_ingest_keeps_bad_data_out_of_latest(cfg, monkeypatch):
    good = pd.DataFrame({"date": pd.to_datetime(["2026-09-01"]), "x": [1.0]})
    monkeypatch.setitem(SOURCES, "fake", _source(good))
    assert pipeline.ingest("fake", cfg) == 1

    monkeypatch.setitem(SOURCES, "fake", _source(good.assign(x=-1.0), problem="bad data"))
    with pytest.raises(ValueError, match="bad data"):
        pipeline.ingest("fake", cfg)
    assert storage.read("raw", "fake", "latest.parquet")["x"].tolist() == [1.0]  # last good version stays
    snapshot = next(f for f in storage.list_files("raw", "fake") if f.startswith("fetched="))
    assert storage.read("raw", "fake", snapshot)["x"].tolist() == [-1.0]  # but the download is kept


def test_monitor_saves_its_report_before_alerting(fc, boc):
    storage.write(boc, "raw", "boc_rates", "latest.parquet")
    storage.write(pd.DataFrame({"date": pd.to_datetime(["2026-04-01"] * 2), "region": ["COPPER", "NICKEL"],
                                "price": [100.0, 200.0]}), "raw", "fred_commodities", "latest.parquet")
    old = pd.DataFrame({"region": ["COPPER", "NICKEL"], "as_of": "2026-01", "horizon_month": "2026-04",
                        "current_value": [100.0, 200.0], "forecast_value": [101.0, 198.0], "model_version": 1,
                        "holdout_mae": 0.01})
    storage.write(old, "forecasts", fc.name, "as_of=2026-01.parquet")
    assert len(pipeline.monitor(fc)) == 1  # ~1% error vs 1% holdout: no alert

    # A newer file with the `method` column and forecasts that missed badly.
    storage.write(old.assign(as_of="2026-02", forecast_value=[130.0, 150.0], method="model"),
                  "forecasts", fc.name, "as_of=2026-02.parquet")
    with pytest.raises(ValueError, match="drifted"):
        pipeline.monitor(fc)
    assert len(storage.read("monitoring", f"{fc.name}.parquet")) == 2


def test_backtest_trains_only_on_what_was_known(fc, cfg, tables, monkeypatch):
    for name, df in tables.items():
        storage.write(df, "raw", name, "latest.parquet")
    origins = pipeline.backtest_origins(fc)
    assert len(origins) == fc.holdout_months // fc.horizon_months and origins == sorted(origins)

    seen = []
    real = pipeline.ForecastModel

    class Spy(real):
        def fit(self, df):
            seen.append(df["date"].max())
            return super().fit(df)

    monkeypatch.setattr(pipeline, "ForecastModel", Spy)
    rows = [r for o in origins for r in pipeline.backtest(fc, cfg, "gradient_boosting", o)]
    for origin, last_train in zip(origins, seen):
        assert last_train + pd.DateOffset(months=fc.horizon_months) < pd.Timestamp(origin)
    summary = pipeline.save_backtest(fc, rows)
    assert set(summary["region"]) == set(cfg.regions) and (summary["tests"] == len(origins)).all()
    assert summary["beats_no_change"].dtype == bool


def test_prune_snapshots_keeps_latest_and_recent(cfg):
    df = pd.DataFrame({"x": [1]})
    for f in ["fetched=2025-01-05.parquet", "fetched=2026-06-01.parquet", "latest.parquet"]:
        storage.write(df, "raw", "fred_commodities", f)
    assert pipeline.prune_snapshots(keep_months=12, today=pd.Timestamp("2026-11-29")) == 1
    assert storage.list_files("raw", "fred_commodities") == ["fetched=2026-06-01.parquet", "latest.parquet"]


def test_monthly_report_saves_markdown(cfg):
    pipeline.value_projects(cfg, today=pd.Timestamp("2026-11-29"))
    text = pipeline.monthly_report(today=pd.Timestamp("2026-11-29"))
    assert "## Valuations (as of 2026-11)" in text and "copper_mine" in text and "Scenarios" not in text
    assert storage.list_files("reports") == ["2026-11.md"]


@pytest.mark.parametrize("save", [pipeline.save_valuations, pipeline.save_scenarios, pipeline.save_monte_carlo])
def test_saving_nothing_keeps_the_previous_files(save):
    with pytest.raises(ValueError, match="previous files are kept"):
        save([])
