"""Website for the forecasts and project valuations. Run: streamlit run web/app.py (with PYTHONPATH=.)"""
from pathlib import Path

import altair as alt
import numpy as np
import pandas as pd
import streamlit as st

from infra import project, storage
from infra.config import load

CFG = load()
PROJECTS = project.load()
README = Path(__file__).resolve().parent.parent / "README.md"
# shortcut: shows the first forecast in config.yaml only; add a selector when there is more than one.
FORECAST = next(iter(CFG.forecasts.values()))


def latest(*folder: str) -> tuple[pd.DataFrame | None, str | None]:
    """The newest as_of=YYYY-MM file in a results folder, and its month."""
    files = storage.list_files(*folder)
    if not files:
        return None, None
    return storage.read(*folder, files[-1]), files[-1].removeprefix("as_of=").removesuffix(".parquet")


def read(*parts: str) -> pd.DataFrame | None:
    return storage.read(*parts) if storage.exists(*parts) else None


def money(x: float) -> str:
    return f"${x / 1e9:,.2f}B" if abs(x) >= 1e9 else f"${x / 1e6:,.0f}M"


def pct(x) -> str:
    return "n/a" if x is None or pd.isna(x) else f"{x:.1%}"


def years(x) -> str:
    return "never" if x is None or pd.isna(x) else f"{int(x)} yrs"


def adjust(p: dict, price_pct: float, capex_pct: float, rate_pct: float) -> dict:
    """A copy of project p with the selling price and capex scaled, and a new discount rate."""
    return {**project.scaled(p, price=1 + price_pct / 100, capex=1 + capex_pct / 100), "discount_rate": rate_pct / 100}


st.set_page_config(page_title="AI infrastructure valuations", layout="wide")
st.title("AI infrastructure: project valuations and price forecasts")
overview, detail, prices, sources = st.tabs(["Overview", "Project", "Prices", "Sources"])

with overview:
    valuations, as_of = latest("valuations")
    if valuations is None:
        st.info("No valuations yet: run the value_projects pipeline.")
    else:
        st.caption(f"Valuations as of {as_of}. Assumptions are in projects.yaml; values tagged [placeholder] are not researched.")
        for col, row in zip(st.columns(len(valuations)), valuations.itertuples()):
            with col.container(border=True):
                st.subheader(row.project.replace("_", " ").title())
                st.caption(row.segment.replace("_", " "))
                st.metric("NPV", money(row.npv))
                st.metric("IRR", pct(row.irr))
                st.metric("Payback", years(row.payback_years))

with detail:
    name = st.selectbox("Project", list(PROJECTS), format_func=lambda n: n.replace("_", " ").title())
    p = PROJECTS[name]
    c1, c2, c3 = st.columns(3)
    price_pct = c1.slider("Selling price", -50, 50, 0, 5, format="%d%%",
                          help="Change vs projects.yaml; scales the long-term price when the price comes from a forecast")
    capex_pct = c2.slider("Capex", -50, 50, 0, 5, format="%d%%", help="Change vs projects.yaml")
    rate = c3.slider("Discount rate", 0.0, 20.0, p["discount_rate"] * 100, 0.5, format="%.1f%%")

    forecasts = project.latest_forecasts(CFG.forecasts)
    base, _ = project.value(name, p, forecasts)
    summary, cf = project.value(name, adjust(p, price_pct, capex_pct, rate), forecasts)
    m1, m2, m3 = st.columns(3)
    m1.metric("NPV", money(summary["npv"]), delta=money(summary["npv"] - base["npv"]) if summary["npv"] != base["npv"] else None)
    m2.metric("IRR", pct(summary["irr"]))
    m3.metric("Payback", years(summary["payback_years"]))
    st.caption(f"Uses the {summary['forecast_as_of']} forecast in year 1, fading to the long-term price over "
               f"{project.FADE_YEARS} years." if summary["forecast_as_of"] else "No forecast used: all prices are fixed.")

    left, right = st.columns(2)
    left.markdown("**Free cash flow by year ($M)**")
    left.bar_chart(cf.set_index("year")["fcf"] / 1e6)
    right.markdown("**Price by year**")
    right.line_chart(cf.set_index("year")["price"])
    table = cf.drop(columns="project").set_index("year")
    money_cols = ["capex", "revenue", "opex", "tax", "fcf"]
    st.dataframe((table[money_cols] / 1e6).round(1).join(table["price"]).rename(columns=lambda c: f"{c} ($M)" if c in money_cols else c))
    sensitivity, _ = latest("sensitivity")
    if sensitivity is not None:
        st.markdown("**NPV and IRR with each input 20% lower or higher** (last pipeline run, projects.yaml values)")
        st.dataframe(sensitivity[sensitivity["project"] == name].drop(columns="project"), hide_index=True)
    scenarios, _ = latest("scenarios")
    if scenarios is not None:
        st.markdown("**Price decks** (multipliers in projects.yaml `scenarios:`)")
        st.dataframe(scenarios[scenarios["project"] == name][["scenario", "npv", "irr", "payback_years"]], hide_index=True)
    ranges, _ = latest("monte_carlo")
    if ranges is not None and name in set(ranges["project"]):
        r = ranges[ranges["project"] == name].iloc[0]
        st.markdown(f"**NPV range from {int(r['runs']):,} random price, fuel and capex draws:** P10 {money(r['p10'])}, "
                    f"P50 {money(r['p50'])}, P90 {money(r['p90'])}; chance of losing money {r['loss_chance']:.0%}.")

