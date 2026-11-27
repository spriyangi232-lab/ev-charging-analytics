"""Predictive models for smart charging, scored at the moment a driver submits
a charging request.

A smart-charging scheduler needs two numbers per car: how much energy it will
take and how long it will stay. Drivers already type both into the app
(kWh requested, expected departure), so those entries are the baseline every
model has to beat.

  A. Energy model     - kWh the car will actually take     (all eras)
  B. Stay model       - hours until the car is unplugged    (paid eras only;
                        plug-out time is not recorded before)
  C. Idle-risk model  - will the car sit idle > 2 h after it is full?
                        (classification, for a "move your car" nudge)

Validation is strictly chronological: train on earlier sessions, test on later
ones. Random splits would leak each driver's future habits into training.
"""
from __future__ import annotations

import lightgbm as lgb
import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402
import shap  # noqa: E402
from sklearn.metrics import average_precision_score, mean_absolute_error, mean_squared_error, r2_score, roc_auc_score  # noqa: E402

from evca import config, metrics  # noqa: E402
from evca.ds.features import ENERGY_FEATURES, STAY_FEATURES, build_session_frame  # noqa: E402

LGB_PARAMS = dict(n_estimators=600, learning_rate=0.03, num_leaves=31, min_child_samples=40,
                  subsample=0.8, subsample_freq=1, colsample_bytree=0.8, reg_lambda=1.0,
                  random_state=config.RANDOM_SEED, verbose=-1)

ENERGY_TEST_START = pd.Timestamp("2019-09-01")  # test = Sep 2019 - mid Mar 2020 (paid, pre-COVID)
COVID_START = pd.Timestamp(config.COVID_START)


def _reg_metrics(y, p) -> dict:
    return {"mae": mean_absolute_error(y, p), "rmse": float(np.sqrt(mean_squared_error(y, p))),
            "r2": r2_score(y, p)}


def _fit_with_early_stopping(model, X, y):
    """Hold out the latest 15% of the training period for early stopping."""
    cut = int(len(X) * 0.85)
    model.set_params(n_estimators=2000)
    model.fit(X.iloc[:cut], y.iloc[:cut], eval_set=[(X.iloc[cut:], y.iloc[cut:])],
              callbacks=[lgb.early_stopping(100, verbose=False)])
    best = model.best_iteration_ or 600
    model.set_params(n_estimators=best)
    model.fit(X, y)
    return model


def _shap_summary(model, X: pd.DataFrame, name: str, top: int = 10) -> list[dict]:
    sample = X.sample(min(3000, len(X)), random_state=config.RANDOM_SEED)
    vals = shap.TreeExplainer(model).shap_values(sample)
    if isinstance(vals, list):  # older shap returns [neg, pos] for classifiers
        vals = vals[1]
    imp = pd.Series(np.abs(vals).mean(axis=0), index=X.columns).sort_values(ascending=False)
    fig, ax = plt.subplots(figsize=(7, 4))
    imp.head(top)[::-1].plot.barh(ax=ax, color="#2a6f97")
    ax.set_xlabel("mean |SHAP value|")
    ax.set_title(f"What drives the {name} prediction")
    fig.tight_layout()
    config.FIGURES_DIR.mkdir(parents=True, exist_ok=True)
    fig.savefig(config.FIGURES_DIR / f"shap_{name.replace(' ', '_')}.png", dpi=130)
    plt.close(fig)
    return [{"feature": k, "mean_abs_shap": v} for k, v in imp.head(top).items()]


def energy_model(df: pd.DataFrame) -> dict:
    d = df[df["kwh_requested"].notna()].copy()
    train = d[d["requested_at"] < ENERGY_TEST_START]
    test = d[(d["requested_at"] >= ENERGY_TEST_START) & (d["requested_at"] < COVID_START)]
    shift = d[d["requested_at"] >= COVID_START]

    model = _fit_with_early_stopping(lgb.LGBMRegressor(**LGB_PARAMS), train[ENERGY_FEATURES],
                                     train["energy_kwh"])

    def evaluate(part: pd.DataFrame) -> dict:
        y = part["energy_kwh"]
        hist = part["hist_energy_mean"].fillna(train["energy_kwh"].median())
        return {
            "rows": len(part),
            "baseline_driver_request": _reg_metrics(y, part["kwh_requested"]),
            "baseline_driver_history_mean": _reg_metrics(y, hist),
            "lightgbm": _reg_metrics(y, model.predict(part[ENERGY_FEATURES])),
        }

    res_test, res_shift = evaluate(test), evaluate(shift)
    best_base = min(res_test["baseline_driver_request"]["mae"], res_test["baseline_driver_history_mean"]["mae"])
    return {
        "target": "energy_kwh delivered",
        "train_rows": len(train),
        "train_period": [str(train["requested_at"].min().date()), str(train["requested_at"].max().date())],
        "test_period": [str(test["requested_at"].min().date()), str(test["requested_at"].max().date())],
        "test": res_test,
        "covid_shift_test": res_shift,
        "mae_reduction_vs_driver_request": 1 - res_test["lightgbm"]["mae"] / res_test["baseline_driver_request"]["mae"],
        "mae_reduction_vs_best_baseline": 1 - res_test["lightgbm"]["mae"] / best_base,
        "best_iteration": int(model.n_estimators),
        "shap_top_features": _shap_summary(model, test[ENERGY_FEATURES], "energy model"),
    }


