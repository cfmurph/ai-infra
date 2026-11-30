"""Project valuation: annual cash flows, NPV, IRR and payback from projects.yaml plus the latest price forecasts."""
import os
from pathlib import Path

import numpy as np
import pandas as pd
import yaml

from infra import storage

DEFAULT_PATH = Path(__file__).resolve().parent.parent / "projects.yaml"
# A 3-month forecast says nothing about year 15, so prices move linearly from the forecast to the
# long-term assumption over this many years.
FADE_YEARS = 5


def _read(path: str | Path | None = None) -> dict:
    return yaml.safe_load(Path(path or os.environ.get("INFRA_PROJECTS", DEFAULT_PATH)).read_text())


def settings(section: str, path: str | Path | None = None) -> dict:
    """A section of projects.yaml besides `projects`: `scenarios` or `monte_carlo`."""
    return _read(path)[section]


def load(path: str | Path | None = None) -> dict[str, dict]:
    projects = _read(path)["projects"]
    for p in projects.values():
        if p.get("fx_usdcad") == "latest":
            p["fx_usdcad"] = float(storage.read("raw", "boc_fx", "latest.parquet")["usdcad"].dropna().iloc[-1])
    return projects


def latest_forecasts(names) -> dict[str, pd.DataFrame]:
    """The most recent published forecasts for each forecast name that has any."""
    return {n: storage.read("forecasts", n, files[-1]) for n in names if (files := storage.list_files("forecasts", n))}


def price_path(spec, years: int, forecasts: dict[str, pd.DataFrame]) -> tuple[np.ndarray, str | None]:
    """Yearly prices for a spec that is a number, or {forecast: <forecast>/<region>, long_term: x}.

    Returns the prices and the forecast's as_of month (None when no forecast was used).
    """
    if not isinstance(spec, dict):
        return np.full(years, float(spec)), None
    name, region = spec["forecast"].split("/")
    df = forecasts.get(name, pd.DataFrame(columns=["region", "forecast_value", "as_of"]))
    row = df[df["region"] == region]
    long_term = float(spec["long_term"])
    if row.empty:  # nothing promoted yet: value on the long-term price alone
        return np.full(years, long_term), None
    start = float(row["forecast_value"].iloc[0])
    t = np.arange(years)
    return start + (long_term - start) * np.minimum(t / FADE_YEARS, 1), str(row["as_of"].iloc[0])


def cash_flows(p: dict, forecasts: dict[str, pd.DataFrame]) -> tuple[pd.DataFrame, str | None]:
    """One row per year from the first construction year: capex, revenue, opex, tax, free cash flow.

    Optional fields (defaults leave the result unchanged): depreciation_years (straight-line capex for tax),
    decline_rate (yearly output decline), ramp_years (linear ramp to full output), closure_cost (paid in the
    last operating year) and fx_usdcad (capex, unit_cost and closure_cost are then CAD; prices stay USD).
    """
    fx = p.get("fx_usdcad", 1.0)
    capex = np.asarray(p["capex"], dtype=float) / fx
    years = len(capex) + p["life_years"]
    op_year = np.arange(years) - len(capex)  # 0 in the first operating year, negative while building
    operating = op_year >= 0
    output = p["output"] * np.minimum((op_year + 1) / max(p.get("ramp_years", 0), 1), 1) \
        * (1 - p.get("decline_rate", 0)) ** np.maximum(op_year, 0) * operating
    price, as_of = price_path(p["price"], years, forecasts)
    unit_cost = np.full(years, p["unit_cost"] / fx)
    if "fuel" in p:
        fuel_price, fuel_as_of = price_path(p["fuel"]["price"], years, forecasts)
        unit_cost += p["fuel"]["per_unit"] * fuel_price
        as_of = as_of or fuel_as_of
    revenue = output * price
    opex = output * unit_cost
    dep_years = p.get("depreciation_years", 0)
    depreciation = capex.sum() / dep_years * (operating & (op_year < dep_years)) if dep_years else np.zeros(years)
    closure = np.where(op_year == p["life_years"] - 1, p.get("closure_cost", 0) / fx, 0.0)
    # shortcut: no loss carry-forward or debt, so loss years pay zero tax; add those for an investment memo.
    tax = p["tax_rate"] * np.maximum(revenue - opex - depreciation - closure, 0)
    capex_by_year = np.pad(capex, (0, years - len(capex)))
    df = pd.DataFrame({"year": np.arange(years), "price": price.round(2), "capex": capex_by_year,
                       "revenue": revenue, "opex": opex, "tax": tax, "depreciation": depreciation, "closure": closure})
    df["fcf"] = df["revenue"] - df["opex"] - df["tax"] - df["capex"] - df["closure"]
    return df, as_of


