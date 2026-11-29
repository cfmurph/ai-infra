import io

import pandas as pd
import pytest

from infra.sources import SOURCES, boc_rates, fred_commodities


def _today(df):
    return df["date"].max() + pd.DateOffset(months=1)


@pytest.mark.parametrize("name", sorted(SOURCES))
def test_every_source_follows_the_contract(name):
    src = SOURCES[name]
    assert src.NAME == name
    assert callable(src.fetch) and callable(src.validate)


def test_fred_parse_turns_wide_csv_into_one_row_per_series_month():
    csv = "observation_date,PCOPPUSDM,MHHNGSP\n2026-09-01,14473.1,2.9\n2026-10-01,,2.99\n"
    df = fred_commodities.parse(io.StringIO(csv))
    assert list(df.columns) == ["date", "region", "price"]
    assert sorted(zip(df["region"], df["date"].dt.strftime("%Y-%m"))) == [
        ("COPPER", "2026-09"), ("HENRY_HUB", "2026-09"), ("HENRY_HUB", "2026-10")]


def test_fred_validate(prices):
    fred_commodities.validate(prices, [], today=_today(prices))
    with pytest.raises(ValueError, match="missing regions"):
        fred_commodities.validate(prices[prices["region"] != "COPPER"], [], today=_today(prices))
    old_copper = prices[(prices["region"] != "COPPER") | (prices["date"] < "2020-01-01")]
    with pytest.raises(ValueError, match="COPPER stale"):
        fred_commodities.validate(old_copper, [], today=_today(prices))
    bad = prices.copy()
    bad.loc[0, "price"] = -1
    with pytest.raises(ValueError, match="non-positive"):
        fred_commodities.validate(bad, [], today=_today(prices))


def test_boc_validate(boc):
    boc_rates.validate(boc, [], today=_today(boc))
    bad = boc.copy()
    bad.loc[bad.index[-1], "policy_rate"] = None
    with pytest.raises(ValueError, match="policy_rate"):
        boc_rates.validate(bad, [], today=_today(boc))
