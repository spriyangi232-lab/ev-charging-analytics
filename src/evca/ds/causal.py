"""Did charging for electricity change how employees charge?

On 2019-05-31 the site switched from free charging to paid charging. A naive
before/after comparison is biased: the driver population grew over time and
charging is seasonal (spring vs summer). Design:

  Difference-in-differences with the previous year as the control.
    before window: Feb 1 - May 30      after window: Jun 1 - Sep 30
    treated year:  2019 (price introduced between the windows)
    control year:  2018 (same calendar windows, no price change)
  Only drivers active in both windows of a year enter that year, so the
  comparison is within the same people (driver fixed effects).

  effect = (after - before)_2019  -  (after - before)_2018

This removes the seasonal change (assumed similar in both years: the
parallel-trends assumption) and the change in who charges. Standard errors
are clustered by driver. A placebo test re-runs the design with 2018 as the
"treated" year and 2017 as control; it should find no effect.

Identity caveat found in the data: the paid system re-issued most accounts.
88 driver ids end in May 2019 and 59 new ids start in June 2019. The
within-driver estimate therefore uses the drivers whose id carried over (the
"stayers"). As a robustness check that does not depend on ids at all, the same
DiD is run on site-level daily data (all drivers, day-of-week fixed effects,
HAC standard errors).

Outcomes per driver and window:
  * sessions per workday (charging frequency)
  * mean kWh per session
  * mean kWh requested per session
  * share of sessions with < 5 kWh (top-ups that were "free to take")
"""
from __future__ import annotations

import numpy as np
import pandas as pd
import statsmodels.formula.api as smf

from evca import metrics

OUTCOMES = {
    "sessions_per_workday": "Sessions per workday",
    "kwh_per_session": "kWh per session",
    "kwh_requested": "kWh requested per session",
    "share_small_topups": "Share of sessions < 5 kWh",
}


def _workdays(con, start: str, end: str) -> int:
    return con.execute(
        "select count(*) from marts.dim_date where is_workday and date_day between ? and ?", [start, end]
    ).fetchone()[0]


def build_panel(sessions: pd.DataFrame, workdays: dict, treated_year: int, control_year: int) -> pd.DataFrame:
    rows = []
    for year in (control_year, treated_year):
        for post, (a, b) in enumerate([(f"{year}-02-01", f"{year}-05-30"), (f"{year}-06-01", f"{year}-09-30")]):
            w = sessions[(sessions["session_date"] >= a) & (sessions["session_date"] <= b)]
            g = w.groupby("driver_id")
            part = pd.DataFrame({
                "sessions_per_workday": g.size() / workdays[(year, post)],
                "kwh_per_session": g["energy_kwh"].mean(),
                "kwh_requested": g["kwh_requested"].mean(),
                "share_small_topups": g["energy_kwh"].apply(lambda s: (s < 5).mean()),
            }).reset_index()
            part["year"], part["post"], part["treated"] = year, post, int(year == treated_year)
            rows.append(part)
    panel = pd.concat(rows, ignore_index=True)
    # keep drivers seen in both windows of the same year (balanced within year)
    both = panel.groupby(["driver_id", "year"])["post"].transform("nunique") == 2
    panel = panel[both].copy()
    panel["unit"] = panel["driver_id"].astype(str) + "_" + panel["year"].astype(str)
    return panel


def did(panel: pd.DataFrame, outcome: str) -> dict:
    d = panel.dropna(subset=[outcome])
    # unit (driver-year) fixed effects absorb level differences between people
    # and years; post captures the seasonal change; post:treated is the effect.
    model = smf.ols(f"{outcome} ~ post + post:treated + C(unit)", data=d).fit(
        cov_type="cluster", cov_kwds={"groups": d["driver_id"]})
    coef, se = model.params["post:treated"], model.bse["post:treated"]
    lo, hi = model.conf_int().loc["post:treated"]
    before_treated = d[(d.treated == 1) & (d.post == 0)][outcome].mean()
    means = d.groupby(["treated", "post"])[outcome].mean()
    return {
        "effect": coef, "std_error": se, "ci95": [lo, hi], "p_value": model.pvalues["post:treated"],
        "relative_effect": coef / before_treated if before_treated else np.nan,
        "means": {"control_before": means[(0, 0)], "control_after": means[(0, 1)],
                  "treated_before": means[(1, 0)], "treated_after": means[(1, 1)]},
        "n_driver_windows": len(d), "n_drivers": d["driver_id"].nunique(),
    }


