"""AESO Pool Price API: Alberta hourly pool price, averaged to months, CAD/MWh. Needs AESO_API_KEY."""
import os

import pandas as pd
import requests

from infra.sources import checks

NAME = "aeso_pool"
URL = "https://apimgw.aeso.ca/public/poolprice-api/v1.1/price/poolPrice"
START_YEAR = 2005


def parse(body: dict) -> pd.DataFrame:
    """Pool Price Report JSON (hourly) -> date, pool_price monthly average."""
    hourly = pd.DataFrame(body["return"]["Pool Price Report"])
    t = pd.to_datetime(hourly["begin_datetime_mpt"])
    prices = pd.to_numeric(hourly["pool_price"], errors="coerce")  # unsettled hours come back blank
    monthly = prices.groupby(t.dt.to_period("M")).mean()
    return pd.DataFrame({"date": monthly.index.to_timestamp(), "pool_price": monthly.to_numpy()})


def fetch(regions: list[str]) -> pd.DataFrame:
    headers = {"API-KEY": os.environ["AESO_API_KEY"]}
    years = []
    for year in range(START_YEAR, pd.Timestamp.today().year + 1):  # one request per year keeps responses small
        r = requests.get(URL, headers=headers, timeout=120,
                         params={"startDate": f"{year}-01-01", "endDate": f"{year}-12-31"})
        r.raise_for_status()
        years.append(parse(r.json()))
    return pd.concat(years, ignore_index=True)


def validate(df: pd.DataFrame, regions: list[str], today: pd.Timestamp | None = None) -> None:
    problems = checks.stale(df, today) + checks.missing_recent(df, ["pool_price"])
    if not df["pool_price"].dropna().between(0, 1000).all():  # AESO price floor $0, cap $999.99/MWh
        problems.append("pool_price outside the $0-1000 market limits")
    checks.raise_if(problems, NAME)
