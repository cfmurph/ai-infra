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
    assert storage.list_files("valuations") == storage.list_files("cash_flows") == storage.list_files("sensitivity") \
        == ["as_of=2026-11.parquet"]


BASE = {"segment": "power", "capex": [100], "life_years": 3, "output": 10, "price": 20, "unit_cost": 10,
        "tax_rate": 0.5, "discount_rate": 0.1}


def fcf(**fields):
    return project.cash_flows({**BASE, **fields}, {})[0]["fcf"].tolist()


def test_optional_fields_default_to_todays_result():
    assert fcf() == [-100, 50, 50, 50]  # margin 100/yr, half taxed
    assert fcf(depreciation_years=0, decline_rate=0, ramp_years=0, closure_cost=0, fx_usdcad=1.0) == fcf()


def test_depreciation_shields_tax():
    # 100 capex over 2 years = 50/yr: taxable 100 - 50 = 50, tax 25, then full tax in year 3
    assert fcf(depreciation_years=2) == [-100, 75, 75, 50]


def test_decline_rate_shrinks_output_each_year():
    # output 10, 9, 8.1 -> margin 100, 90, 81, half taxed
    assert fcf(decline_rate=0.1) == pytest.approx([-100, 50, 45, 40.5])


def test_ramp_years_reach_full_output_linearly():
    # output 5, 10, 10
    assert fcf(ramp_years=2) == [-100, 25, 50, 50]


def test_closure_cost_paid_in_last_operating_year():
    assert fcf(closure_cost=30) == [-100, 50, 50, 35]  # closure is tax-deductible: tax (100 - 30) / 2


def test_fx_converts_cad_costs_to_usd():
    # capex 125 CAD = 100 USD, unit cost 12.5 CAD = 10 USD; price stays USD
    assert fcf(capex=[125], unit_cost=12.5, fx_usdcad=1.25) == fcf()


def test_helium_irr_falls_with_a_decline_rate():
    p = {k: v for k, v in project.load()["helium_plant"].items() if k != "decline_rate"}
    base = project.value("h", p, {})[0]["irr"]
    assert project.value("h", {**p, "decline_rate": 0.1}, {})[0]["irr"] < base


def test_sensitivity_moves_each_variable_both_ways():
    s = project.sensitivity("x", BASE, {}).set_index(["variable", "change"])
    assert len(s) == 6
    base_npv = project.value("x", BASE, {})[0]["npv"]
    assert s.loc[("price", 0.2), "npv"] > base_npv > s.loc[("price", -0.2), "npv"]
    assert s.loc[("capex", -0.2), "npv"] > base_npv > s.loc[("capex", 0.2), "npv"]
    assert s.loc[("discount_rate", -0.2), "npv"] > base_npv > s.loc[("discount_rate", 0.2), "npv"]
    assert s.loc[("capex", 0.2), "npv"] == pytest.approx(base_npv - 20)  # capex paid in year 0, undiscounted


def test_value_project_records_survive_json_and_save_like_one_pass(cfg):
    import json
    names = list(project.load())
    results = [pipeline.value_project(cfg, n) for n in names]
    json.dumps(results, allow_nan=False)  # Airflow stores task results as JSON; NaN would be rejected
    a = pipeline.save_valuations(json.loads(json.dumps(results)), today=pd.Timestamp("2026-11-29"))
    b = pipeline.value_projects(cfg, today=pd.Timestamp("2026-11-29"))
    pd.testing.assert_frame_equal(a, b)
    assert set(storage.read("cash_flows", "as_of=2026-11.parquet")["project"]) == set(names)


def test_fx_latest_reads_the_newest_bank_of_canada_rate(tmp_path):
    storage.write(pd.DataFrame({"date": pd.to_datetime(["2026-10-01", "2026-11-01"]), "usdcad": [1.38, 1.42]}),
                  "raw", "boc_fx", "latest.parquet")
    (tmp_path / "p.yaml").write_text("projects:\n  x: {fx_usdcad: latest}\n  y: {fx_usdcad: 1.3}\n  z: {}\n")
    assert project.load(tmp_path / "p.yaml") == {"x": {"fx_usdcad": 1.42}, "y": {"fx_usdcad": 1.3}, "z": {}}


def test_scaled_multiplies_price_capex_rate_and_fuel():
    p = project.load()["alberta_gas_plant"]
    q = project.scaled(p, price=0.5, capex=2, discount_rate=1.5, fuel=0.5)
    assert q["price"] == p["price"] * 0.5 and q["capex"] == [c * 2 for c in p["capex"]]
    assert q["discount_rate"] == p["discount_rate"] * 1.5
    assert q["fuel"]["price"]["long_term"] == p["fuel"]["price"]["long_term"] * 0.5
    assert project.scaled(p) == p
    with pytest.raises(TypeError):
        project.scaled(p, opex=2)  # an unknown deck key fails loudly


def test_simulate_is_reproducible_and_centred_on_the_base_case():
    p = project.load()["copper_mine"]
    a = project.simulate(p, {}, runs=50, seed=[0, 1], price_sd=0.25, capex_sd=0.15)
    assert a == project.simulate(p, {}, runs=50, seed=[0, 1], price_sd=0.25, capex_sd=0.15)
    assert a != project.simulate(p, {}, runs=50, seed=[1, 1], price_sd=0.25, capex_sd=0.15)
    flat = project.simulate(p, {}, runs=3, seed=0, price_sd=0, capex_sd=0)
    assert flat == pytest.approx([project.value("copper_mine", p, {})[0]["npv"]] * 3)


def test_simulate_moves_fuel_and_keeps_a_fixed_contract_price():
    gas = project.load()["alberta_gas_plant"]  # fixed PPA price (price_sd: 0) and a fuel price
    spread = lambda q: np.ptp(project.simulate(q, {}, runs=50, seed=0, price_sd=0.25, capex_sd=0))
    assert spread(gas) > 0  # fuel draws move the NPV
    assert spread({**gas, "fuel": {**gas["fuel"], "per_unit": 0}}) == pytest.approx(0, abs=1)  # and nothing else did


def test_scenarios_rank_low_base_high(cfg):
    rows = [pipeline.scenario_value(cfg, "copper_mine", s) for s in project.settings("scenarios")]
    npv = {r["scenario"]: r["npv"] for r in rows}
    assert npv["low"] < npv["base"] < npv["high"]
    assert npv["base"] == pytest.approx(project.value("copper_mine", project.load()["copper_mine"], {})[0]["npv"])
    pipeline.save_scenarios(rows, today=pd.Timestamp("2026-11-29"))
    assert len(storage.read("scenarios", "as_of=2026-11.parquet")) == len(rows)


def test_monte_carlo_batches_combine_into_ranges(cfg):
    import json
    batches = [pipeline.simulate_batch(cfg, "copper_mine", b) for b in range(2)]
    json.dumps(batches, allow_nan=False)
    out = pipeline.save_monte_carlo(batches, today=pd.Timestamp("2026-11-29")).iloc[0]
    mc = project.settings("monte_carlo")
    assert out["runs"] == 2 * (mc["runs"] // mc["batches"])
    assert out["p10"] < out["p50"] < out["p90"] and 0 <= out["loss_chance"] <= 1
