"""Feature engineering shared by the models.

Key rule: a feature may only use information that exists when the driver
submits the charging request. Driver-history features are therefore built
from *earlier* sessions only (shift(1) before every expanding statistic);
tests/test_features.py checks this.
"""
from __future__ import annotations

import pandas as pd

from evca import metrics

SESSION_SQL = """
select f.*, d.temp_mean_c, d.snowfall_cm, d.is_holiday, d.iso_dow,
       v.approx_battery_kwh
from marts.fct_charging_sessions f
join marts.dim_date d on d.date_day = f.session_date
left join reference.vehicle_models v on v.vehicle_model = f.vehicle_model
order by f.requested_at, f.session_id
"""


def load_sessions() -> pd.DataFrame:
    con = metrics.connect()
    try:
        df = con.execute(SESSION_SQL).df()
    finally:
        con.close()
    df["requested_at"] = pd.to_datetime(df["requested_at"])
    df["session_date"] = pd.to_datetime(df["session_date"])
    return df


def _past_mean(g: pd.Series) -> pd.Series:
    return g.shift(1).expanding().mean()


def add_driver_history(df: pd.DataFrame) -> pd.DataFrame:
    """Per-driver statistics of previous sessions (never the current one)."""
    df = df.sort_values(["driver_id", "requested_at", "session_id"]).copy()
    g = df.groupby("driver_id", sort=False)
    df["hist_sessions"] = g.cumcount()
    df["hist_energy_mean"] = g["energy_kwh"].transform(_past_mean)
    df["hist_energy_last"] = g["energy_kwh"].shift(1)
    df["ratio_tmp"] = df["energy_kwh"] / df["kwh_requested"]
    df["hist_delivered_to_requested"] = df.groupby("driver_id", sort=False)["ratio_tmp"].transform(_past_mean)
    df["hist_plug_hours_mean"] = g["plug_hours"].transform(lambda s: s.shift(1).expanding().mean())
    df["hist_departure_error_mean"] = g["departure_error_hours"].transform(
        lambda s: s.shift(1).expanding().mean())
    df["hist_idle_hours_mean"] = g["idle_hours"].transform(lambda s: s.shift(1).expanding().mean())
    df["days_since_last"] = g["requested_at"].diff().dt.total_seconds() / 86400
    df = df.drop(columns="ratio_tmp")
    return df.sort_values(["requested_at", "session_id"]).reset_index(drop=True)


def add_request_features(df: pd.DataFrame) -> pd.DataFrame:
    df = df.copy()
    df["request_hour_frac"] = df["requested_at"].dt.hour + df["requested_at"].dt.minute / 60
    df["month"] = df["requested_at"].dt.month
    df["is_bev"] = (df["powertrain"] == "BEV").astype(int)
    df["is_phev"] = (df["powertrain"] == "PHEV").astype(int)
    df["is_paid_int"] = df["is_paid"].astype(int)
    df["is_pedestal"] = (~df["station_id"].str.startswith("LV")).astype(int)
    return df


ENERGY_FEATURES = [
    "kwh_requested", "miles_requested", "expected_stay_hours", "request_hour_frac", "iso_dow",
    "month", "is_bev", "is_phev", "approx_battery_kwh", "is_paid_int", "temp_mean_c",
    "hist_sessions", "hist_energy_mean", "hist_energy_last", "hist_delivered_to_requested",
    "days_since_last", "is_pedestal",
]

STAY_FEATURES = [
    "expected_stay_hours", "request_hour_frac", "iso_dow", "month", "kwh_requested",
    "is_bev", "is_phev", "temp_mean_c", "hist_sessions", "hist_plug_hours_mean",
    "hist_departure_error_mean", "hist_idle_hours_mean", "hist_energy_mean", "days_since_last",
]


def build_session_frame() -> pd.DataFrame:
    return add_request_features(add_driver_history(load_sessions()))
