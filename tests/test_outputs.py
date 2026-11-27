"""Published outputs agree with results/metrics.json."""
import json
import re

from evca import config, readme


def test_readme_numbers_match_metrics():
    assert readme.check(), "README results are stale: run `python run_all.py --only report`"


def test_every_number_on_the_website_resolves():
    html = (config.SITE_DIR / "index.html").read_text(encoding="utf-8")
    assert "/*__DATA__*/null" not in html
    m = json.loads(config.METRICS_PATH.read_text())
    missing = []
    for path in set(re.findall(r'data-m="([^"]+)"', html)):
        node = m
        for key in path.split("."):
            node = node[int(key)] if isinstance(node, list) else (node or {}).get(key)
        if node is None:
            missing.append(path)
    assert not missing, f"website references metrics that do not exist: {missing}"


def test_metrics_sections_present():
    m = json.loads(config.METRICS_PATH.read_text())
    assert {"pipeline", "data_quality", "analytics", "session_models", "causal_pricing", "forecast", "segments"} <= set(m)