SITE_SQL = """
select date_day, year, iso_dow, sessions, avg_energy_kwh,
       case when month between 6 and 9 then 1 else 0 end as post
from marts.agg_daily_site
where is_workday and year in (?, ?)
  and ((month between 2 and 5 and not (month = 5 and day(date_day) = 31)) or month between 6 and 9)
"""


def site_level_did(con, treated_year: int, control_year: int) -> dict:
    d = con.execute(SITE_SQL, [control_year, treated_year]).df()
    d["treated"] = (d["year"] == treated_year).astype(int)
    out = {}
    for outcome in ("avg_energy_kwh", "sessions"):
        m = smf.ols(f"{outcome} ~ post * treated + C(iso_dow)", data=d.dropna(subset=[outcome])).fit(
            cov_type="HAC", cov_kwds={"maxlags": 5})
        lo, hi = m.conf_int().loc["post:treated"]
        out[outcome] = {"effect": m.params["post:treated"], "ci95": [lo, hi],
                        "p_value": m.pvalues["post:treated"], "days": len(d)}
    return out


def id_churn(con) -> dict:
    q = "select count(*) from marts.dim_driver where strftime({col}, '%Y-%m') = ?"
    return {
        "ids_last_seen_may_2019": con.execute(q.format(col="last_session_date"), ["2019-05"]).fetchone()[0],
        "ids_first_seen_jun_2019": con.execute(q.format(col="first_session_date"), ["2019-06"]).fetchone()[0],
        "median_ids_first_seen_per_month_2018": con.execute(
            "select median(n) from (select count(*) n from marts.dim_driver "
            "where year(first_session_date) = 2018 group by strftime(first_session_date, '%Y-%m'))"
        ).fetchone()[0],
    }


def run() -> dict:
    con = metrics.connect()
    try:
        sessions = con.execute(
            "select driver_id, session_date, energy_kwh, kwh_requested from marts.fct_charging_sessions"
        ).df()
        workdays = {}
        for y in (2017, 2018, 2019):
            workdays[(y, 0)] = _workdays(con, f"{y}-02-01", f"{y}-05-30")
            workdays[(y, 1)] = _workdays(con, f"{y}-06-01", f"{y}-09-30")
        site = site_level_did(con, 2019, 2018)
        site_placebo = site_level_did(con, 2018, 2017)
        churn = id_churn(con)
    finally:
        con.close()
    sessions["session_date"] = pd.to_datetime(sessions["session_date"]).dt.strftime("%Y-%m-%d")

    main = build_panel(sessions, workdays, treated_year=2019, control_year=2018)
    placebo = build_panel(sessions, workdays, treated_year=2018, control_year=2017)
    naive = {}
    for o in OUTCOMES:
        t = main[main.treated == 1]
        naive[o] = t[t.post == 1][o].mean() - t[t.post == 0][o].mean()

    section = {
        "design": "Difference-in-differences, Feb-May vs Jun-Sep, 2019 (price introduced 2019-05-31) vs 2018",
        "outcomes": OUTCOMES,
        "effects": {o: did(main, o) for o in OUTCOMES},
        "naive_before_after": naive,
        "placebo_2018_vs_2017": {o: did(placebo, o) for o in OUTCOMES},
        "site_level_did": site,
        "site_level_placebo_2018_vs_2017": site_placebo,
        "driver_id_churn": churn,
        "drivers_treated_year": int(main[main.treated == 1]["driver_id"].nunique()),
        "drivers_control_year": int(main[main.treated == 0]["driver_id"].nunique()),
    }
    metrics.save_section("causal_pricing", section)
    return {o: round(v["effect"], 3) for o, v in section["effects"].items()}
