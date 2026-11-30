"""How much do commodity prices really move? Calibrates `monte_carlo: price_sd` in projects.yaml.

Run: PYTHONPATH=. marimo edit notebooks/volatility.py
"""
import marimo

__generated_with = "0.26.0"
app = marimo.App(width="medium")


@app.cell
def _():
    import altair as alt
    import marimo as mo
    import numpy as np
    import pandas as pd

    from infra import project
    from infra.sources import fred_commodities
    return alt, fred_commodities, mo, np, pd, project


@app.cell
def _(mo):
    mo.md("""
    # Commodity price volatility

    Monte Carlo scales each project's long-term price by one lognormal draw with spread `price_sd`
    (a placeholder in `projects.yaml`). The long-term price takes over after the forecast fades out
    over 5 years, so the closest real-world measure is **how far prices move over 5 years**.
    Monthly volatility (annualized) is shown too, for comparison with market quotes.

    Prices come straight from FRED, through the same code the weekly ingest uses.
    """)
    return


@app.cell
def _(fred_commodities):
    prices = fred_commodities.fetch([])
    return (prices,)


@app.cell
def _(mo):
    years = mo.ui.slider(10, 30, value=20, step=5, label="Years of history", show_value=True)
    years
    return (years,)


@app.cell
def _(np, pd, prices, project, years):
    recent = prices[prices["date"] >= prices["date"].max() - pd.DateOffset(years=years.value)]
    def measures(s):
        s = np.log(s)
        return pd.Series({"annual_vol": s.diff().std() * np.sqrt(12),  # monthly log change, annualized
                          "five_year_sd": s.diff(60).std()})  # log change over 60 months

    table = recent.set_index("date").groupby("region")["price"].apply(measures).unstack()
    price_sd = project.settings("monte_carlo")["price_sd"]
    assert len(table) == len(prices["region"].unique()) and (table > 0).all().all(), table
    return price_sd, recent, table


@app.cell
def _(mo, price_sd, table):
    mo.vstack([
        mo.md(f"**Current `price_sd` in projects.yaml: {price_sd:.2f}** (a project can override it; the gas plant's fixed PPA uses 0)"),
        mo.ui.table(table.round(3).reset_index(), selection=None),
    ])
    return


@app.cell
def _(alt, np, recent):
    rolling = recent.sort_values("date").assign(
        annual_vol=lambda d: d.groupby("region")["price"].transform(
            lambda s: np.log(s).diff().rolling(12).std() * np.sqrt(12)))
    alt.Chart(rolling.dropna(), title="12-month rolling volatility (annualized)").mark_line().encode(
        x="date:T", y=alt.Y("annual_vol:Q", title="volatility"), color="region:N").properties(width="container")
    return


if __name__ == "__main__":
    app.run()
