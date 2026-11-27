"""Integration test: build the whole warehouse from the raw snapshot into a
temporary DuckDB file, run every dbt model and data test, then check
invariants across layers."""
import os

import duckdb
import pytest

from evca import config


@pytest.fixture(scope="module")
def warehouse(tmp_path_factory):
    db = tmp_path_factory.mktemp("wh") / "test.duckdb"
    old = config.DUCKDB_PATH
    config.DUCKDB_PATH = db
    os.environ["EVCA_DUCKDB_PATH"] = str(db)
    try:
        from evca import pipeline
        pipeline.run(only=["load", "dbt"])
        yield duckdb.connect(str(db), read_only=True)
    finally:
        config.DUCKDB_PATH = old
        os.environ.pop("EVCA_DUCKDB_PATH", None)


def one(con, sql):
    return con.execute(sql).fetchone()[0]


def test_no_rows_lost_before_marts(warehouse):
    raw = one(warehouse, "select count(*) from raw.sessions")
    assert raw == one(warehouse, "select count(*) from staging.stg_charging_sessions")
    assert raw == one(warehouse, "select count(*) from intermediate.int_sessions_flagged")


def test_fact_removes_only_duplicates_and_missing_energy(warehouse):
    expected = one(warehouse, """select count(*) from intermediate.int_sessions_flagged
                                 where not dq_duplicate_request and not dq_missing_energy""")
    assert one(warehouse, "select count(*) from marts.fct_charging_sessions") == expected


def test_calendar_complete_with_weather(warehouse):
    days = (config.DATA_END - config.DATA_START).days + 1
    assert one(warehouse, "select count(*) from marts.dim_date") == days
    assert one(warehouse, "select count(*) from marts.dim_date where temp_mean_c is null") == 0


def test_eras_follow_policy_dates(warehouse):
    assert one(warehouse, f"select count(*) from marts.fct_charging_sessions where era = 'free' and session_date >= '{config.PAID_START}'") == 0
    assert one(warehouse, f"select count(*) from marts.fct_charging_sessions where era = 'paid_covid' and session_date < '{config.COVID_START}'") == 0


def test_repaired_windows_respect_charger_power(warehouse):
    worst = one(warehouse, "select max(energy_kwh / charge_hours) from marts.fct_charging_sessions where charge_hours > 0")
    assert worst <= 7.7 + 1e-6
