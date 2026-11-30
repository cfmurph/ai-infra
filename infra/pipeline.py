"""The steps the DAGs run. Plain functions, so they can be tested and run without Airflow."""
import zlib

import mlflow
import numpy as np
import pandas as pd

from infra import monitoring, project, storage
from infra.config import Config, Forecast
from infra.features import build_features, feature_columns
from infra.model import (CANDIDATES, ForecastModel, beats_no_change, load_production, split, train_evaluate_promote,
                         use_experiment)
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


def _as_of(today: pd.Timestamp | None) -> str:
    return f"as_of={(today or pd.Timestamp.today()):%Y-%m}.parquet"


def _require(results: list, what: str) -> None:
    """Refuse to replace a month's results with nothing (every upstream task failed)."""
    if not results:
        raise ValueError(f"no {what} to save: every upstream task failed; the previous files are kept")


def value_project(cfg: Config, name: str) -> dict:
    """One project's valuation on the latest published forecasts, as JSON-safe records (passed between Airflow tasks)."""
    forecasts = project.latest_forecasts(cfg.forecasts)
    p = project.load()[name]
    summary, cf = project.value(name, p, forecasts)
    records = lambda df: df.astype(object).where(df.notna(), None).to_dict("records")  # NaN is not valid JSON
    return {"summary": summary, "cash_flows": records(cf), "sensitivity": records(project.sensitivity(name, p, forecasts))}


def save_valuations(results: list[dict], today: pd.Timestamp | None = None) -> pd.DataFrame:
    """Write every project's valuation, cash flows and sensitivity; keep every month's files."""
    _require(results, "valuations")
    summary = pd.DataFrame([r["summary"] for r in results])
    as_of = _as_of(today)
    storage.write(summary, "valuations", as_of)
    storage.write(pd.DataFrame([row for r in results for row in r["cash_flows"]]), "cash_flows", as_of)
    storage.write(pd.DataFrame([row for r in results for row in r["sensitivity"]]), "sensitivity", as_of)
    return summary


def value_projects(cfg: Config, today: pd.Timestamp | None = None) -> pd.DataFrame:
    """Value every project in projects.yaml (the same steps the value_projects DAG runs, in one process)."""
    return save_valuations([value_project(cfg, name) for name in project.load()], today)




# --- scenarios: each project valued under each price deck in projects.yaml `scenarios:` ----------------------

def scenario_value(cfg: Config, name: str, scenario: str) -> dict:
    deck = project.settings("scenarios")[scenario]
    summary, _ = project.value(name, project.scaled(project.load()[name], **deck), project.latest_forecasts(cfg.forecasts))
    return {**summary, "scenario": scenario}


def save_scenarios(rows: list[dict], today: pd.Timestamp | None = None) -> pd.DataFrame:
    _require(rows, "scenarios")
    df = pd.DataFrame(rows)
    storage.write(df, "scenarios", _as_of(today))
    return df


# --- Monte Carlo: NPV ranges from random price and capex draws, in batches per project -------------------------

def simulate_batch(cfg: Config, name: str, batch: int) -> dict:
    mc = project.settings("monte_carlo")
    seed = [batch, zlib.crc32(name.encode())]  # same project and batch -> same draws, so reruns reproduce
    npvs = project.simulate(project.load()[name], project.latest_forecasts(cfg.forecasts), mc["runs"] // mc["batches"],
                            seed, mc["price_sd"], mc["capex_sd"])
    return {"project": name, "npvs": npvs}


def save_monte_carlo(batches: list[dict], today: pd.Timestamp | None = None) -> pd.DataFrame:
    """P10/P50/P90 NPV and the chance of losing money, per project."""
    _require(batches, "Monte Carlo batches")
    df = pd.DataFrame([{"project": b["project"], "npv": v} for b in batches for v in b["npvs"]])
    out = df.groupby("project")["npv"].agg(
        p10=lambda x: x.quantile(0.1), p50="median", p90=lambda x: x.quantile(0.9),
        loss_chance=lambda x: (x < 0).mean(), runs="size").reset_index()
    storage.write(out, "monte_carlo", _as_of(today))
    return out


# --- backtest: walk-forward test of each candidate model, scored per series ----------------------------------

def backtest_origins(fc: Forecast) -> list[str]:
    """Months to forecast from: the last holdout_months with known outcomes, one per horizon so tests don't overlap."""
    last = build_features(fc, _tables(fc)).dropna(subset=["target"])["date"].max()
    return [f"{last - pd.DateOffset(months=k):%Y-%m-%d}" for k in range(fc.holdout_months - 1, -1, -fc.horizon_months)]


def backtest(fc: Forecast, cfg: Config, candidate: str, origin: str) -> list[dict]:
    """Train `candidate` on only what was known at `origin`, forecast from there, and score it per series."""
    df = build_features(fc, _tables(fc))
    labeled, start = df.dropna(subset=["target"]), pd.Timestamp(origin)
    train = labeled[(labeled["date"] < start - pd.DateOffset(months=fc.horizon_months))
                    & (labeled["date"] >= fc.train_start)]  # targets of these rows were known by `origin`
    test = labeled[labeled["date"] == start]
    model = ForecastModel(CANDIDATES[candidate](), feature_columns(df), list(cfg.regions)).fit(train)
    return [{"candidate": candidate, "origin": origin, "region": region, "error": float(abs(actual - predicted)),
             "no_change_error": float(abs(actual))}
            for region, actual, predicted in zip(test["region"], test["target"], model.predict(test))]


def save_backtest(fc: Forecast, rows: list[dict]) -> pd.DataFrame:
    """Average error per series and candidate, against predicting no change."""
    summary = (pd.DataFrame(rows).groupby(["region", "candidate"], as_index=False)
               .agg(error=("error", "mean"), no_change_error=("no_change_error", "mean"), tests=("origin", "nunique")))
    summary["beats_no_change"] = summary["error"] < summary["no_change_error"]
    storage.write(summary, "backtest", f"{fc.name}.parquet")
    return summary


# --- maintenance ---------------------------------------------------------------------------------------------

def prune_snapshots(keep_months: int, today: pd.Timestamp | None = None) -> int:
    """Delete raw download snapshots older than keep_months. latest.parquet is never touched."""
    cutoff = f"fetched={(today or pd.Timestamp.today()) - pd.DateOffset(months=keep_months):%Y-%m-%d}"
    old = [(source, f) for source in storage.list_files("raw") for f in storage.list_files("raw", source)
           if f.startswith("fetched=") and f[:len(cutoff)] < cutoff]
    for source, f in old:
        storage.delete("raw", source, f)
    return len(old)


# --- monthly report ------------------------------------------------------------------------------------------

def monthly_report(today: pd.Timestamp | None = None) -> str:
    """A markdown summary of the latest valuations, scenarios and NPV ranges, saved under reports/."""
    month = f"{(today or pd.Timestamp.today()):%Y-%m}"
    parts = [f"# AI infrastructure report, {month}"]
    for title, folder in [("Valuations", "valuations"), ("Scenarios", "scenarios"), ("NPV ranges (Monte Carlo)", "monte_carlo")]:
        if files := storage.list_files(folder):
            parts += [f"## {title} (as of {files[-1][6:13]})", "```", storage.read(folder, files[-1]).round(3).to_string(index=False), "```"]
    text = "\n\n".join(parts)
    storage.write_text(text, "reports", f"{month}.md")
    return text