def npv(rate: float, fcf) -> float:
    return float(np.sum(np.asarray(fcf) / (1 + rate) ** np.arange(len(fcf))))


def irr(fcf, lo: float = -0.99, hi: float = 1.0) -> float | None:
    """Rate where NPV is zero, by bisection; None when NPV has no sign change in [lo, hi]."""
    if npv(lo, fcf) * npv(hi, fcf) > 0:
        return None
    for _ in range(100):
        mid = (lo + hi) / 2
        lo, hi = (mid, hi) if npv(lo, fcf) * npv(mid, fcf) > 0 else (lo, mid)
    return (lo + hi) / 2


def payback_years(fcf) -> int | None:
    """Years from the first construction year until cumulative cash flow turns positive."""
    positive = np.flatnonzero(np.cumsum(fcf) >= 0)
    return int(positive[0]) if positive.size else None


def value(name: str, p: dict, forecasts: dict[str, pd.DataFrame]) -> tuple[dict, pd.DataFrame]:
    cf, as_of = cash_flows(p, forecasts)
    summary = {"project": name, "segment": p["segment"], "npv": npv(p["discount_rate"], cf["fcf"]),
               "irr": irr(cf["fcf"]), "payback_years": payback_years(cf["fcf"]),
               "discount_rate": p["discount_rate"], "forecast_as_of": as_of}
    return summary, cf.assign(project=name)


def _scale_price(spec, factor: float):
    return {**spec, "long_term": spec["long_term"] * factor} if isinstance(spec, dict) else spec * factor


def scaled(p: dict, price: float = 1.0, capex: float = 1.0, discount_rate: float = 1.0, fuel: float = 1.0) -> dict:
    """A copy of project p with its selling price, capex, discount rate and fuel price multiplied.

    A forecast price scales only its long_term value; a fixed price scales every year.
    """
    q = {**p, "price": _scale_price(p["price"], price), "capex": [c * capex for c in p["capex"]],
         "discount_rate": p["discount_rate"] * discount_rate}
    if "fuel" in p:
        q["fuel"] = {**p["fuel"], "price": _scale_price(p["fuel"]["price"], fuel)}
    return q


def simulate(p: dict, forecasts: dict[str, pd.DataFrame], runs: int, seed, price_sd: float, capex_sd: float) -> list[float]:
    """NPVs of `runs` draws where the selling price, capex and fuel price are each scaled by a lognormal factor
    with median 1. A project's own `price_sd` (0 for a fixed contract price) replaces price_sd for its selling price."""
    rng = np.random.default_rng(seed)
    npvs = []
    for price, capex, fuel in np.exp(rng.normal(0, [p.get("price_sd", price_sd), capex_sd, price_sd], (runs, 3))):
        q = scaled(p, price=price, capex=capex, fuel=fuel)
        npvs.append(npv(q["discount_rate"], cash_flows(q, forecasts)[0]["fcf"]))
    return npvs


def sensitivity(name: str, p: dict, forecasts: dict[str, pd.DataFrame], step: float = 0.2) -> pd.DataFrame:
    """NPV and IRR with price, capex and discount rate each moved by -step and +step.

    A forecast price moves only its long_term value; a fixed price moves every year. Fuel prices do not move.
    """
    rows = []
    for variable in ("price", "capex", "discount_rate"):
        for change in (-step, step):
            s, _ = value(name, scaled(p, **{variable: 1 + change}), forecasts)
            rows.append({"project": name, "variable": variable, "change": change, "npv": s["npv"], "irr": s["irr"]})
    return pd.DataFrame(rows)
