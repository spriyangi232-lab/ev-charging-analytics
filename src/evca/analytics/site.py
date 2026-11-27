"""Build the static project website (docs/index.html) for GitHub Pages.

The page is one self-contained HTML file: Plotly from a CDN plus a JSON blob
with results/metrics.json and a few chart series pulled from the warehouse.
Every number in the text is filled in from that JSON at load time (elements
with data-m="path.to.value"), so the page can never disagree with the pipeline.
"""
from __future__ import annotations

import json

from evca import config, metrics

TEMPLATE = config.ROOT / "src" / "evca" / "analytics" / "site_template.html"


def _series() -> dict:
    con = metrics.connect()
    try:
        q = lambda sql: con.execute(sql).df()  # noqa: E731
        monthly = q("""
            select year_month, era, sum(sessions) as sessions, round(sum(energy_kwh)) as energy_kwh
            from marts.agg_daily_site group by 1, 2 order by 1""")
        hourly = q("""
            with grid as (
                select d.date_day, d.era, h.hour_of_day from marts.dim_date d
                cross join range(24) h(hour_of_day) where d.is_workday)
            select g.era, g.hour_of_day, round(avg(coalesce(l.energy_kwh, 0)), 2) as avg_kw
            from grid g left join marts.agg_hourly_load l
              on l.date_day = g.date_day and l.hour_of_day = g.hour_of_day
            group by 1, 2 order by 1, 2""")
        arrivals = q("""
            select request_hour as hour, count(*) as sessions from marts.fct_charging_sessions
            where era <> 'paid_covid' group by 1 order by 1""")
        stations = q("""
            select station_group, round(avg(charge_utilisation), 3) as utilisation, count(distinct station_id) as ports
            from marts.agg_station_monthly where year_month < '2020-03' group by 1 order by 2 desc""")
    finally:
        con.close()
    import pandas as pd
    backtest = pd.read_csv(config.RESULTS_DIR / "forecast_backtest.csv")
    backtest = backtest[backtest["is_workday"] == 1]
    return {
        "monthly": monthly.to_dict(orient="list"),
        "hourly": {era: g[["hour_of_day", "avg_kw"]].to_dict(orient="list") for era, g in hourly.groupby("era")},
        "arrivals": arrivals.to_dict(orient="list"),
        "stations": stations.to_dict(orient="list"),
        "backtest": backtest[["date_day", "actual", "lightgbm", "seasonal_naive"]].round(1).to_dict(orient="list"),
    }


def run() -> dict:
    data = {"m": metrics.load(), "s": _series()}
    blob = json.dumps(data, default=str, separators=(",", ":"))
    html = TEMPLATE.read_text(encoding="utf-8").replace("/*__DATA__*/null", blob)
    config.SITE_DIR.mkdir(parents=True, exist_ok=True)
    out = config.SITE_DIR / "index.html"
    out.write_text(html, encoding="utf-8")
    (config.SITE_DIR / ".nojekyll").write_text("")
    return {"file": str(out.relative_to(config.ROOT)), "kb": round(len(html) / 1024)}
