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


class _Response:
    def __init__(self, text="", payload=None):
        self.text, self.payload = text, payload

    def raise_for_status(self):
        pass

    def json(self):
        return self.payload


def test_fred_fetch_asks_for_every_series_in_one_request(monkeypatch):
    urls = []
    csv = "observation_date,PCOPPUSDM\n2026-09-01,14473.1\n"
    monkeypatch.setattr(fred_commodities.requests, "get", lambda url, timeout: urls.append(url) or _Response(text=csv))
    df = fred_commodities.fetch([])
    assert len(urls) == 1 and all(s in urls[0] for s in fred_commodities.SERIES)
    assert df.to_dict("records") == [{"date": pd.Timestamp("2026-09-01"), "region": "COPPER", "price": 14473.1}]


def test_boc_fetch_averages_daily_values_by_month(monkeypatch):
    def get(url, timeout):
        series = next(s for s in boc_rates.SERIES if s in url)
        return _Response(payload={"observations": [
            {"d": "2026-09-02", series: {"v": "4.5"}}, {"d": "2026-09-20", series: {"v": "4.7"}},
            {"d": "2026-10-01", series: {"v": "5.0"}}, {"d": "2026-10-02"}]})  # last one has no value
    monkeypatch.setattr(boc_rates.requests, "get", get)
    df = boc_rates.fetch([])
    assert list(df.columns) == ["date", "mortgage_5y", "policy_rate"]
    assert df["mortgage_5y"].round(6).tolist() == [4.6, 5.0]
    assert df["date"].tolist() == [pd.Timestamp("2026-09-01"), pd.Timestamp("2026-10-01")]
