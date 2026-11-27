"""Unit tests for the statistical building blocks, on synthetic data with known answers."""
import numpy as np
import pandas as pd

from evca.analytics.kpis import SQL_FILE, parse_queries
from evca.ds.causal import did
from evca.ds.forecast import make_features, wape


def test_did_recovers_known_effect():
    rng = np.random.default_rng(0)
    rows = []
    for year, treated in ((2018, 0), (2019, 1)):
        for drv in range(80):
            level = rng.normal(12, 3)
            for post in (0, 1):
                # seasonal +1 kWh for everyone, true treatment effect -2.5 kWh
                y = level + 1.0 * post - 2.5 * post * treated + rng.normal(0, 0.5)
                rows.append(dict(driver_id=drv, year=year, post=post, treated=treated,
                                 unit=f"{drv}_{year}", kwh_per_session=y))
    res = did(pd.DataFrame(rows), "kwh_per_session")
    assert abs(res["effect"] + 2.5) < 0.3
    assert res["ci95"][0] < -2.5 < res["ci95"][1]
    assert res["p_value"] < 0.001


def test_wape():
    assert wape(np.array([10, 10]), np.array([8, 12])) == 0.2


def test_forecast_lags_are_strictly_past():
    d = pd.DataFrame({"date_day": pd.date_range("2019-01-01", periods=40), "energy_kwh": np.arange(40.0),
                      "era": "free", "is_workday": True, "is_holiday": False})
    f = make_features(d)
    assert f.loc[10, "lag7"] == 3.0
    assert np.isnan(f.loc[5, "lag7"])
    # rolling mean ends 7 days back: rows 3..30 for day 37 -> mean of 2..29
    assert f.loc[36, "roll28_mean_lag7"] == np.arange(2, 30).mean()


def test_every_kpi_query_is_named_and_parsed():
    q = parse_queries(SQL_FILE.read_text(encoding="utf-8"))
    assert {"overview", "era_summary", "idle_time_paid_era", "hourly_profile"} <= set(q)
    assert all(sql.lower().lstrip().startswith(("select", "with", "--")) for sql in q.values())
