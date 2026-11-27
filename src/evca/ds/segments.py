"""Driver personas: cluster drivers by how they charge.

Pre-COVID drivers with at least 20 sessions. Behaviour features are
standardised and clustered with k-means; k is chosen by silhouette score
within 3-6 (a range a facilities team can act on). Each cluster gets a
readable label generated from its most distinctive features (z-scores), so the
labels stay correct if the data or k changes.
"""
from __future__ import annotations

import numpy as np
import pandas as pd
from sklearn.cluster import KMeans
from sklearn.metrics import silhouette_score
from sklearn.preprocessing import StandardScaler

from evca import config, metrics

DRIVER_SQL = """
select f.driver_id,
       any_value(f.powertrain)                                      as powertrain,
       count(*)                                                     as sessions,
       count(*) / greatest(count(distinct date_trunc('week', f.session_date)), 1) as sessions_per_active_week,
       avg(f.energy_kwh)                                            as avg_kwh,
       avg(extract(hour from f.requested_at) + extract(minute from f.requested_at) / 60) as avg_arrival_hour,
       stddev(extract(hour from f.requested_at) + extract(minute from f.requested_at) / 60) as arrival_hour_std,
       avg(f.expected_stay_hours)                                   as avg_expected_stay_h,
       median(f.kwh_requested / nullif(f.energy_kwh, 0))            as request_ratio,
       avg((f.energy_kwh < 5)::int)                                 as share_small_topups,
       count(distinct f.station_id) / count(*)::double              as station_variety
from marts.fct_charging_sessions f
where f.session_date < date '{covid}'
group by f.driver_id
having count(*) >= 20
"""

FEATURES = {
    "sessions_per_active_week": ("frequent", "occasional"),
    "avg_kwh": ("high-energy", "low-energy"),
    "avg_arrival_hour": ("late-arriving", "early-arriving"),
    "arrival_hour_std": ("irregular", "routine"),
    "avg_expected_stay_h": ("long-stay", "short-stay"),
    "request_ratio": ("over-requesting", "accurate-requesting"),
    "share_small_topups": ("top-up", "full-charge"),
}


def label(z: pd.Series) -> str:
    top = z.abs().sort_values(ascending=False).index[:2]
    return ", ".join(FEATURES[f][0] if z[f] > 0 else FEATURES[f][1] for f in top)


def run() -> dict:
    con = metrics.connect()
    try:
        d = con.execute(DRIVER_SQL.format(covid=config.COVID_START)).df()
    finally:
        con.close()
    feats = list(FEATURES)
    d[feats] = d[feats].fillna(d[feats].median())
    # clip extreme values so a few unusual drivers do not form their own cluster
    X = StandardScaler().fit_transform(d[feats].clip(d[feats].quantile(0.02), d[feats].quantile(0.98), axis=1))

    sil = {}
    for k in range(3, 7):
        km = KMeans(n_clusters=k, n_init=20, random_state=config.RANDOM_SEED).fit(X)
        sil[k] = silhouette_score(X, km.labels_)
    k = max(sil, key=sil.get)
    km = KMeans(n_clusters=k, n_init=20, random_state=config.RANDOM_SEED).fit(X)
    d["segment"] = km.labels_

    centres = pd.DataFrame(km.cluster_centers_, columns=feats)
    profiles = []
    for c in range(k):
        g = d[d["segment"] == c]
        profiles.append({
            "segment": c,
            "label": label(centres.loc[c]),
            "drivers": len(g),
            "share_of_drivers": len(g) / len(d),
            "share_of_energy": float((g["avg_kwh"] * g["sessions"]).sum() / (d["avg_kwh"] * d["sessions"]).sum()),
            "share_bev": float((g["powertrain"] == "BEV").mean()),
            **{f: float(g[f].mean()) for f in feats},
        })
    profiles.sort(key=lambda p: -p["drivers"])
    d[["driver_id", "segment"]].to_csv(config.RESULTS_DIR / "driver_segments.csv", index=False)
    section = {"drivers_clustered": len(d), "k": k, "silhouette_by_k": sil,
               "silhouette": sil[k], "features": feats, "segments": profiles}
    metrics.save_section("segments", section)
    return {"k": k, "silhouette": round(float(np.round(sil[k], 3)), 3)}