def _paid_split(df: pd.DataFrame):
    d = df[df["plug_hours"].notna() & (df["plug_hours"] > 0) & (df["plug_hours"] <= 16)].copy()
    d = d.sort_values("requested_at")
    cut = d["requested_at"].quantile(0.75)
    return d, d[d["requested_at"] < cut], d[d["requested_at"] >= cut], cut


def stay_model(df: pd.DataFrame) -> dict:
    d, train, test, cut = _paid_split(df)
    model = _fit_with_early_stopping(lgb.LGBMRegressor(**LGB_PARAMS), train[STAY_FEATURES],
                                     train["plug_hours"])
    y = test["plug_hours"]
    driver_says = test["expected_stay_hours"].clip(lower=0)
    hist = test["hist_plug_hours_mean"].fillna(train["plug_hours"].median())
    pred = model.predict(test[STAY_FEATURES])
    out = {
        "target": "plug_hours (time until unplug)",
        "train_rows": len(train), "test_rows": len(test),
        "split_date": str(pd.Timestamp(cut).date()),
        "baseline_driver_expected_departure": _reg_metrics(y, driver_says),
        "baseline_driver_history_mean": _reg_metrics(y, hist),
        "lightgbm": _reg_metrics(y, pred),
        "share_within_1h": {"driver_expected_departure": float((abs(driver_says - y) <= 1).mean()),
                            "lightgbm": float((abs(pred - y) <= 1).mean())},
        "best_iteration": int(model.n_estimators),
        "shap_top_features": _shap_summary(model, test[STAY_FEATURES], "stay model"),
    }
    out["mae_reduction_vs_driver_estimate"] = 1 - out["lightgbm"]["mae"] / out["baseline_driver_expected_departure"]["mae"]
    return out


def idle_risk_model(df: pd.DataFrame) -> dict:
    d, train, test, cut = _paid_split(df)
    train, test = train[train["idle_hours"].notna()], test[test["idle_hours"].notna()]
    ytr, yte = (train["idle_hours"] > 2).astype(int), (test["idle_hours"] > 2).astype(int)
    clf = _fit_with_early_stopping(lgb.LGBMClassifier(**LGB_PARAMS), train[STAY_FEATURES], ytr)
    p = clf.predict_proba(test[STAY_FEATURES])[:, 1]
    # Simple rule baseline: flag if the driver says they'll stay > 6 h.
    rule = (test["expected_stay_hours"] > 6).astype(int)
    top = np.argsort(-p)[: int(len(p) * 0.2)]
    return {
        "target": "idle_hours > 2 after charging finished",
        "positive_rate_test": float(yte.mean()),
        "roc_auc": roc_auc_score(yte, p),
        "average_precision": average_precision_score(yte, p),
        "baseline_rule_expected_stay_gt_6h": {
            "roc_auc": roc_auc_score(yte, test["expected_stay_hours"]),
            "precision": float(yte[rule == 1].mean()), "recall": float(rule[yte == 1].mean()),
        },
        "precision_top20pct": float(yte.iloc[top].mean()),
        "recall_top20pct": float(yte.iloc[top].sum() / yte.sum()),
        "shap_top_features": _shap_summary(clf, test[STAY_FEATURES], "idle risk model"),
    }


def run() -> dict:
    df = build_session_frame()
    section = {"energy": energy_model(df), "stay": stay_model(df), "idle_risk": idle_risk_model(df)}
    metrics.save_section("session_models", section)
    return {k: round(v.get("mae_reduction_vs_driver_request", v.get("mae_reduction_vs_driver_estimate",
                                                                     v.get("roc_auc", 0))), 3)
            for k, v in section.items()}
