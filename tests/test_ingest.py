"""Ingestion integrity: the manifest matches the committed raw files, and an
incomplete download is rejected instead of silently loaded."""
import hashlib
import json

import pandas as pd
import pytest

from evca import config, ingest


def test_manifest_matches_raw_files():
    manifest = json.loads(config.MANIFEST.read_text())
    for key in ("sessions", "weather", "holidays"):
        entry = manifest[key]
        path = config.RAW_DIR / entry["file"]
        assert hashlib.sha256(path.read_bytes()).hexdigest() == entry["sha256"], f"{key} file changed since download"
    assert len(pd.read_parquet(config.RAW_SESSIONS)) == manifest["sessions"]["rows"]


def test_incomplete_export_is_rejected(tmp_path, monkeypatch):
    small = tmp_path / "small.parquet"
    pd.DataFrame({"a": [1, 2]}).to_parquet(small)

    class Resp:
        def __init__(self, payload=None, content=b""):
            self._p, self.content = payload, content

        def json(self):
            return self._p

    def fake_get(url, **_):
        return Resp({"total_count": 999}) if "records" in url else Resp(content=small.read_bytes())

    monkeypatch.setattr(ingest, "_get", fake_get)
    monkeypatch.setattr(config, "RAW_SESSIONS", tmp_path / "sessions.parquet")
    with pytest.raises(ValueError, match="2 rows, API reports 999"):
        ingest.fetch_sessions({}, refresh=True)
    assert not (tmp_path / "sessions.parquet").exists()
