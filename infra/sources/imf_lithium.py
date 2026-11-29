"""IMF Primary Commodity Prices (PCPS): lithium, monthly. No API key needed.

Unit (IMF codelist, checked 2026-11-29): USD per metric ton of 99% battery-grade lithium METAL, not carbonate or
hydroxide, so it runs several times a carbonate price.
"""
import io

import pandas as pd
import requests

from infra.sources import checks

NAME = "imf_lithium"
URL = "https://api.imf.org/external/sdmx/2.1/data/IMF.RES,PCPS/G001.PLITH.USD.M?startPeriod=2005-01"


def parse(csv) -> pd.DataFrame:
    """IMF SDMX CSV -> date, lithium_usd_t. TIME_PERIOD looks like 2025-M01."""
    df = pd.read_csv(csv, usecols=["TIME_PERIOD", "OBS_VALUE"])
    return pd.DataFrame({"date": pd.to_datetime(df["TIME_PERIOD"].str.replace("-M", "-"), format="%Y-%m"),
                         "lithium_usd_t": df["OBS_VALUE"].astype(float)}).sort_values("date").reset_index(drop=True)


def fetch(regions: list[str]) -> pd.DataFrame:
    r = requests.get(URL, headers={"Accept": "application/vnd.sdmx.data+csv;version=1.0.0"}, timeout=120)
    r.raise_for_status()
    return parse(io.StringIO(r.text))


def validate(df: pd.DataFrame, regions: list[str], today: pd.Timestamp | None = None) -> None:
    problems = checks.stale(df, today) + checks.missing_recent(df, ["lithium_usd_t"])
    if (df["lithium_usd_t"] <= 0).any():
        problems.append("non-positive prices")
    checks.raise_if(problems, NAME)
