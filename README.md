# AI infrastructure: commodity forecasts and project valuations

Forecasts monthly commodity prices **3 months ahead** (copper, nickel, aluminum, uranium, Henry Hub gas) and values
AI-infrastructure projects (power, critical minerals, semiconductor gases) on those prices. Built from the
housing forecaster in `mlops-project`; the forecasting pipeline is unchanged apart from its sources.

```
config.yaml ── series, sources, forecasts, monitoring thresholds       projects.yaml ── project assumptions
     │
ingest (weekly) ── fetch_<source> ×N ──▶ Asset infra://raw/<source>
     │
forecast_<name> ── has_new_month ▶ train_evaluate_promote ▶ publish_forecasts ──▶ Asset infra://forecasts/<name>
     │                                                                                │ triggers both
monitor_<name> ── score past forecasts against actual prices        value_projects ── NPV, IRR, payback per project
     │
FastAPI :8000 ── GET /forecast/{series}?target=<name>   GET /project/{name}
Website :8501 ── valuations with live sliders, price charts, sources (Streamlit)
```

- **Data:** [FRED](https://fred.stlouisfed.org/) (IMF primary commodity prices, EIA Henry Hub; no API key) and the
  [Bank of Canada Valet API](https://www.bankofcanada.ca/valet/docs) (5-year mortgage rate, policy rate).
- **Forecast / monitor:** as in the housing project. Each "region" is now a price series. A series where the
  production model lost to "no change" on the holdout publishes no change instead (`method` column: `model` or `no_change`).
- **Valuation:** `infra/project.py` builds annual cash flows per project. A price in `projects.yaml` is either fixed or
  `{forecast: commodity_price/COPPER, long_term: 10000}`: the latest forecast, fading linearly to the long-term
  price over 5 years. The numbers in `projects.yaml` are placeholders: replace them before relying on a result.
  Tax is a flat rate on operating margin (no depreciation, debt or losses).
- **Supply chain notes:** see the "AI Infrastructure Supply Chains" doc.

## Data sources
**In the pipeline (free, monthly, checked Nov 2026)**
| Data | Source | Notes |
|---|---|---|
| Copper, nickel, aluminum, uranium | [IMF primary commodity prices](https://www.imf.org/en/Research/commodity-prices) via [FRED](https://fred.stlouisfed.org/) (`PCOPPUSDM`, `PNICKUSDM`, `PALUMUSDM`, `PURANUSDM`) | No key. Published about 2 months behind. |
| Henry Hub gas | EIA via FRED (`MHHNGSP`) | No key. |
| Mortgage and policy rates | [Bank of Canada Valet API](https://www.bankofcanada.ca/valet/docs) | No key. |

**Found but not added yet**
| Data | Source | Why not yet |
|---|---|---|
| Alberta pool price | [AESO API](https://www.aeso.ca/market/market-and-system-reporting/aeso-application-programming-interface-api/) | Needs a free key from the AESO developer portal (requests without one get 401). |
| Lithium | IMF PCPS series `PLITH` ([IMF data portal](https://data.imf.org/en/datasets/IMF.RES:PCPS)) | Not on FRED; the free mirror (DBnomics) stops at 2025-06 and the unit is unclear. Needs the IMF API. |
| AECO gas (Alberta) | [Alberta Natural Gas Reference Price](https://www.alberta.ca/alberta-natural-gas-reference-price) | The open-data CSV stops in 2016; the current figures are on a web page. The AECO-C spot price itself is from NGX, which is paid. |
| Helium, neon, NF3, graphite, rare earths | [USGS Mineral Commodity Summaries](https://pubs.usgs.gov/publication/mcs2026) | Annual only, so these stay assumptions. |

**Behind the project assumptions in `projects.yaml`**
- Gas plant capex: [EIA generator costs](https://www.eia.gov/electricity/generatorcosts) (2023 built average $898/kW) and [IEEFA, Apr 2026](https://ieefa.org/sites/default/files/2026-04/The%20Misguided%20Stampede%20To%20Build%20Gas%20Power%20Plants_April%202026.pdf) (new proposals at $2,500/kW or more)
- Long-term Henry Hub: [EIA AEO2025](https://www.eia.gov/todayinenergy/detail.php?id=65724) ($2.88 in 2025 rising to $4.80/MMBtu in 2050, 2024 dollars)
- Copper mine capex: [FactSet copper capex watch](https://insight.factset.com/metals-mining-copper-capex-watch) (greenfield median $18,200 per tonne of annual capacity); [S&P Global](https://www.spglobal.com/market-intelligence/en/news-insights/research/2025/12/capital-demands-soar-for-new-copper-supply) ($22,359 for projects starting by 2030)
- Copper operating cost: [Cochilco via IndustrialInfo](https://www.industrialinfo.com/news/article/cochilco-cash-cost-of-copper-mining-in-chile-fell-in-2025--358783) (2025 Chile cash cost 180.8 c/lb, net cost 294.7 c/lb)
- Helium price: [USGS MCS 2026, helium](https://pubs.usgs.gov/periodicals/mcs2026/mcs2026-helium.pdf) (2025 Grade-A base price about $12/m³)

## Run dev (Docker, about 4 GB RAM)
```bash
docker compose up -d --build          # Airflow UI: http://localhost:8080  (airflow / airflow)
```
In the UI, unpause `forecast_commodity_price`, `monitor_commodity_price` and `value_projects`, then `ingest`. Unpausing `ingest` starts this
week's run; the other two follow automatically. Then:
```bash
curl localhost:8000/regions
curl localhost:8000/forecast/copper
curl localhost:8000/project/copper_mine
```
Website: http://localhost:8501 (overview, a project page whose sliders re-value live, prices and forecasts, sources).
In prod it listens on the VM's localhost only, like the Airflow UI: `ssh -L 8501:localhost:8501 <user>@<vm>`.

Stop: `docker compose down` (add `-v` to also delete Airflow's database).

**Airflow behaviour:** tasks retry twice with growing delays (except the drift check, which alerts at once) and time
out after an hour. To retrain without new data, trigger `forecast_commodity_price` with `{"force": true}` (Trigger →
advanced, or `airflow dags trigger forecast_commodity_price -c '{"force": true}'`). `value_projects` runs one mapped
task per project in `projects.yaml`, so a new project needs no DAG change.

**More DAGs** (dynamic task mapping fans each one out; `AIRFLOW__CORE__PARALLELISM=8` caps tasks running at once):

| DAG | When | What it writes |
|---|---|---|
| `scenarios` | after forecasts | `scenarios/`: every project under every price deck in `projects.yaml` `scenarios:` (one task per project × deck) |
| `monte_carlo` | after forecasts | `monte_carlo/`: P10/P50/P90 NPV and the chance of a loss per project (one task per project × batch) |
| `backtest_<forecast>` | monthly | `backtest/<forecast>.parquet`: walk-forward error per series and model vs "no change" (one task per model × start month) |
| `maintenance` | weekly | deletes download snapshots older than 12 months and task logs older than 30 days; Airflow's run history is cleaned by `deploy/clean-airflow-db.sh` (VM cron) |
| `report` | monthly | `reports/YYYY-MM.md`, and a chat post when `REPORT_WEBHOOK_URL` is set |

The website shows scenarios and the Monte Carlo range on the Project tab and the backtest on the Prices tab.

## Environments
| | Dev | Prod |
|---|---|---|
| Where | Your laptop: `docker compose up -d` | ARM VM (Oracle Always Free or Hetzner CAX21), deployed by GitHub Actions |
| Code | Bind-mounted `dags/`, `infra/`, `config.yaml`: edits apply live | Baked into images tagged with the git SHA (exactly what CI tested) |
| Datastore | Local SeaweedFS + Postgres containers | Cloudflare R2 + Neon Postgres |
| Secrets | Dev defaults in `docker-compose.yaml` | GitHub Environment secret `PROD_ENV_FILE`, written to the VM at deploy time |
| Airflow UI | http://localhost:8080 | VM's localhost only: `ssh -L 8080:localhost:8080 <user>@<vm>`, then http://localhost:8080 |
| Website and API | http://localhost:8501, http://localhost:8000 | Your Cloudflare hostnames, behind a Cloudflare Access login; no open ports on the VM |
| Alerts | Airflow UI | Every failed task (after 2 retries) posts to `ALERT_WEBHOOK_URL` (Slack or Google Chat); each successful weekly ingest pings `HEARTBEAT_URL`, so an outside monitor alerts if Airflow stops |

`/health`, the Airflow UI title ("Infra (dev)" / "Infra (prod)") and MLflow run tags show which environment you're in.
Prod = `docker-compose.yaml` + `docker-compose.prod.yaml` + `envs/prod.env`.

**Release flow**
1. Work on a branch and test in dev. Open a PR: CI runs the tests and checks both environments' compose configs.
2. Merge to `main`: CI builds arm64 images tagged with the commit SHA and pushes them to ghcr.io.
3. The deploy job waits for approval (Actions → the run → **Review deployments** → Approve). It then copies the compose
   files to the VM, writes `envs/prod.env`, pulls the images, restarts, and fails unless `/health` reports `prod`.
4. **Roll back:** Actions → CI/CD → **Run workflow**, with `image_tag` set to an earlier commit SHA (same approval).

**One-time prod setup**
1. **VM:** an Ubuntu ARM VM: Oracle Cloud Always Free *Ampere A1* (if the housing project leaves room) or Hetzner
   CAX21. Open no ports besides SSH. Copy `deploy/bootstrap-vm.sh` to the VM and run it once.
2. **Deploy key:** `ssh-keygen -t ed25519 -f prod_deploy -N ""`, append `prod_deploy.pub` to the VM's `~/.ssh/authorized_keys`.
3. **Datastore:** create an R2 bucket (e.g. `infra-prod`) with an API token (Object Read & Write), and a Neon project.
   Raw and results files are written once per date and never overwritten; only `latest.parquet` and `state/` are.
   Neon's point-in-time restore covers MLflow (check the window on your plan).
4. **Public access:** Cloudflare Zero Trust → Networks → Tunnels → create a tunnel, copy its token into
   `CLOUDFLARE_TUNNEL_TOKEN`, and add public hostnames: the website → `http://web:8501`, the API → `http://api:8000`.
   Then Access → Applications → add both hostnames with a policy allowing only your team's emails.
5. **Alerts:** create a Slack (or Google Chat) incoming webhook and put its URL in `ALERT_WEBHOOK_URL`. Create a free
   dead-man's-switch check (e.g. healthchecks.io; period 7 days, grace 1 day) and put its ping URL in `HEARTBEAT_URL`.
6. **Settings:** copy `envs/prod.env.example`, fill it in (generate the Airflow secrets as the comments show).
7. **GitHub** → Settings → Environments → `production` → add secrets: `PROD_HOST` (VM IP), `PROD_USER` (e.g. `ubuntu`),
   `PROD_SSH_KEY` (contents of `prod_deploy`), `PROD_ENV_FILE` (the whole filled-in file). Then delete the local copies.
8. GitHub → Settings → Secrets and variables → Actions → Variables: set `DEPLOY_ENABLED` to `true` (deploys are
   skipped until then). Run a deploy (merge to `main`, or **Run workflow**), approve it, then in the prod Airflow UI unpause
   `forecast_commodity_price`, `monitor_commodity_price`, `value_projects`, then `ingest`.

## Datastore
Local and cloud speak the same protocols (S3 for files, Postgres for MLflow), so they differ only in settings.

| Holds | Dev (local containers) | Prod (cloud) |
|---|---|---|
| Files: raw snapshots, forecasts, monitoring, state, model files | `seaweedfs` container, S3 API at `localhost:8333`, bucket `infra` | Cloudflare R2 bucket |
| MLflow runs and model registry | `mlflow-db` Postgres container at `localhost:5433` | Neon Postgres |

Local data persists in Docker volumes (`seaweedfs-volume`, `mlflow-db-volume`); `docker compose down -v` deletes it.

**Look at the dev data**
```bash
# SQL over the Parquet files with DuckDB
uv run --with duckdb python -c "
import duckdb; c = duckdb.connect()
c.sql(\"CREATE SECRET (TYPE s3, KEY_ID 'infra', SECRET 'infra-secret', ENDPOINT 'localhost:8333', URL_STYLE 'path', USE_SSL false)\")
c.sql(\"SELECT * FROM 's3://infra/forecasts/commodity_price/*.parquet'\").show()"

# MLflow UI (runs and registered models)
uv run --with mlflow --with 'psycopg[binary]' mlflow ui \
  --backend-store-uri postgresql+psycopg://mlflow:mlflow@localhost:5433/mlflow
```

## How to extend
| To add | Do this |
|---|---|
| A FRED commodity series | Add `SERIES_ID: NAME` to `SERIES` in `infra/sources/fred_commodities.py` and `NAME: Display name` under `regions:`. |
| A project | Add an entry to `projects.yaml`. |
| A data source | Create `infra/sources/<name>.py` following the contract in `infra/sources/__init__.py`, add it to `SOURCES`, and list it under a forecast's `sources:`. Its numeric columns become features (level + 3-month change) automatically. |
| A candidate model | Add it to `CANDIDATES` in `infra/model.py` (anything with `fit`/`predict`), and list it under `candidates:`. |
| A new thing to forecast (e.g. AESO pool price) | Add an entry under `forecasts:` with its `target: <source>.<column>`. `forecast_<name>` and `monitor_<name>` DAGs appear automatically, and the API serves it via `?target=<name>`. |
| Cloud storage | Set `DATA_URI=s3://bucket/path` (or `gs://…`), install `s3fs` (or `gcsfs`), and point `MLFLOW_TRACKING_URI` at an MLflow server. No code changes. |

Old production models keep working after these changes: each model stores the regions and features it was trained on.

## Storage layout (inside `DATA_URI`, e.g. `s3://infra`)
```
raw/<source>/fetched=YYYY-MM-DD.parquet   every download, never overwritten
raw/<source>/latest.parquet               last download that passed validation
forecasts/<name>/as_of=YYYY-MM.parquet    every month's published forecasts (with model version)
monitoring/<name>.parquet                 live error per forecast month
valuations/as_of=YYYY-MM.parquet          NPV, IRR, payback per project
cash_flows/as_of=YYYY-MM.parquet          annual cash flows per project
state/<name>.json                         last month trained on
mlartifacts/<name>/                       MLflow model files (run records live in Postgres)
```

## Develop / test
```bash
uv venv -p 3.12 .venv
uv pip install -p .venv -r requirements.txt \
  -c https://raw.githubusercontent.com/apache/airflow/constraints-3.4.0/constraints-3.12.txt
.venv/bin/pytest
.venv/bin/coverage run -m pytest && .venv/bin/coverage report   # CI fails below 90%, in total or for any file
```
Notebooks (exploration only; nothing in Airflow, the API or the images uses them): `uv pip install -p .venv marimo`
(local only, not in `requirements.txt`), then `PYTHONPATH=. .venv/bin/marimo edit notebooks/volatility.py`.
`volatility.py` measures how much each price series moves, to set `monte_carlo: price_sd` in `projects.yaml`.

Tests and the venv default to a local `data/` folder and SQLite, so they need no Docker.
To point the venv at the Docker datastore instead:
`DATA_URI=s3://infra AWS_ENDPOINT_URL=http://localhost:8333 AWS_ACCESS_KEY_ID=infra AWS_SECRET_ACCESS_KEY=infra-secret MLFLOW_S3_ENDPOINT_URL=http://localhost:8333 MLFLOW_TRACKING_URI=postgresql+psycopg://mlflow:mlflow@localhost:5433/mlflow`

## Layout
- `config.yaml`: what the pipelines cover; `projects.yaml`: project assumptions
- `infra/`: plain Python, tested without Airflow
  - `sources/`: one module per data source; `features.py`, `model.py` (candidates, gate, registry),
    `monitoring.py`, `project.py` (cash flows, NPV, IRR), `pipeline.py` (the steps the DAGs call), `storage.py`, `config.py`, `assets.py`
- `dags/`: `ingest.py`, `forecast.py`, `monitor.py`, `valuation.py` (thin; forecast and monitor DAGs are generated from config)
- `notebooks/`: marimo notebooks for analysis (plain `.py` files)
- `src/app.py`: forecast and valuation API
- `web/app.py`: website (Streamlit; same image as the API)
- `docker-compose.yaml`: Airflow 3.4 (LocalExecutor) + datastore (SeaweedFS, MLflow Postgres) + API
- `docker-compose.prod.yaml`, `envs/prod.env.example`: prod overlay and its settings template
- `deploy/`: `bootstrap-vm.sh` (one-time VM setup), `deploy.sh` (run on the VM by CI)
- `.github/workflows/ci.yml`: tests + config checks on every PR; on `main` builds images and deploys to prod after approval
