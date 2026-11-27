"""Interactive dashboard over the DuckDB marts.

    streamlit run app/dashboard.py

Filters (date range, era, charger group, powertrain) apply to every chart on
the Operations and Drivers tabs; the Models tab shows results/metrics.json.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import duckdb
import pandas as pd
import plotly.express as px
import streamlit as st

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from evca import config  # noqa: E402

ERA_LABEL = {"free": "Free", "paid_pre_covid": "Paid, pre-COVID", "paid_covid": "Paid, COVID"}
ERA_COLOR = {"Free": "#2a78d6", "Paid, pre-COVID": "#eb6834", "Paid, COVID": "#1baf7a"}

st.set_page_config(page_title="Workplace EV charging", layout="wide")


@st.cache_data(show_spinner=False)
def load() -> tuple[pd.DataFrame, pd.DataFrame, dict]:
    if not config.DUCKDB_PATH.exists():
        st.error("Warehouse not found. Run `python -m evca run` first.")
        st.stop()
    con = duckdb.connect(str(config.DUCKDB_PATH), read_only=True)
    try:
        f = con.execute("""
            select f.*, s.station_group, d.is_workday
            from marts.fct_charging_sessions f
            join marts.dim_station s using (station_id)
            join marts.dim_date d on d.date_day = f.session_date""").df()
        h = con.execute("""
            select l.*, d.era, d.is_workday from marts.agg_hourly_load l
            join marts.dim_date d using (date_day)""").df()
    finally:
        con.close()
    f["era_label"] = f["era"].map(ERA_LABEL)
    f["session_date"] = pd.to_datetime(f["session_date"])
    h["date_day"] = pd.to_datetime(h["date_day"])
    m = json.loads(config.METRICS_PATH.read_text()) if config.METRICS_PATH.exists() else {}
    return f, h, m


f, hourly, M = load()

st.title("Workplace EV charging")
st.caption("NREL workplace charging sessions · DuckDB + dbt warehouse · all figures recompute with the filters")

with st.sidebar:
    st.header("Filters")
    d0, d1 = f["session_date"].min().date(), f["session_date"].max().date()
    rng = st.date_input("Date range", (d0, d1), min_value=d0, max_value=d1)
    eras = st.multiselect("Era", list(ERA_LABEL.values()), default=list(ERA_LABEL.values()))
    groups = st.multiselect("Charger group", sorted(f["station_group"].unique()), default=sorted(f["station_group"].unique()))
    pts = st.multiselect("Powertrain", sorted(f["powertrain"].unique()), default=sorted(f["powertrain"].unique()))

start, end = (rng if isinstance(rng, tuple) and len(rng) == 2 else (d0, d1))
sel = f[(f["session_date"].dt.date >= start) & (f["session_date"].dt.date <= end)
        & f["era_label"].isin(eras) & f["station_group"].isin(groups) & f["powertrain"].isin(pts)]

if sel.empty:
    st.warning("No sessions match these filters.")
    st.stop()

c = st.columns(5)
c[0].metric("Sessions", f"{len(sel):,}")
c[1].metric("Drivers", f"{sel['driver_id'].nunique():,}")
c[2].metric("Energy", f"{sel['energy_kwh'].sum() / 1000:,.1f} MWh")
c[3].metric("kWh / session", f"{sel['energy_kwh'].mean():.1f}")
idle = sel.dropna(subset=["plug_hours"])
c[4].metric("Idle share of plug time", f"{idle['idle_hours'].sum() / idle['plug_hours'].sum():.0%}" if len(idle) else "n/a",
            help="Only recorded after charging became paid (31 May 2019)")

tab1, tab2, tab3 = st.tabs(["Operations", "Drivers", "Models & causal study"])

with tab1:
    weekly = (sel.groupby([pd.Grouper(key="session_date", freq="W-MON"), "era_label"])
              .agg(sessions=("session_id", "count"), energy_kwh=("energy_kwh", "sum")).reset_index())
    fig = px.bar(weekly, x="session_date", y="sessions", color="era_label", color_discrete_map=ERA_COLOR,
                 labels={"session_date": "week", "sessions": "sessions", "era_label": "era"}, title="Weekly sessions")
    fig.update_layout(bargap=0.1, legend_title_text="")
    st.plotly_chart(fig, use_container_width=True)

    left, right = st.columns(2)
    hsel = hourly[(hourly["date_day"].dt.date >= start) & (hourly["date_day"].dt.date <= end) & hourly["is_workday"]
                  & hourly["era"].map(ERA_LABEL).isin(eras)]
    days = max(hsel["date_day"].nunique(), 1)
    prof = hsel.groupby("hour_of_day")["energy_kwh"].sum().reindex(range(24), fill_value=0) / days
    fig = px.line(x=prof.index, y=prof.values, labels={"x": "hour of day", "y": "average kW"},
                  title="Average workday load profile (all chargers)")
    fig.update_traces(line_color="#2a78d6", line_width=2)
    left.plotly_chart(fig, use_container_width=True)

    util = (sel.groupby("station_group").agg(sessions=("session_id", "count"), kwh=("energy_kwh", "sum"),
                                             ports=("station_id", "nunique")).reset_index()
            .assign(kwh_per_port=lambda d: d["kwh"] / d["ports"]).sort_values("kwh_per_port"))
    fig = px.bar(util, x="kwh_per_port", y="station_group", orientation="h", title="Energy per port by charger group",
                 labels={"kwh_per_port": "kWh per port", "station_group": ""})
    fig.update_traces(marker_color="#2a78d6")
    right.plotly_chart(fig, use_container_width=True)

    if len(idle):
        fig = px.histogram(idle, x="idle_hours", nbins=48, range_x=[0, 12],
                           title="Idle hours after the battery was full (paid era)", labels={"idle_hours": "idle hours"})
        fig.update_traces(marker_color="#2a78d6")
        st.plotly_chart(fig, use_container_width=True)

with tab2:
    drv = (sel.groupby(["driver_id", "powertrain"]).agg(sessions=("session_id", "count"), kwh=("energy_kwh", "sum"),
                                                         avg_kwh=("energy_kwh", "mean"),
                                                         avg_arrival=("request_hour", "mean")).reset_index())
    left, right = st.columns(2)
    fig = px.scatter(drv, x="sessions", y="avg_kwh", color="powertrain", hover_data=["driver_id", "kwh"],
                     title="Drivers: frequency vs energy per session",
                     color_discrete_map={"BEV": "#2a78d6", "PHEV": "#eb6834", "Unknown": "#9a988f"})
    left.plotly_chart(fig, use_container_width=True)
    drv = drv.sort_values("kwh", ascending=False).reset_index(drop=True)
    drv["cum_share"] = drv["kwh"].cumsum() / drv["kwh"].sum()
    drv["driver_pct"] = (drv.index + 1) / len(drv)
    fig = px.line(drv, x="driver_pct", y="cum_share", title="Energy concentration (Lorenz-style)",
                  labels={"driver_pct": "share of drivers (heaviest first)", "cum_share": "share of energy"})
    fig.update_layout(xaxis_tickformat=".0%", yaxis_tickformat=".0%")
    fig.update_traces(line_color="#2a78d6")
    right.plotly_chart(fig, use_container_width=True)
    seg_path = config.RESULTS_DIR / "driver_segments.csv"
    if M.get("segments"):
        st.subheader("Driver personas (pre-COVID, k-means)")
        st.dataframe(pd.DataFrame(M["segments"]["segments"]).drop(columns=["segment"]).round(2), use_container_width=True)

with tab3:
    if not M:
        st.info("Run the pipeline to populate model results.")
    else:
        sm, cp, fc = M["session_models"], M["causal_pricing"], M["forecast"]
        a, b, c3 = st.columns(3)
        a.metric("Energy model MAE", f"{sm['energy']['test']['lightgbm']['mae']:.2f} kWh",
                 f"{-sm['energy']['mae_reduction_vs_driver_request']:.0%} vs driver request", delta_color="inverse")
        b.metric("Stay model MAE", f"{sm['stay']['lightgbm']['mae']:.2f} h",
                 f"{-sm['stay']['mae_reduction_vs_driver_estimate']:.0%} vs driver estimate", delta_color="inverse")
        c3.metric("Idle-risk ROC-AUC", f"{sm['idle_risk']['roc_auc']:.2f}")
        st.subheader("Causal effect of paid charging (difference-in-differences)")
        st.dataframe(pd.DataFrame([{"outcome": cp["outcomes"][o], "effect": v["effect"], "ci_low": v["ci95"][0],
                                    "ci_high": v["ci95"][1], "p_value": v["p_value"]}
                                   for o, v in cp["effects"].items()]).round(3), use_container_width=True)
        st.subheader("Forecast backtest (workday WAPE)")
        st.dataframe(pd.DataFrame({k: {"WAPE": v["wape_workdays"], "MAE kWh/day": v["mae_kwh_workdays"]}
                                   for k, v in fc["scores"].items()}).T.round(3), use_container_width=True)
        for img in ["forecast_backtest.png", "shap_energy_model.png", "shap_stay_model.png"]:
            p = config.FIGURES_DIR / img
            if p.exists():
                st.image(str(p))
