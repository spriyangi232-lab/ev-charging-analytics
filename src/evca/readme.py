"""Write the README results block from results/metrics.json.

The block between <!-- RESULTS:START --> and <!-- RESULTS:END --> is generated,
never typed by hand. `python -m evca check` (and the test suite) fail if the
README block differs from what the current metrics would produce.
"""
from __future__ import annotations

import re

from evca import config, metrics

README = config.ROOT / "README.md"
START, END = "<!-- RESULTS:START -->", "<!-- RESULTS:END -->"


def _pct(v: float, signed: bool = False) -> str:
    s = f"{abs(v) * 100:.0f}%"
    return (("+" if v > 0 else "−") + s) if signed else s


def render_block(m: dict) -> str:
    a, dq, sm, cp, fc, sg = (m["analytics"], m["data_quality"], m["session_models"], m["causal_pricing"],
                             m["forecast"], m["segments"])
    ov, idle, dep = a["overview"], a["idle_time_paid_era"], a["departure_accuracy"]
    e, s, ir = sm["energy"], sm["stay"], sm["idle_risk"]
    k = cp["effects"]["kwh_per_session"]
    rows = [
        ("Data", "Sessions in the fact table", f"{ov['sessions']:,} of {dq['raw_rows']:,} raw rows ({dq['pct_rows_kept']:.1%} kept)"),
        ("Data", "Drivers / charging ports", f"{ov['drivers']:,} / {ov['stations']:,}"),
        ("Data", "Period", f"{ov['first_day']} to {ov['last_day']}"),
        ("Data", "dbt models / data tests (all passing)", f"{m['pipeline']['dbt_models']} / {m['pipeline']['dbt_tests']}"),
        ("Data", "Charge windows observed vs. repaired", f"{dq['pct_sessions_observed_timing']:.0%} observed, rest rebuilt from energy ÷ power"),
        ("Analytics", "Energy delivered", f"{ov['energy_mwh']:,} MWh ({ov['avg_kwh_per_session']} kWh per session)"),
        ("Analytics", "Share of daily energy drawn 07:00-11:00", _pct(a["headline"]["share_of_daily_energy_07_to_11"])),
        ("Analytics", "Peak hour load vs. daily average", f"{a['headline']['peak_to_average_load_ratio']:.1f}× at {a['headline']['peak_hour']:02d}:00"),
        ("Analytics", "Plugged-in time spent idle (car already full)", f"{_pct(idle['idle_share_of_plug_time'])} ({idle['total_idle_port_hours']:,.0f} port-hours)"),
        ("Analytics", "Drivers leaving within 30 min of their stated time", _pct(dep["share_within_30_min"])),
        ("Analytics", "Energy used by the top 10% of drivers", _pct(a["driver_concentration"]["top10pct_energy_share"])),
        ("Analytics", "Sessions per workday, COVID vs. pre-COVID", _pct(a["headline"]["covid_drop_sessions_per_workday"], signed=True)),
        ("Data science", "Energy model MAE vs. driver's own request",
         f"{e['test']['lightgbm']['mae']:.2f} vs {e['test']['baseline_driver_request']['mae']:.2f} kWh ({_pct(e['mae_reduction_vs_driver_request'])} lower)"),
        ("Data science", "Stay-time model MAE vs. driver's own estimate",
         f"{s['lightgbm']['mae']:.2f} vs {s['baseline_driver_expected_departure']['mae']:.2f} h ({_pct(s['mae_reduction_vs_driver_estimate'])} lower)"),
        ("Data science", "Idle-risk classifier (idle > 2 h)",
         f"ROC-AUC {ir['roc_auc']:.2f} (rule: {ir['baseline_rule_expected_stay_gt_6h']['roc_auc']:.2f}); precision in top 20%: {_pct(ir['precision_top20pct'])}"),
        ("Data science", "Causal effect of paid charging on kWh per session (DiD)",
         f"{k['effect']:+.1f} kWh ({_pct(k['relative_effect'], signed=True)}, 95% CI {k['ci95'][0]:.1f} to {k['ci95'][1]:.1f}, p = {k['p_value']:.3f})"),
        ("Data science", "Placebo test (2018 vs. 2017)",
         f"{cp['placebo_2018_vs_2017']['kwh_per_session']['effect']:+.2f} kWh, p = {cp['placebo_2018_vs_2017']['kwh_per_session']['p_value']:.2f}"),
        ("Data science", "Daily energy forecast WAPE (workdays, 6-fold backtest)",
         f"{fc['best_model']} {fc['scores'][fc['best_model']]['wape_workdays']:.1%} vs same-day-last-week {fc['scores']['seasonal_naive']['wape_workdays']:.1%}"),
        ("Data science", "Driver personas (k-means)", f"k = {sg['k']}, silhouette {sg['silhouette']:.2f}: " + "; ".join(
            f"{p['label']} ({p['drivers']})" for p in sg["segments"])),
    ]
    lines = ["| Area | Metric | Result |", "|---|---|---|"] + [f"| {a_} | {b} | {c} |" for a_, b, c in rows]
    return f"{START}\n" + "\n".join(lines) + f"\n{END}"


def current_block() -> str | None:
    text = README.read_text(encoding="utf-8")
    match = re.search(re.escape(START) + ".*?" + re.escape(END), text, flags=re.S)
    return match.group(0) if match else None


def run() -> dict:
    if not README.exists():
        return {"skipped": "README.md missing"}
    text = README.read_text(encoding="utf-8")
    block = render_block(metrics.load())
    new = re.sub(re.escape(START) + ".*?" + re.escape(END), lambda _: block, text, flags=re.S)
    README.write_text(new, encoding="utf-8")
    return {"updated": new != text}


def check() -> bool:
    return current_block() == render_block(metrics.load())
