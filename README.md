# Workplace EV Charging Analytics

**An end-to-end data engineering, analytics and data science project on real electric-vehicle charging data.**
About 40,000 charging sessions by about 400 employees at a US national laboratory (NREL), 2016 to 2021. The data
covers three eras: free charging, paid charging, and COVID.

**Live report:** https://spriyangi232-lab.github.io/ev-charging-analytics/ · **Dashboard:** `streamlit run app/dashboard.py`

> Questions answered: When are the chargers under pressure? How much charger time is wasted by cars that are already full?
> Can we predict each car's energy need and departure time better than the drivers themselves? Did the switch from free to
> paid charging change behaviour, and how do we know it was the price and not the season? How much energy will the site need next week?

## Results

Generated from `results/metrics.json` by the pipeline. `python -m evca check` fails if this table goes stale.

<!-- RESULTS:START -->
| Area | Metric | Result |
|---|---|---|
| Data | Sessions in the fact table | 40,338 of 40,972 raw rows (98.5% kept) |
| Data | Drivers / charging ports | 397 / 141 |
| Data | Period | 2016-11-03 to 2021-10-11 |
| Data | dbt models / data tests (all passing) | 11 / 55 |
| Data | Charge windows observed vs. repaired | 76% observed, rest rebuilt from energy ÷ power |
| Analytics | Energy delivered | 443.9 MWh (11.0 kWh per session) |
| Analytics | Share of daily energy drawn 07:00-11:00 | 58% |
| Analytics | Peak hour load vs. daily average | 4.8× at 09:00 |
| Analytics | Plugged-in time spent idle (car already full) | 43% (37,986 port-hours) |
| Analytics | Drivers leaving within 30 min of their stated time | 21% |
| Analytics | Energy used by the top 10% of drivers | 43% |
| Analytics | Sessions per workday, COVID vs. pre-COVID | −81% |
| Data science | Energy model MAE vs. driver's own request | 3.02 vs 6.12 kWh (51% lower) |
| Data science | Stay-time model MAE vs. driver's own estimate | 1.71 vs 3.47 h (51% lower) |
| Data science | Idle-risk classifier (idle > 2 h) | ROC-AUC 0.79 (rule: 0.60); precision in top 20%: 78% |
| Data science | Causal effect of paid charging on kWh per session (DiD) | -2.8 kWh (−22%, 95% CI -4.5 to -1.1, p = 0.001) |
| Data science | Placebo test (2018 vs. 2017) | +0.85 kWh, p = 0.10 |
| Data science | Daily energy forecast WAPE (workdays, 6-fold backtest) | lightgbm 24.5% vs same-day-last-week 33.6% |
| Data science | Driver personas (k-means) | k = 3, silhouette 0.20: high-energy, routine (96); late-arriving, irregular (93); over-requesting, frequent (68) |
<!-- RESULTS:END -->

## Architecture

```mermaid
flowchart LR
    subgraph Sources
        A[ORNL Open Energy Hub API<br/>charging sessions · parquet]
        B[Open-Meteo archive API<br/>daily weather · JSON]
        C[holidays library<br/>US federal holidays]
    end
    subgraph "DuckDB warehouse (dbt)"
        R[(raw<br/>as delivered + lineage)]
        S[staging<br/>typed · renamed · NULLs]
        I[intermediate<br/>dedupe · flags · timing repair]
        M[marts<br/>fct_charging_sessions · dim_driver<br/>dim_station · dim_date<br/>agg_hourly_load · agg_daily_site<br/>agg_station_monthly]
    end
    A & B & C -->|ingest.py: retries, row-count checks,<br/>SHA-256 manifest| R --> S --> I --> M
    M --> K[KPI SQL<br/>sql/kpi_queries.sql]
    M --> D[Data science<br/>LightGBM · SHAP · DiD · forecast · k-means]
    K & D --> J[(results/metrics.json)]
    J --> W[GitHub Pages report]
    J --> RD[README results]
    M --> SD[Streamlit dashboard]
```

