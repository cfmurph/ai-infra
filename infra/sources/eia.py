"""EIA API v2: Henry Hub spot and NYMEX near-month futures, monthly, USD/MMBtu. Needs EIA_API_KEY."""
import os

import pandas as pd
import requests

from infra.sources import checks

NAME = "eia"
URL = "https://api.eia.gov/v2/natural-gas/pri/fut/data/"
SERIES = {"RNGWHHD": "henry_hub_spot", "RNGC1": "henry_hub_futures_1m"}


def parse(body: dict) -> pd.DataFrame:
    """EIA v2 JSON (long: period, series, value) -> date plus one column per series."""
    long = pd.DataFrame(body["response"]["data"])
    wide = long.pivot(index="period", columns="series", values="value").rename(columns=SERIES)
    wide = wide.astype(float).rename_axis(columns=None).reset_index()
    return wide.assign(date=pd.to_datetime(wide.pop("period"), format="%Y-%m"))[["date", *SERIES.values()]]


def fetch(regions: list[str]) -> pd.DataFrame:
    params = {"api_key": os.environ["EIA_API_KEY"], "frequency": "monthly", "data[0]": "value",
              "facets[series][]": list(SERIES), "start": "2005-01", "length": 5000}
    r = requests.get(URL, params=params, timeout=120)
    r.raise_for_status()
    return parse(r.json())


def validate(df: pd.DataFrame, regions: list[str], today: pd.Timestamp | None = None) -> None:
    problems = checks.stale(df, today) + checks.missing_recent(df, list(SERIES.values()))
    if (df[list(SERIES.values())] <= 0).any().any():
        problems.append("non-positive prices")
    checks.raise_if(problems, NAME)
