import pandas as pd
from fastapi.testclient import TestClient

from infra import storage
from src.app import app

client = TestClient(app)


def test_health_reports_environment(monkeypatch):
    assert client.get("/health").json() == {"status": "ok", "env": "dev"}
    monkeypatch.setenv("INFRA_ENV", "prod")
    assert client.get("/health").json()["env"] == "prod"


def test_no_forecasts_yet():
    assert client.get("/forecast/copper").status_code == 503


def test_forecast_serves_latest_month(cfg):
    assert client.get("/regions").json() == cfg.regions
    row = {"region": "COPPER", "horizon_month": "2027-01", "current_value": 600000.0, "model_version": 1}
    storage.write(pd.DataFrame([{**row, "as_of": "2026-09", "forecast_value": 1.0}]), "forecasts", "commodity_price", "as_of=2026-09.parquet")
    storage.write(pd.DataFrame([{**row, "as_of": "2026-10", "forecast_value": 606000.0}]), "forecasts", "commodity_price", "as_of=2026-10.parquet")
    body = client.get("/forecast/copper").json()
    assert body["forecast_value"] == 606000.0 and body["name"] == "Copper (USD/t)" and "FRED" in body["source"]
    assert client.get("/forecast/TORONTO").status_code == 404
    assert client.get("/forecast/copper?target=home_price").status_code == 404


def test_project_serves_latest_valuation_with_cash_flows():
    assert client.get("/project/copper_mine").status_code == 503
    summary = pd.DataFrame([{"project": "copper_mine", "segment": "critical_minerals", "npv": 1.0e9, "irr": 0.15,
                             "payback_years": 8.0, "discount_rate": 0.08, "forecast_as_of": None}])
    cf = pd.DataFrame({"year": [0, 1], "fcf": [-100.0, 150.0], "project": "copper_mine"})
    storage.write(summary, "valuations", "as_of=2026-11.parquet")
    storage.write(cf, "cash_flows", "as_of=2026-11.parquet")
    body = client.get("/project/copper_mine").json()
    assert body["npv"] == 1.0e9 and body["as_of"] == "2026-11" and body["forecast_as_of"] is None
    assert body["cash_flows"] == [{"year": 0, "fcf": -100.0}, {"year": 1, "fcf": 150.0}]
    assert client.get("/project/nope").status_code == 404
