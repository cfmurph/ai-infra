"""Serve the latest published forecasts and project valuations. Run: uvicorn src.app:app"""
import os

from fastapi import FastAPI, HTTPException

from infra import storage
from infra.config import load

CFG = load()
SOURCE = "Source: IMF primary commodity prices and EIA Henry Hub via FRED; Bank of Canada"
app = FastAPI(title="AI infrastructure forecasts and valuations")


@app.get("/health")
def health():
    return {"status": "ok", "env": os.environ.get("INFRA_ENV", "dev")}


@app.get("/regions")
def regions():
    return CFG.regions


@app.get("/forecast/{region}")
def forecast(region: str, target: str = "commodity_price"):
    if target not in CFG.forecasts:
        raise HTTPException(404, f"Unknown target {target!r}; options: {sorted(CFG.forecasts)}")
    files = storage.list_files("forecasts", target)  # read per request, so new forecasts appear without a restart
    if not files:
        raise HTTPException(503, f"No forecasts yet: run the forecast_{target} DAG")
    df = storage.read("forecasts", target, files[-1])
    rows = df[df["region"] == region.upper()]
    if rows.empty:
        raise HTTPException(404, f"Unknown region {region!r}; see /regions")
    row = rows.iloc[0]
    return {
        "region": row["region"], "name": CFG.regions.get(row["region"], row["region"]), "target": target,
        "as_of": row["as_of"], "horizon_month": row["horizon_month"],
        "current_value": float(row["current_value"]), "forecast_value": float(row["forecast_value"]),
        "model_version": int(row["model_version"]), "method": row.get("method", "model"), "source": SOURCE,
    }


def _records(df):
    return df.astype(object).where(df.notna(), None).to_dict("records")  # NaN is not valid JSON


@app.get("/project/{name}")
def project(name: str):
    files = storage.list_files("valuations")
    if not files:
        raise HTTPException(503, "No valuations yet: run the value_projects DAG")
    summary = storage.read("valuations", files[-1])
    rows = summary[summary["project"] == name]
    if rows.empty:
        raise HTTPException(404, f"Unknown project {name!r}; options: {sorted(summary['project'])}")
    cf = storage.read("cash_flows", files[-1])
    return {**_records(rows)[0], "as_of": files[-1].removeprefix("as_of=").removesuffix(".parquet"),
            "cash_flows": _records(cf[cf["project"] == name].drop(columns="project"))}
