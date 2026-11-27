"""Central configuration: paths, source URLs and the analysis calendar.

Every module imports from here so that one change (for example a new data
location) applies everywhere.
"""
from __future__ import annotations

import os
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]

DATA_DIR = ROOT / "data"
RAW_DIR = DATA_DIR / "raw"
WAREHOUSE_DIR = DATA_DIR / "warehouse"
# The DuckDB file can be redirected (tests point it at a temp folder).
DUCKDB_PATH = Path(os.environ.get("EVCA_DUCKDB_PATH", WAREHOUSE_DIR / "ev_charging.duckdb"))
DBT_DIR = ROOT / "warehouse"
RESULTS_DIR = ROOT / "results"
FIGURES_DIR = RESULTS_DIR / "figures"
METRICS_PATH = RESULTS_DIR / "metrics.json"
SITE_DIR = ROOT / "docs"

# --- Sources -----------------------------------------------------------------
# NREL "Workplace Charging Data" (data.nrel.gov submission 182), mirrored as a
# queryable dataset on the ORNL Open Energy Hub (OpenDataSoft API, no key).
SESSIONS_DATASET_ID = "workplace-charging-data"
SESSIONS_EXPORT_URL = (
    "https://openenergyhub.ornl.gov/api/explore/v2.1/catalog/datasets/"
    f"{SESSIONS_DATASET_ID}/exports/parquet"
)
SESSIONS_COUNT_URL = (
    "https://openenergyhub.ornl.gov/api/explore/v2.1/catalog/datasets/"
    f"{SESSIONS_DATASET_ID}/records?limit=0"
)

# Open-Meteo historical weather archive (ERA5 reanalysis, no key).
# Site: NREL campus, Golden, Colorado. The dataset does not publish coordinates,
# so this is the documented assumption behind the weather join.
SITE_LAT, SITE_LON = 39.74, -105.17
SITE_TZ = "America/Denver"
WEATHER_URL = "https://archive-api.open-meteo.com/v1/archive"
WEATHER_DAILY_VARS = [
    "temperature_2m_max",
    "temperature_2m_min",
    "temperature_2m_mean",
    "precipitation_sum",
    "snowfall_sum",
]

RAW_SESSIONS = RAW_DIR / "workplace_charging_sessions.parquet"
RAW_WEATHER = RAW_DIR / "weather_daily_golden_co.json"
RAW_HOLIDAYS = RAW_DIR / "us_federal_holidays.csv"
MANIFEST = RAW_DIR / "_manifest.json"

# --- Analysis calendar ---------------------------------------------------------
DATA_START = date(2016, 11, 1)
DATA_END = date(2021, 10, 31)
# First paid session in the data (afterpaid flips from False to True).
PAID_START = date(2019, 5, 31)
# Colorado stay-at-home guidance began mid-March 2020.
COVID_START = date(2020, 3, 16)

RANDOM_SEED = 42
