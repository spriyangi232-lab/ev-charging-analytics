"""Orchestrator: runs every stage in order, timing each one and logging to
results/pipeline_run.json so a run can be audited afterwards.

    python -m evca run                # whole pipeline (uses cached raw data)
    python -m evca run --refresh      # re-download the sources first
    python -m evca run --only dbt     # one stage
"""
from __future__ import annotations

import json
import logging
import os
import time
from datetime import datetime, timezone

from evca import config

log = logging.getLogger("evca")


def stage_ingest(refresh: bool = False) -> dict:
    from evca import ingest
    return {k: v["rows"] for k, v in ingest.run(refresh=refresh).items()}


def stage_load(**_) -> dict:
    from evca import load
    return load.run()


def stage_dbt(**_) -> dict:
    """dbt build = seed + run + test in dependency order; any failing test stops the pipeline."""
    # Run dbt in its own process: the dbt-duckdb adapter keeps its connection
    # open, which would lock the database file for the later stages.
    import subprocess
    import sys

    from evca import metrics

    env = {**os.environ, "EVCA_DUCKDB_PATH": str(config.DUCKDB_PATH)}
    cmd = [sys.executable, "-c", "from dbt.cli.main import cli; cli()", "build",
           "--project-dir", str(config.DBT_DIR), "--profiles-dir", str(config.DBT_DIR)]
    proc = subprocess.run(cmd, env=env, cwd=config.DBT_DIR)
    if proc.returncode != 0:
        raise RuntimeError("dbt build failed (a model or data test failed): see dbt output above")
    results = json.loads((config.DBT_DIR / "target" / "run_results.json").read_text())["results"]
    statuses: dict[str, int] = {}
    kinds: dict[str, int] = {}
    for r in results:
        statuses[r["status"]] = statuses.get(r["status"], 0) + 1
        kind = r["unique_id"].split(".")[0]
        kinds[kind] = kinds.get(kind, 0) + 1
    prev = metrics.load().get("pipeline", {})
    metrics.save_section("pipeline", {**prev, "dbt_models": kinds.get("model", 0),
                                      "dbt_tests": kinds.get("test", 0), "dbt_seeds": kinds.get("seed", 0),
                                      "dbt_status": statuses})
    return statuses


def stage_quality(**_) -> dict:
    from evca import quality
    return quality.run()


def stage_analytics(**_) -> dict:
    from evca.analytics import kpis
    return kpis.run()


def stage_models(**_) -> dict:
    from evca.ds import causal, forecast, segments, session_models
    return {
        "session_models": session_models.run(),
        "causal": causal.run(),
        "forecast": forecast.run(),
        "segments": segments.run(),
    }


def stage_report(**_) -> dict:
    from evca import metrics, readme
    from evca.analytics import site

    prev = metrics.load().get("pipeline", {})
    metrics.save_section("pipeline", {**prev, "generated_utc": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")})
    return {"site": site.run(), "readme": readme.run()}


STAGES = {
    "ingest": stage_ingest,
    "load": stage_load,
    "dbt": stage_dbt,
    "quality": stage_quality,
    "analytics": stage_analytics,
    "models": stage_models,
    "report": stage_report,
}


def run(only: list[str] | None = None, refresh: bool = False) -> dict:
    config.RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    selected = only or list(STAGES)
    record = {"started_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"), "stages": {}}
    for name in selected:
        t0 = time.perf_counter()
        log.info("=== stage: %s", name)
        out = STAGES[name](refresh=refresh)
        secs = round(time.perf_counter() - t0, 1)
        record["stages"][name] = {"seconds": secs, "output": out}
        log.info("=== %s done in %.1fs", name, secs)
    record["finished_utc"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
    if only is None:
        (config.RESULTS_DIR / "pipeline_run.json").write_text(json.dumps(record, indent=2, default=str))
    return record
