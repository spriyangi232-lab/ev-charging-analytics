"""Run the named KPI queries in sql/kpi_queries.sql and store the results.

Single-row queries are stored as a dict, multi-row queries as a list of rows.
Also derives a handful of headline numbers (for example the COVID drop) so the
README and website never compute numbers on their own.
"""
from __future__ import annotations

import re

from evca import config, metrics

SQL_FILE = config.ROOT / "sql" / "kpi_queries.sql"


def parse_queries(text: str) -> dict[str, str]:
    """Split the file on '-- name: <id>' markers."""
    parts = re.split(r"^--\s*name:\s*(\w+)\s*$", text, flags=re.M)
    return {parts[i]: parts[i + 1].strip().rstrip(";") for i in range(1, len(parts), 2)}


def run() -> dict:
    queries = parse_queries(SQL_FILE.read_text(encoding="utf-8"))
    out: dict = {}
    con = metrics.connect()
    try:
        for name, sql in queries.items():
            df = con.execute(sql).df()
            for c in df.columns:
                if str(df[c].dtype).startswith(("datetime", "date")) or df[c].dtype == object:
                    df[c] = df[c].astype(str)
            rows = df.to_dict(orient="records")
            out[name] = rows[0] if len(rows) == 1 and name not in {"powertrain_mix"} else rows
    finally:
        con.close()

    era = {r["era"]: r for r in out["era_summary"]}
    pre, cov = era["paid_pre_covid"], era["paid_covid"]
    prof = out["hourly_profile"]
    peak = max(prof, key=lambda r: r["avg_kw"])
    out["headline"] = {
        "covid_drop_sessions_per_workday": cov["avg_sessions_per_workday"] / pre["avg_sessions_per_workday"] - 1,
        "peak_hour": int(peak["hour_of_day"]),
        "peak_hour_avg_kw": peak["avg_kw"],
        "peak_to_average_load_ratio": peak["avg_kw"] / (sum(r["avg_kw"] for r in prof) / 24),
        "share_of_daily_energy_07_to_11": sum(r["avg_kw"] for r in prof if 7 <= r["hour_of_day"] <= 10)
        / sum(r["avg_kw"] for r in prof),
    }
    metrics.save_section("analytics", out)
    return {"queries": len(queries)}
