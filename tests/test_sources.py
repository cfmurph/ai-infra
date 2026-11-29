import io

import pandas as pd
import pytest

from infra.config import load
from infra.sources import SOURCES, aeso_pool, boc_fx, boc_rates, eia, fred_commodities, imf_lithium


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


def test_every_configured_source_is_registered():
    assert set(load().sources) <= set(SOURCES)


def test_boc_fx_validate():
    df = pd.DataFrame({"date": pd.date_range("2026-01-01", periods=6, freq="MS"), "usdcad": 1.4})
    boc_fx.validate(df, [], today=_today(df))
    with pytest.raises(ValueError, match="outside"):
        boc_fx.validate(df.assign(usdcad=0.0072), [], today=_today(df))  # CAD per JPY by mistake


def test_imf_lithium_parse_and_validate():
    csv = "DATAFLOW,TIME_PERIOD,OBS_VALUE,SCALE\nPCPS,2026-M10,132770.6,0\nPCPS,2026-M09,144778.5,0\n"
    df = imf_lithium.parse(io.StringIO(csv))
    assert df["date"].dt.strftime("%Y-%m").tolist() == ["2026-09", "2026-10"]
    assert df["lithium_usd_t"].tolist() == [144778.5, 132770.6]
    imf_lithium.validate(df, [], today=_today(df))
    with pytest.raises(ValueError, match="stale"):
        imf_lithium.validate(df, [], today=pd.Timestamp("2027-06-01"))


def test_eia_parse_and_validate():
    body = {"response": {"data": [
        {"period": "2026-10", "series": "RNGWHHD", "value": "3.10"},
        {"period": "2026-10", "series": "RNGC1", "value": "3.25"},
        {"period": "2026-09", "series": "RNGWHHD", "value": "2.95"},
        {"period": "2026-09", "series": "RNGC1", "value": "3.05"}]}}
    df = eia.parse(body)
    assert list(df.columns) == ["date", "henry_hub_spot", "henry_hub_futures_1m"]
    assert df.set_index(df["date"].dt.strftime("%Y-%m")).loc["2026-10", "henry_hub_futures_1m"] == 3.25
    eia.validate(df, [], today=_today(df))
    with pytest.raises(ValueError, match="henry_hub_futures_1m"):
        eia.validate(eia.parse({"response": {"data": body["response"]["data"][:1] + body["response"]["data"][2:]}}),
                     [], today=_today(df))


def test_aeso_parse_averages_hours_into_mountain_time_months():
    body = {"return": {"Pool Price Report": [
        {"begin_datetime_utc": "2026-11-01 06:00", "begin_datetime_mpt": "2026-10-31 23:00", "pool_price": "100.00"},
        {"begin_datetime_utc": "2026-11-01 07:00", "begin_datetime_mpt": "2026-11-01 00:00", "pool_price": "40.00"},
        {"begin_datetime_utc": "2026-11-01 08:00", "begin_datetime_mpt": "2026-11-01 01:00", "pool_price": "60.00"},
        {"begin_datetime_utc": "2026-11-01 09:00", "begin_datetime_mpt": "2026-11-01 02:00", "pool_price": ""}]}}
    df = aeso_pool.parse(body)
    assert dict(zip(df["date"].dt.strftime("%Y-%m"), df["pool_price"])) == {"2026-10": 100.0, "2026-11": 50.0}
    aeso_pool.validate(df, [], today=_today(df))
    with pytest.raises(ValueError, match="market limits"):
        aeso_pool.validate(df.assign(pool_price=5000.0), [], today=_today(df))
