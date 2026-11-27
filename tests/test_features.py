"""Leakage tests: driver-history features may only use earlier sessions."""
import numpy as np
import pandas as pd

from evca.ds.features import add_driver_history


def _frame():
    t = pd.Timestamp("2019-01-07 08:00")
    rows = []
    for driver, energies in {1: [10.0, 20.0, 30.0, 40.0], 2: [5.0, 7.0]}.items():
        for i, e in enumerate(energies):
            rows.append(dict(session_id=f"{driver}-{i}", driver_id=driver, requested_at=t + pd.Timedelta(days=i),
                             energy_kwh=e, kwh_requested=e * 2, plug_hours=np.nan, departure_error_hours=np.nan,
                             idle_hours=np.nan))
    return pd.DataFrame(rows).sample(frac=1, random_state=0)  # shuffled on purpose


def test_history_uses_only_past_sessions():
    d = add_driver_history(_frame()).set_index("session_id")
    assert np.isnan(d.loc["1-0", "hist_energy_mean"])          # first session has no history
    assert d.loc["1-1", "hist_energy_mean"] == 10.0             # only session 0
    assert d.loc["1-3", "hist_energy_mean"] == 20.0             # mean(10, 20, 30), never 40
    assert d.loc["1-3", "hist_energy_last"] == 30.0
    assert d.loc["1-2", "hist_sessions"] == 2


def test_history_does_not_mix_drivers():
    d = add_driver_history(_frame()).set_index("session_id")
    assert np.isnan(d.loc["2-0", "hist_energy_mean"])
    assert d.loc["2-1", "hist_energy_mean"] == 5.0


def test_request_ratio_history_is_lagged():
    d = add_driver_history(_frame()).set_index("session_id")
    # delivered / requested is 0.5 for every session; the first has no history
    assert np.isnan(d.loc["1-0", "hist_delivered_to_requested"])
    assert d.loc["1-2", "hist_delivered_to_requested"] == 0.5
