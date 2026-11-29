"""The steps the DAGs run. Plain functions, so they can be tested and run without Airflow."""
import mlflow
import numpy as np
import pandas as pd

from infra import monitoring, project, storage
from infra.config import Config, Forecast
from infra.features import build_features
from infra.model import beats_no_change, load_production, split, train_evaluate_promote, use_experiment
from infra.sources import SOURCES


def ingest(source: str, cfg: Config, today: pd.Timestamp | None = None) -> int:
    """Fetch a source, keep an immutable snapshot, validate, then make it the latest version.

    A source that fails validation raises before `latest` changes, so downstream DAGs aren't triggered.
    """
    regions = list(cfg.regions)
    df = SOURCES[source].fetch(regions)
    storage.write(df, "raw", source, f"fetched={pd.Timestamp.today():%Y-%m-%d}.parquet")
    SOURCES[source].validate(df, regions, today)
    storage.write(df, "raw", source, "latest.parquet")
    return len(df)


def _tables(fc: Forecast) -> dict[str, pd.DataFrame]:
    return {s: storage.read("raw", s, "latest.parquet") for s in fc.sources}


def _latest_month(fc: Forecast) -> str:
    return f"{storage.read('raw', fc.target_source, 'latest.parquet')['date'].max():%Y-%m}"


def has_new_month(fc: Forecast) -> bool:
    state = storage.read_json("state", f"{fc.name}.json", default={})
    return state.get("last_trained_month") != _latest_month(fc)


def train(fc: Forecast, cfg: Config) -> dict:
    metrics = train_evaluate_promote(fc, build_features(fc, _tables(fc)), list(cfg.regions))
    storage.write_json({"last_trained_month": metrics["data_month"]}, "state", f"{fc.name}.json")
    return metrics


def publish(fc: Forecast) -> pd.DataFrame | None:
    """Forecast each region from its latest month with the production model; keep every month's forecasts.

    A region where the model lost to "no change" on the holdout publishes no change (method = no_change).
    """
    production = load_production(fc.name)
    if production is None:
        return None  # nothing has passed the gate yet
    model, version = production
    df = build_features(fc, _tables(fc))
    latest = df[df["date"] == df.groupby("region")["date"].transform("max")]
    use_model = latest["region"].isin(beats_no_change(model, split(df, fc)[1]))  # regions with no holdout: no change
    out = pd.DataFrame({
        "region": latest["region"],
        "as_of": latest["date"].dt.strftime("%Y-%m"),
        "horizon_month": (latest["date"] + pd.DateOffset(months=fc.horizon_months)).dt.strftime("%Y-%m"),
        "current_value": latest["value"].round(2),
        "forecast_value": (latest["value"] * np.exp(np.where(use_model, model.predict(latest), 0.0))).round(2),
        "method": np.where(use_model, "model", "no_change"),
        **version,
    })
    storage.write(out, "forecasts", fc.name, f"as_of={out['as_of'].max()}.parquet")
    return out


def monitor(fc: Forecast) -> pd.DataFrame:
    files = storage.list_files("forecasts", fc.name)
    history = pd.concat([storage.read("forecasts", fc.name, f) for f in files]) if files else pd.DataFrame()
    actuals = _tables(fc)[fc.target_source].rename(columns={fc.target_column: "value"})
    report = monitoring.score(history, actuals)
    storage.write(report, "monitoring", f"{fc.name}.parquet")
    if not report.empty:
        use_experiment(fc.name)
        with mlflow.start_run(run_name=f"monitor {report['as_of'].max()}"):
            mlflow.set_tag("type", "monitoring")
            mlflow.log_metric("live_mae_latest", float(report.iloc[-1]["live_mae"]))
    monitoring.check(report, fc.max_error_ratio)
    return report


def value_project(cfg: Config, name: str) -> dict:
    """One project's valuation on the latest published forecasts, as JSON-safe records (passed between Airflow tasks)."""
    forecasts = project.latest_forecasts(cfg.forecasts)
    p = project.load()[name]
    summary, cf = project.value(name, p, forecasts)
    records = lambda df: df.astype(object).where(df.notna(), None).to_dict("records")  # NaN is not valid JSON
    return {"summary": summary, "cash_flows": records(cf), "sensitivity": records(project.sensitivity(name, p, forecasts))}


def save_valuations(results: list[dict], today: pd.Timestamp | None = None) -> pd.DataFrame:
    """Write every project's valuation, cash flows and sensitivity; keep every month's files."""
    summary = pd.DataFrame([r["summary"] for r in results])
    as_of = f"as_of={(today or pd.Timestamp.today()):%Y-%m}.parquet"
    storage.write(summary, "valuations", as_of)
    storage.write(pd.DataFrame([row for r in results for row in r["cash_flows"]]), "cash_flows", as_of)
    storage.write(pd.DataFrame([row for r in results for row in r["sensitivity"]]), "sensitivity", as_of)
    return summary


def value_projects(cfg: Config, today: pd.Timestamp | None = None) -> pd.DataFrame:
    """Value every project in projects.yaml (the same steps the value_projects DAG runs, in one process)."""
    return save_valuations([value_project(cfg, name) for name in project.load()], today)
