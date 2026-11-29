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


def load(path: str | Path | None = None) -> dict[str, dict]:
    return yaml.safe_load(Path(path or os.environ.get("INFRA_PROJECTS", DEFAULT_PATH)).read_text())["projects"]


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
    """One row per year from the first construction year: capex, revenue, opex, tax, free cash flow."""
    capex = np.asarray(p["capex"], dtype=float)
    years = len(capex) + p["life_years"]
    operating = np.arange(years) >= len(capex)
    price, as_of = price_path(p["price"], years, forecasts)
    unit_cost = np.full(years, float(p["unit_cost"]))
    if "fuel" in p:
        fuel_price, fuel_as_of = price_path(p["fuel"]["price"], years, forecasts)
        unit_cost += p["fuel"]["per_unit"] * fuel_price
        as_of = as_of or fuel_as_of
    revenue = p["output"] * price * operating
    opex = p["output"] * unit_cost * operating
    # shortcut: tax on operating margin with no depreciation, losses or debt; add those for an investment memo.
    tax = p["tax_rate"] * np.maximum(revenue - opex, 0)
    capex_by_year = np.pad(capex, (0, years - len(capex)))
    df = pd.DataFrame({"year": np.arange(years), "price": price.round(2), "capex": capex_by_year,
                       "revenue": revenue, "opex": opex, "tax": tax})
    df["fcf"] = df["revenue"] - df["opex"] - df["tax"] - df["capex"]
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
