import numpy as np
import pandas as pd
import pytest

from infra import pipeline, project, storage


def test_npv_irr_payback_on_a_hand_checked_cash_flow():
    fcf = [-100, 30, 30, 30, 30]
    assert project.npv(0.0, fcf) == pytest.approx(20)
    assert project.irr(fcf) == pytest.approx(0.0771, abs=1e-4)
    assert project.npv(project.irr(fcf), fcf) == pytest.approx(0, abs=1e-6)
    assert project.payback_years(fcf) == 4
    assert project.irr([-100, 10]) == pytest.approx(-0.9) and project.payback_years([-100, 10]) is None
    assert project.irr([-100, -10]) is None  # never recovers


def test_price_path_fades_from_forecast_to_long_term():
    forecasts = {"commodity_price": pd.DataFrame({"region": ["COPPER"], "forecast_value": [15_000.0], "as_of": ["2026-09"]})}
    spec = {"forecast": "commodity_price/COPPER", "long_term": 10_000}
    prices, as_of = project.price_path(spec, 8, forecasts)
    assert as_of == "2026-09"
    assert prices[0] == 15_000 and prices[project.FADE_YEARS:].tolist() == [10_000] * (8 - project.FADE_YEARS)
    assert np.all(np.diff(prices) <= 0)
    assert project.price_path(spec, 3, {})[0].tolist() == [10_000] * 3  # no forecast yet
    assert project.price_path(85, 2, {})[0].tolist() == [85, 85]


def test_cash_flows_build_then_operate():
    p = {"segment": "power", "capex": [100, 100], "life_years": 3, "output": 10, "price": 20, "unit_cost": 2,
         "fuel": {"per_unit": 2.0, "price": 4}, "tax_rate": 0.5, "discount_rate": 0.1}
    cf, _ = project.cash_flows(p, {})
    # margin per unit = 20 - (2 + 2 * 4) = 10 -> 100/yr before tax, 50 after
    assert cf["fcf"].tolist() == [-100, -100, 50, 50, 50]


def test_value_projects_writes_every_project(cfg):
    storage.write(pd.DataFrame({"region": ["COPPER", "HENRY_HUB"], "forecast_value": [12_000.0, 3.0],
                                "as_of": "2026-09"}), "forecasts", "commodity_price", "as_of=2026-09.parquet")
    out = pipeline.value_projects(cfg, today=pd.Timestamp("2026-11-29"))
    assert set(out["project"]) == set(project.load())
    assert out.set_index("project").loc["copper_mine", "forecast_as_of"] == "2026-09"
    assert storage.list_files("valuations") == storage.list_files("cash_flows") == ["as_of=2026-11.parquet"]
