"""Bank of Canada Valet API: USD/CAD exchange rate (CAD per USD), monthly average. Daily data starts 2017."""
import pandas as pd

from infra.sources import boc_rates, checks

NAME = "boc_fx"
SERIES = {"FXUSDCAD": "usdcad"}


def fetch(regions: list[str]) -> pd.DataFrame:
    return boc_rates.fetch_series(SERIES)


def validate(df: pd.DataFrame, regions: list[str], today: pd.Timestamp | None = None) -> None:
    problems = checks.stale(df, today) + checks.missing_recent(df, ["usdcad"])
    if not df["usdcad"].dropna().between(0.9, 2.0).all():  # CAD has not left this range since the 1950s
        problems.append("usdcad outside 0.9-2.0")
    checks.raise_if(problems, NAME)
