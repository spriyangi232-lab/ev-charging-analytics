"""Extract: land raw source data in data/raw exactly as received.

Three sources:
  1. EV charging sessions  - ORNL Open Energy Hub API (parquet export)
  2. Daily weather         - Open-Meteo historical archive API (JSON)
  3. US federal holidays   - generated with the `holidays` package (CSV)

Raw files are never edited by hand. Each download is recorded in
data/raw/_manifest.json with its URL, time, size, row count and SHA-256, so a
run can prove which bytes it used. Existing files are reused unless
`refresh=True`, which keeps the pipeline runnable offline and in CI.
"""
from __future__ import annotations

import hashlib
import json
import logging
import time
from datetime import datetime, timezone
from pathlib import Path

import holidays
import pandas as pd
import requests

from evca import config

log = logging.getLogger(__name__)


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _get(url: str, params: dict | None = None, retries: int = 4, timeout: int = 120) -> requests.Response:
    """GET with exponential backoff; raises after the last failed attempt."""
    for attempt in range(1, retries + 1):
        try:
            r = requests.get(url, params=params, timeout=timeout,
                             headers={"User-Agent": "ev-charging-analytics/1.0"})
            r.raise_for_status()
            return r
        except requests.RequestException as exc:
            if attempt == retries:
                raise
            wait = 2 ** attempt
            log.warning("GET %s failed (%s); retry %d in %ds", url, exc, attempt, wait)
            time.sleep(wait)
    raise RuntimeError("unreachable")


def _load_manifest() -> dict:
    if config.MANIFEST.exists():
        return json.loads(config.MANIFEST.read_text())
    return {}


def _record(manifest: dict, key: str, path: Path, url: str, rows: int) -> None:
    manifest[key] = {
        "file": path.name,
        "source_url": url,
        "fetched_at_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "bytes": path.stat().st_size,
        "rows": rows,
        "sha256": _sha256(path),
    }


def fetch_sessions(manifest: dict, refresh: bool) -> None:
    path = config.RAW_SESSIONS
    if path.exists() and not refresh:
        log.info("sessions: using cached %s", path.name)
        return
    expected = _get(config.SESSIONS_COUNT_URL).json()["total_count"]
    r = _get(config.SESSIONS_EXPORT_URL, timeout=300)
    tmp = path.with_suffix(".part")
    tmp.write_bytes(r.content)
    rows = len(pd.read_parquet(tmp))
    # Completeness check: the export must contain every record the API reports.
    if rows != expected:
        tmp.unlink()
        raise ValueError(f"sessions export has {rows} rows, API reports {expected}")
    tmp.replace(path)
    _record(manifest, "sessions", path, config.SESSIONS_EXPORT_URL, rows)
    log.info("sessions: downloaded %d rows", rows)


def fetch_weather(manifest: dict, refresh: bool) -> None:
    path = config.RAW_WEATHER
    if path.exists() and not refresh:
        log.info("weather: using cached %s", path.name)
        return
    params = {
        "latitude": config.SITE_LAT,
        "longitude": config.SITE_LON,
        "start_date": config.DATA_START.isoformat(),
        "end_date": config.DATA_END.isoformat(),
        "daily": ",".join(config.WEATHER_DAILY_VARS),
        "timezone": config.SITE_TZ,
    }
    payload = _get(config.WEATHER_URL, params=params).json()
    days = len(payload["daily"]["time"])
    expected = (config.DATA_END - config.DATA_START).days + 1
    if days != expected:
        raise ValueError(f"weather has {days} days, expected {expected}")
    path.write_text(json.dumps(payload, indent=1))
    url = requests.Request("GET", config.WEATHER_URL, params=params).prepare().url
    _record(manifest, "weather", path, url, days)
    log.info("weather: downloaded %d days", days)


def build_holidays(manifest: dict, refresh: bool) -> None:
    path = config.RAW_HOLIDAYS
    if path.exists() and not refresh:
        log.info("holidays: using cached %s", path.name)
        return
    years = range(config.DATA_START.year, config.DATA_END.year + 1)
    cal = holidays.US(years=years)  # federal holidays: the lab follows the federal calendar
    df = pd.DataFrame(sorted(cal.items()), columns=["holiday_date", "holiday_name"])
    df.to_csv(path, index=False)
    _record(manifest, "holidays", path, f"python holidays=={holidays.__version__} US()", len(df))
    log.info("holidays: wrote %d rows", len(df))


def run(refresh: bool = False) -> dict:
    config.RAW_DIR.mkdir(parents=True, exist_ok=True)
    manifest = _load_manifest()
    fetch_sessions(manifest, refresh)
    fetch_weather(manifest, refresh)
    build_holidays(manifest, refresh)
    config.MANIFEST.write_text(json.dumps(manifest, indent=2))
    return manifest
