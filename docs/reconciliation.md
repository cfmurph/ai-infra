# Reconciliation: our model vs. a published feasibility study

Checked 2026-11-29. Entry: `marimaca_oxide` in `projects.yaml`.

## The study
Marimaca Copper Corp., **Marimaca Oxide Deposit (MOD) Definitive Feasibility Study**, released 2025-08-25 (TSX: MARI).
The NI 43-101 technical report was to be filed on SEDAR+ within 45 days. Figures below are from the DFS news
release; the full report has not been read yet.

A heap-leach SX-EW mine making copper cathode only, with no by-product credits, so it fits our one-commodity model.

| Study input | Value | How we entered it |
|---|---|---|
| Copper price | $4.30/lb flat | `price: 9480` USD/t |
| Initial capital | $587M | `capex`, split evenly over 2 years (the split is not in the release) |
| Reserve life | 13 years | `life_years: 13` |
| Production | 50 kt/yr early, 43 kt/yr LOM average | `output: 50000` with `decline_rate: 0.024` (averages 43.4 kt) |
| AISC (LOM) | $2.29/lb, incl. royalty, sustaining capex, closure net of salvage | `unit_cost: 5049` USD/t |
| Tax | not in the release | 27% Chile corporate rate, 4-year depreciation |
| Discount rate | 8% | `discount_rate: 0.08` |

## Result

| | Study | Ours | Gap |
|---|---|---|---|
| Pre-tax NPV8 | $900M | $878M | -2% |
| Pre-tax IRR | 33% | 29.7% | -3.3 pts |
| **Post-tax NPV8** | **$709M** | **$610M** | **-14%** |
| **Post-tax IRR** | **31%** | **25.0%** | **-6 pts** |
| Payback | 2.5 yrs from first production | year 4 from first construction year (~2–3 yrs from production) | similar |

Pre-tax, the model is within 2% of the study's NPV, so the price, volume, cost and capex mechanics hold.
Post-tax the gap is above 10%, so it is listed below as work for phase B rather than tuned away here.

## Why the numbers differ
1. **Tax (most of the post-tax gap).** Tax costs the study 21% of its pre-tax NPV ($900M to $709M) but costs us
   31% ($878M to $610M). Our tax is a flat 27% on margin less straight-line depreciation. The study's actual regime
   (Chile's mining royalty law, specific mining tax, accelerated depreciation, tax-loss carry-forward, possible
   tax invariability) is in the technical report, not the release.
2. **Construction timing and discounting.** The release does not give the capex split by year or the date NPV is
   discounted to. With a 1-year build instead of 2, our numbers become $972M / 34.8% pre-tax and $682M / 29.1%
   post-tax, much closer to the study. The discounting point alone can move NPV by about 8%.
3. **Production profile.** The study has a year-by-year mine plan. We approximate it with a steady 2.4% decline.
   This helps NPV relative to a flat 43 kt/yr ($829M pre-tax with a flat profile and a 2-year build).
4. **Left out:** $77M expansion capital (phase 2 throughput increase in year 6). Including it would lower our NPV
   by roughly $45M. Sustaining capex sits inside AISC, so it is deducted from taxable income immediately rather
   than depreciated. This understates our tax a little, the opposite direction to the gap.

## Work for phase B
- Optional **per-year output** (a list), so a published mine plan can be entered directly instead of a decline rate.
- **Expansion or sustaining capex by year**, kept separate from unit cost and depreciated like initial capex.
- A **tax regime** good enough for Chile: royalty on margin plus corporate tax, with loss carry-forward.
- An option for **mid-year or construction-start discounting**, so NPV can be put on the same date as a study's.

## Next step for this check
Read the tax and cash-flow chapters of the NI 43-101 technical report on SEDAR+ (Marimaca Copper Corp. profile),
fill in the capex schedule and tax inputs, and re-run.
