"""Monthly commodity prices from FRED (IMF primary commodity prices + EIA Henry Hub), in USD. No API key needed."""
import io

import pandas as pd
import requests

from infra.sources import checks

NAME = "fred_commodities"
URL = "https://fred.stlouisfed.org/graph/fredgraph.csv?id={}"
# FRED series -> region name used in config.yaml. Units: metals USD/tonne, uranium USD/lb, gas USD/MMBtu.
SERIES = {"PCOPPUSDM": "COPPER", "PNICKUSDM": "NICKEL", "PALUMUSDM": "ALUMINUM", "PURANUSDM": "URANIUM",
          "MHHNGSP": "HENRY_HUB"}


def parse(csv) -> pd.DataFrame:
    """Wide FRED CSV (one column per series) -> date, region, price."""
    wide = pd.read_csv(csv, parse_dates=["observation_date"]).rename(columns={"observation_date": "date"})
    df = wide.melt(id_vars="date", var_name="series", value_name="price").dropna(subset=["price"])
    return df.assign(region=df["series"].map(SERIES))[["date", "region", "price"]].reset_index(drop=True)


def fetch(regions: list[str]) -> pd.DataFrame:
    r = requests.get(URL.format(",".join(SERIES)), timeout=120)
    r.raise_for_status()
    return parse(io.StringIO(r.text))


def validate(df: pd.DataFrame, regions: list[str], today: pd.Timestamp | None = None) -> None:
    # Checks its own series, not the global regions list: other sources own the other regions.
    problems = checks.missing_regions(df, list(SERIES.values()))
    for region, g in df.groupby("region"):
        problems += [f"{region} {p}" for p in checks.stale(g, today)]
    if (df["price"] <= 0).any():
        problems.append("non-positive prices")
    checks.raise_if(problems, NAME)
