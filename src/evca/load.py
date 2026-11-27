"""Load: copy raw files into the DuckDB `raw` schema (bronze layer).

Columns are kept exactly as delivered (text stays text, the string 'NULL'
stays 'NULL'); all typing and cleaning happens in dbt so it is versioned,
tested and documented in one place. Two lineage columns are added to every
table: the source file name and the load timestamp.
"""
from __future__ import annotations

import json
import logging

import duckdb
import pandas as pd

from evca import config

log = logging.getLogger(__name__)


def _weather_frame() -> pd.DataFrame:
    payload = json.loads(config.RAW_WEATHER.read_text())
    return pd.DataFrame(payload["daily"]).rename(columns={"time": "weather_date"})


def run() -> dict[str, int]:
    config.DUCKDB_PATH.parent.mkdir(parents=True, exist_ok=True)
    con = duckdb.connect(str(config.DUCKDB_PATH))
    try:
        con.execute("create schema if not exists raw")
        sessions = str(config.RAW_SESSIONS).replace("\\", "/")
        con.execute(
            f"""
            create or replace table raw.sessions as
            select *, '{config.RAW_SESSIONS.name}' as _source_file, now() as _loaded_at
            from read_parquet('{sessions}')
            """
        )
        weather = _weather_frame()  # noqa: F841  (registered by name below)
        con.execute(
            f"""
            create or replace table raw.weather_daily as
            select *, '{config.RAW_WEATHER.name}' as _source_file, now() as _loaded_at
            from weather
            """
        )
        hol = str(config.RAW_HOLIDAYS).replace("\\", "/")
        con.execute(
            f"""
            create or replace table raw.holidays as
            select *, '{config.RAW_HOLIDAYS.name}' as _source_file, now() as _loaded_at
            from read_csv('{hol}', header=true, columns={{'holiday_date':'DATE','holiday_name':'VARCHAR'}})
            """
        )
        counts = {
            t: con.execute(f"select count(*) from raw.{t}").fetchone()[0]
            for t in ("sessions", "weather_daily", "holidays")
        }
    finally:
        con.close()
    log.info("loaded raw tables: %s", counts)
    return counts
