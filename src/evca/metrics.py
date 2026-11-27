"""Single source of truth for every number the project reports.

Each stage writes its own section of results/metrics.json. The README, the
website and the dashboard read from this file, and scripts/check_numbers.py
fails if a number in the README does not match it.
"""
from __future__ import annotations

import json
import math
from typing import Any

import duckdb
import numpy as np

from evca import config


def _clean(o: Any) -> Any:
    if isinstance(o, dict):
        return {str(k): _clean(v) for k, v in o.items()}
    if isinstance(o, (list, tuple)):
        return [_clean(v) for v in o]
    if isinstance(o, (np.integer,)):
        return int(o)
    if isinstance(o, (np.floating, float)):
        f = float(o)
        return None if math.isnan(f) or math.isinf(f) else round(f, 4)
    if isinstance(o, np.bool_):
        return bool(o)
    return o


def load() -> dict:
    if config.METRICS_PATH.exists():
        return json.loads(config.METRICS_PATH.read_text())
    return {}


def save_section(name: str, values: dict) -> dict:
    config.RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    m = load()
    m[name] = _clean(values)
    config.METRICS_PATH.write_text(json.dumps(m, indent=2, sort_keys=False))
    return m[name]


def connect() -> duckdb.DuckDBPyConnection:
    return duckdb.connect(str(config.DUCKDB_PATH), read_only=True)
