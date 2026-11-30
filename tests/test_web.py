from pathlib import Path

import pandas as pd
import pytest
from streamlit.testing.v1 import AppTest

from infra import pipeline, project, storage

APP = str(Path(__file__).parent.parent / "web" / "app.py")


@pytest.fixture
def app():
    return AppTest.from_file(APP, default_timeout=60)


def test_empty_datastore_explains_what_to_run(app):
    app.run()
    assert not app.exception
    assert any("value_projects" in i.value for i in app.info)
    assert any("ingest" in i.value for i in app.info)


def test_shows_valuations_prices_and_reacts_to_sliders(app, cfg, prices):
    storage.write(prices, "raw", "fred_commodities", "latest.parquet")
    storage.write(pd.DataFrame({"region": ["COPPER", "HENRY_HUB"], "as_of": "2026-09", "horizon_month": "2026-12",
                                "current_value": [14_000.0, 3.0], "forecast_value": [13_500.0, 3.1],
                                "model_version": 1, "holdout_mae": 0.1, "method": ["no_change", "model"]}),
                  "forecasts", "commodity_price", "as_of=2026-09.parquet")
    pipeline.value_projects(cfg, today=pd.Timestamp("2026-11-29"))
    pipeline.save_scenarios([pipeline.scenario_value(cfg, n, s) for n in project.load() for s in ("low", "base", "high")],
                            today=pd.Timestamp("2026-11-29"))
    pipeline.save_monte_carlo([pipeline.simulate_batch(cfg, n, 0) for n in project.load()], today=pd.Timestamp("2026-11-29"))
    storage.write(pd.DataFrame({"region": ["COPPER"], "candidate": ["damped_momentum"], "error": [0.07],
                                "no_change_error": [0.06], "tests": [8], "beats_no_change": [False]}),
                  "backtest", "commodity_price.parquet")

    app.run()
    assert not app.exception
    labels = [m.label for m in app.metric]
    assert labels.count("NPV") == len(project.load()) + 1  # one card per project, plus the project tab
    project_npv = app.metric[-3].value
    assert any("variable" in d.value.columns for d in app.dataframe)  # sensitivity table on the project tab

    app.slider[1].set_value(-30).run()  # capex -30%
    assert not app.exception
    assert app.metric[-3].value != project_npv and app.metric[-3].delta
    assert any("2026-09 forecast" in c.value for c in app.caption)
    app.selectbox[1].set_value("COPPER").run()
    assert any("model did worse" in c.value for c in app.caption)
    assert any("typical 3-month move" in c.value and "±" in c.value for c in app.caption)
    assert any("NPV range from" in m.value for m in app.markdown)
    assert any("Walk-forward backtest" in m.value for m in app.markdown)
    app.selectbox[1].set_value("NICKEL").run()  # price history but no published forecast
    assert not app.exception
    assert not any("forecast made" in c.value for c in app.caption)


def test_series_without_prices_explains_instead_of_showing_nan(app, cfg, prices):
    storage.write(prices[prices["region"] != "URANIUM"], "raw", "fred_commodities", "latest.parquet")
    app.run()
    app.selectbox[1].set_value("URANIUM").run()
    assert not app.exception
    assert any("Not enough prices" in i.value for i in app.info)
    assert not any("nan" in c.value for c in app.caption)


@pytest.mark.parametrize("name", ["copper_mine", "helium_plant"])  # price from a forecast / a fixed price
def test_selling_price_slider_moves_npv(app, name):
    app.run()
    app.selectbox[0].set_value(name).run()
    before = app.metric[-3].value
    app.slider[0].set_value(-20).run()
    assert not app.exception
    assert app.metric[-3].value != before