with prices:
    history = read("raw", FORECAST.target_source, "latest.parquet")
    published, as_of = latest("forecasts", FORECAST.name)
    if history is None:
        st.info("No price data yet: run the ingest pipeline.")
    else:
        region = st.selectbox("Series", list(CFG.regions), format_func=CFG.regions.get)
        h = (history[(history["region"] == region) & (history["date"] >= pd.Timestamp.today() - pd.DateOffset(years=5))]
             .rename(columns={FORECAST.target_column: "price"})[["date", "price"]])
        # Typical size of a horizon-length move over these 5 years: shown as a band so a small forecast reads as small.
        move = float(np.log(h["price"]).diff(FORECAST.horizon_months).abs().mean())
        y = alt.Y("price:Q", title=CFG.regions[region], scale=alt.Scale(zero=False))
        x = alt.X("date:T", title=None, axis=alt.Axis(format="%Y", tickCount="year"))  # default ticks add stray "July" labels
        layers = [alt.Chart(h).mark_line().encode(x=x, y=y, tooltip=[alt.Tooltip("date:T", format="%b %Y"), "price:Q"])]
        if published is not None and region in set(published["region"]):
            row = published[published["region"] == region].iloc[0]
            fc = pd.DataFrame({"date": pd.to_datetime([row["as_of"], row["horizon_month"]]),
                               "price": [row["current_value"], row["forecast_value"]],
                               "low": [row["current_value"], row["forecast_value"] * np.exp(-move)],
                               "high": [row["current_value"], row["forecast_value"] * np.exp(move)]})
            layers += [alt.Chart(fc).mark_area(opacity=0.2).encode(x=x, y="low:Q", y2="high:Q"),
                       alt.Chart(fc).mark_line(strokeDash=[5, 4]).encode(x=x, y=y),
                       alt.Chart(fc.tail(1)).mark_point(filled=True, size=60).encode(
                           x=x, y=y, tooltip=[alt.Tooltip("date:T", format="%b %Y"), "price:Q", "low:Q", "high:Q"])]
            method = {"no_change": " Shown as no change: the model did worse than that over the last "
                                    f"{FORECAST.holdout_months} months."}.get(row.get("method"), "")
            st.caption(f"{FORECAST.horizon_months}-month forecast made {row['as_of']}: "
                       f"{row['current_value']:,.2f} → {row['forecast_value']:,.2f} by {row['horizon_month']}.{method}")
        st.altair_chart(alt.layer(*layers), width="stretch")
        if np.isnan(move):  # fewer than horizon_months + 1 prices in the window
            st.info(f"Not enough prices for this series in the last 5 years to show its typical "
                    f"{FORECAST.horizon_months}-month move.")
        else:
            st.caption(f"Solid: monthly price, last 5 years. Dashed: the {FORECAST.horizon_months}-month forecast. "
                       f"Shaded: the typical {FORECAST.horizon_months}-month move for this series over those years "
                       f"(±{np.expm1(move):.0%}), so a forecast smaller than the band is close to \"no change\".")

        st.markdown("**How past forecasts did**")
        report = read("monitoring", f"{FORECAST.name}.parquet")
        if report is None or report.empty:
            st.info("No forecast has reached its target month yet, so there is nothing to score.")
        else:
            st.dataframe(report.rename(columns={"live_mae": "live error", "holdout_mae": "test error"}), hide_index=True)

        backtest = read("backtest", f"{FORECAST.name}.parquet")
        if backtest is not None:
            st.markdown(f"**Walk-forward backtest for this series** (average {FORECAST.horizon_months}-month error, "
                        "each model trained only on data known at the time)")
            st.dataframe(backtest[backtest["region"] == region].drop(columns="region"), hide_index=True)

with sources:
    text = README.read_text() if README.exists() else ""
    start, end = text.find("## Data sources"), text.find("\n## ", text.find("## Data sources") + 1)
    st.markdown(text[start:end] if start >= 0 else "See the project README for data sources.")
