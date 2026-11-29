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


# --- fetch(): the network is faked; these check requests are built right and responses reach parse() ---

class _Response:
    def __init__(self, text="", payload=None):
        self.text, self.payload = text, payload

    def raise_for_status(self):
        pass

    def json(self):
        return self.payload


def _fake_get(monkeypatch, module, respond):
    """Replace module.requests.get; returns the list of (url, kwargs) it was called with."""
    calls = []
    monkeypatch.setattr(module.requests, "get", lambda url, **kw: calls.append((url, kw)) or respond(url, kw))
    return calls


def test_fred_fetch_asks_for_every_series_in_one_request(monkeypatch):
    csv = "observation_date,PCOPPUSDM\n2026-09-01,14473.1\n"
    calls = _fake_get(monkeypatch, fred_commodities, lambda url, kw: _Response(text=csv))
    df = fred_commodities.fetch([])
    assert len(calls) == 1 and all(s in calls[0][0] for s in fred_commodities.SERIES)
    assert df.to_dict("records") == [{"date": pd.Timestamp("2026-09-01"), "region": "COPPER", "price": 14473.1}]


def _valet(url, kw):
    series = url.split("/observations/")[1].split("/")[0]
    return _Response(payload={"observations": [
        {"d": "2026-09-02", series: {"v": "4.5"}}, {"d": "2026-09-20", series: {"v": "4.7"}},
        {"d": "2026-10-01", series: {"v": "5.0"}}, {"d": "2026-10-02"}]})  # last one has no value


def test_boc_rates_fetch_averages_daily_values_by_month(monkeypatch):
    _fake_get(monkeypatch, boc_rates, _valet)
    df = boc_rates.fetch([])
    assert list(df.columns) == ["date", "mortgage_5y", "policy_rate"]
    assert df["mortgage_5y"].round(6).tolist() == [4.6, 5.0]
    assert df["date"].tolist() == [pd.Timestamp("2026-09-01"), pd.Timestamp("2026-10-01")]


def test_boc_fx_fetch_uses_the_usdcad_series(monkeypatch):
    calls = _fake_get(monkeypatch, boc_rates, _valet)
    df = boc_fx.fetch([])
    assert [url for url, _ in calls] == [boc_rates.URL.format("FXUSDCAD")]
    assert list(df.columns) == ["date", "usdcad"]


def test_eia_fetch_sends_key_and_series(monkeypatch):
    monkeypatch.setenv("EIA_API_KEY", "test-key")
    body = {"response": {"data": [{"period": "2026-10", "series": s, "value": "3.0"} for s in eia.SERIES]}}
    calls = _fake_get(monkeypatch, eia, lambda url, kw: _Response(payload=body))
    df = eia.fetch([])
    params = calls[0][1]["params"]
    assert params["api_key"] == "test-key" and params["facets[series][]"] == list(eia.SERIES)
    assert df["henry_hub_spot"].tolist() == [3.0]


def test_imf_lithium_fetch_asks_for_csv(monkeypatch):
    csv = "TIME_PERIOD,OBS_VALUE\n2026-M10,132770.6\n"
    calls = _fake_get(monkeypatch, imf_lithium, lambda url, kw: _Response(text=csv))
    df = imf_lithium.fetch([])
    assert "csv" in calls[0][1]["headers"]["Accept"]
    assert df["lithium_usd_t"].tolist() == [132770.6]


def test_aeso_fetch_sends_key_and_asks_one_year_at_a_time(monkeypatch):
    monkeypatch.setenv("AESO_API_KEY", "test-key")

    def respond(url, kw):
        year = kw["params"]["startDate"][:4]
        return _Response(payload={"return": {"Pool Price Report": [
            {"begin_datetime_mpt": f"{year}-06-01 00:00", "pool_price": "50.00"}]}})

    calls = _fake_get(monkeypatch, aeso_pool, respond)
    df = aeso_pool.fetch([])
    years = range(aeso_pool.START_YEAR, pd.Timestamp.today().year + 1)
    assert [kw["params"]["startDate"] for _, kw in calls] == [f"{y}-01-01" for y in years]
    assert all(kw["headers"] == {"API-KEY": "test-key"} for _, kw in calls)
    assert len(df) == len(years)


@pytest.mark.parametrize("module, column", [(eia, "henry_hub_spot"), (imf_lithium, "lithium_usd_t")])
def test_validate_rejects_non_positive_prices(module, column):
    df = pd.DataFrame({"date": pd.date_range("2026-01-01", periods=6, freq="MS"), "henry_hub_spot": 3.0,
                       "henry_hub_futures_1m": 3.1, "lithium_usd_t": 1e5})
    df.loc[0, column] = 0.0
    with pytest.raises(ValueError, match="non-positive"):
        module.validate(df, [], today=_today(df))