| Layer | What it does | Where |
|---|---|---|
| **Ingest** | Downloads 3 sources with retry and backoff. Checks completeness (export rows = API count; weather days = calendar days) and writes a manifest with URL, time, size, rows and SHA-256. Cached files are reused, so the pipeline also runs offline and in CI. | `src/evca/ingest.py` |
| **Load (bronze)** | Copies files into DuckDB `raw.*` exactly as delivered, plus lineage columns. | `src/evca/load.py` |
| **Transform (dbt)** | `staging` types and renames columns. `intermediate` deduplicates, raises 10 data-quality flags and repairs unreliable charge timestamps. `marts` is a star schema plus aggregates (an hourly load table built by spreading each session's energy over the clock hours it overlaps). | `warehouse/models/` |
| **Test** | dbt tests (unique, not-null, relationships, accepted values, custom expression tests) and singular tests: no rows lost between layers, hourly load conserves energy, daily mart matches the fact table. Any failure stops the pipeline. | `warehouse/models/**/_*.yml`, `warehouse/tests/` |
| **Quality report** | Row funnel, every flag with its count and action, how each charge window was sourced, null rates. | `results/data_quality.md` |
| **Orchestrate** | One command runs every stage in order, times it and writes a run log. | `src/evca/pipeline.py` → `results/pipeline_run.json` |
| **CI** | GitHub Actions: lint, unit tests, then the full pipeline (dbt build included) on every push. | `.github/workflows/ci.yml` |

## Analytics

KPIs are named SQL queries in [`sql/kpi_queries.sql`](sql/kpi_queries.sql). They cover the era summary, the hourly load
profile, idle time, departure accuracy, utilisation by charger group, driver concentration, the weather effect and the
weekday pattern. Results land in `metrics.json` and feed the report and the dashboard.

## Data science

| Question | Method | Validation | Code |
|---|---|---|---|
| How much energy will this car take? | LightGBM with only features available at request time, including each driver's history from *earlier* sessions | Chronological split; baselines are the driver's own request and history mean; separate COVID-shift test; SHAP | `src/evca/ds/session_models.py` |
| When will this car leave? | LightGBM regression | Chronological split; baseline is the driver's own estimate | same |
| Will this car sit idle for more than 2 h after it is full? | LightGBM classifier | ROC-AUC, average precision and precision in the top 20%, compared with a rule baseline | same |
| Did paid charging change behaviour? | Difference-in-differences: Feb-May vs Jun-Sep, 2019 (treated) vs 2018 (control), driver fixed effects, clustered SEs | Placebo test (2018 vs 2017); site-level DiD that does not depend on driver IDs | `src/evca/ds/causal.py` |
| How much energy next week? | LightGBM and ridge on calendar, lag and weather features, compared with seasonal-naive and weekday-mean | Rolling-origin backtest (6 × 28 days); WAPE on workdays; COVID break reported separately | `src/evca/ds/forecast.py` |
| What kinds of drivers are there? | k-means on 7 standardised behaviour features, k chosen by silhouette score | Labels generated from cluster z-scores | `src/evca/ds/segments.py` |

Leakage is tested directly: `tests/test_features.py` checks that driver-history features never use the current or later sessions.

## Data problems found and how they were handled

1. **Rounded and impossible charge times.** In the free era, charge starts are rounded to 15 minutes, so thousands of sessions imply more
   than the 7.7 kW Level-2 limit, or end before they start. The energy meter reading is still correct. The charge window is rebuilt as
   `energy ÷ port power` and each row is labelled `observed`, `imputed_max_power` or `imputed_median_power`. A dbt test proves that the
   hourly load table conserves energy.
2. **Timestamps labelled UTC that are actually local time.** Arrivals peak at 08:00 in the raw "UTC" column, and the values match the
   un-zoned columns to the second. The wall-clock value is kept and the misleading zone is dropped.
3. **Near-duplicate requests** (same driver and request time, differing only in `controlled_duration`). The session with the most energy is kept.
4. **Driver IDs re-issued when the paid platform launched** (a large cluster of IDs ends in May 2019 and new ones start in June 2019). This
   limits within-driver comparisons across the switch, so the causal study uses drivers whose ID carried over and adds a site-level check
   that ignores IDs.
5. **Plug-in and plug-out times exist only in the paid era**, so idle-time and departure analyses are limited to that period.

## Limitations

- The site location (NREL campus, Golden, Colorado) is assumed for the weather join; the dataset does not publish coordinates.
- The price change happened together with the platform change, so the causal estimate is the effect of the *paid platform* (price plus app).
- The forecast uses observed weather as a stand-in for a weather forecast.
- Cost per session is a notional $0.10/kWh in the source. It is counted as revenue only in the paid eras.
- The vehicle battery sizes in `warehouse/seeds/vehicle_models.csv` are approximate public figures, used as a model feature, not for reporting.

## Run it

Requires Python 3.11. No Docker or cloud account needed.

```bash
python -m venv .venv
.venv\Scripts\activate          # Windows   (macOS/Linux: source .venv/bin/activate)
pip install -r requirements.txt

python run_all.py               # full pipeline using the raw data in data/raw (about 2 minutes)
python run_all.py --refresh     # re-download the sources first
python -m pytest -q             # tests
streamlit run app/dashboard.py  # dashboard
python -m evca check            # README numbers match metrics.json
```

Run one stage at a time with `python run_all.py --only ingest load dbt quality analytics models report`.
To work on the warehouse directly: `cd warehouse && dbt build --profiles-dir .`, or `dbt docs generate --profiles-dir . && dbt docs serve --profiles-dir .`
for the lineage graph.

## Repository layout

```
src/evca/          ingest.py · load.py · quality.py · pipeline.py · metrics.py · readme.py
  analytics/       kpis.py (runs sql/kpi_queries.sql) · site.py + site_template.html (GitHub Pages report)
  ds/              features.py · session_models.py · causal.py · forecast.py · segments.py
warehouse/         dbt project: models/{staging,intermediate,marts}, seeds, tests, macros
sql/               KPI queries
app/               Streamlit dashboard
data/raw/          source snapshot + _manifest.json (the DuckDB file is rebuilt, not committed)
results/           metrics.json · data_quality.md · figures/ · forecast and segment outputs
docs/              GitHub Pages site (generated)
tests/             pytest suite
```

## Data sources and licence

- **Charging sessions:** NREL *Workplace Charging Data* ([data.nrel.gov submission 182](https://data.nrel.gov/submissions/182)), accessed through the
  [ORNL Open Energy Hub](https://openenergyhub.ornl.gov/explore/dataset/workplace-charging-data/). Driver IDs are anonymous. Please cite NREL when reusing.
- **Weather:** [Open-Meteo](https://open-meteo.com/) historical archive (ERA5 reanalysis), CC BY 4.0.
- **Holidays:** the [`holidays`](https://pypi.org/project/holidays/) Python package.

Code is released under the MIT licence (see `LICENSE`).
