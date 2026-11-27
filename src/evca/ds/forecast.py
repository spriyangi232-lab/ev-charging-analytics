"""Day-ahead-to-week-ahead forecast of site energy demand (kWh per day).

Use case: the facility buys electricity and plans charger capacity; a 7-day
forecast lets it schedule load and staff. All features are available at least
7 days in advance (calendar, holidays, lags of 7+ days). Weather uses the
observed value as a stand-in for a weather forecast (stated as a limitation).

Period: pre-COVID only (Nov 2016 - 15 Mar 2020). COVID cut demand by ~80%
overnight, a structural break no history-based model can anticipate; it is
reported separately instead of being silently mixed into the error.

Validation: rolling-origin backtest with 6 folds of 28 days each over the last
~6 months; each fold trains on everything before it. Models:
  * seasonal naive   - same weekday last week
  * weekday mean     - mean of the same weekday over the previous 4 weeks
  * ridge            - linear model on the same features as LightGBM
  * lightgbm         - gradient boosting on calendar + lag + weather features
Metric: WAPE = sum|error| / sum(actual), computed on workdays (weekend demand
is ~1 session/day and would make percentage errors meaningless).
"""
from __future__ import annotations

import lightgbm as lgb
import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402
from sklearn.linear_model import Ridge  # noqa: E402
from sklearn.pipeline import make_pipeline  # noqa: E402
from sklearn.preprocessing import StandardScaler  # noqa: E402

from evca import config, metrics  # noqa: E402

FOLDS, FOLD_DAYS = 6, 28
FEATURES = ["iso_dow", "month", "is_workday", "is_holiday", "is_paid", "trend", "lag7", "lag14",
            "lag21", "lag28", "same_dow_mean4", "roll28_mean_lag7", "temp_mean_c", "snowfall_cm",
            "precipitation_mm", "day_before_holiday", "day_after_holiday"]


def load_daily() -> pd.DataFrame:
    con = metrics.connect()
    try:
        d = con.execute("select * from marts.agg_daily_site order by date_day").df()
    finally:
        con.close()
    d["date_day"] = pd.to_datetime(d["date_day"])
    return d


def make_features(d: pd.DataFrame) -> pd.DataFrame:
    d = d.copy()
    y = d["energy_kwh"]
    for k in (7, 14, 21, 28):
        d[f"lag{k}"] = y.shift(k)
    d["same_dow_mean4"] = d[["lag7", "lag14", "lag21", "lag28"]].mean(axis=1)
    d["roll28_mean_lag7"] = y.shift(7).rolling(28).mean()
    d["trend"] = (d["date_day"] - d["date_day"].min()).dt.days
    d["is_paid"] = (d["era"] != "free").astype(int)
    d["is_workday"] = d["is_workday"].astype(int)
    d["is_holiday"] = d["is_holiday"].astype(int)
    d["day_before_holiday"] = d["is_holiday"].shift(-1).fillna(0).astype(int)
    d["day_after_holiday"] = d["is_holiday"].shift(1).fillna(0).astype(int)
    return d


def wape(y, p) -> float:
    return float(np.abs(y - p).sum() / np.abs(y).sum())


def backtest(d: pd.DataFrame) -> tuple[dict, pd.DataFrame]:
    pre = d[d["date_day"] < pd.Timestamp(config.COVID_START)].dropna(subset=FEATURES[6:12]).reset_index(drop=True)
    end = len(pre)
    preds = []
    for f in range(FOLDS):
        test_start = end - (FOLDS - f) * FOLD_DAYS
        train, test = pre.iloc[:test_start], pre.iloc[test_start:test_start + FOLD_DAYS]
        gbm = lgb.LGBMRegressor(n_estimators=400, learning_rate=0.03, num_leaves=15, min_child_samples=10,
                                random_state=config.RANDOM_SEED, verbose=-1)
        gbm.fit(train[FEATURES], train["energy_kwh"])
        ridge = make_pipeline(StandardScaler(), Ridge(alpha=1.0)).fit(train[FEATURES], train["energy_kwh"])
        preds.append(pd.DataFrame({
            "date_day": test["date_day"].values, "fold": f, "actual": test["energy_kwh"].values,
            "is_workday": test["is_workday"].values,
            "seasonal_naive": test["lag7"].values,
            "weekday_mean": test["same_dow_mean4"].values,
            "ridge": ridge.predict(test[FEATURES]).clip(0),
            "lightgbm": gbm.predict(test[FEATURES]).clip(0),
        }))
    p = pd.concat(preds, ignore_index=True)
    models = ["seasonal_naive", "weekday_mean", "ridge", "lightgbm"]
    wd = p[p["is_workday"] == 1]
    scores = {m: {"wape_workdays": wape(wd["actual"], wd[m]),
                  "mae_kwh_workdays": float(np.abs(wd["actual"] - wd[m]).mean()),
                  "wape_by_fold": [wape(g["actual"], g[m]) for _, g in wd.groupby("fold")]}
              for m in models}
    return scores, p


def covid_break(d: pd.DataFrame) -> dict:
    """What a pre-COVID model would have predicted for the first COVID month."""
    pre = d[d["date_day"] < pd.Timestamp(config.COVID_START)].dropna(subset=FEATURES[6:12])
    post = d[(d["date_day"] >= pd.Timestamp(config.COVID_START)) &
             (d["date_day"] < pd.Timestamp(config.COVID_START) + pd.Timedelta(days=28))]
    gbm = lgb.LGBMRegressor(n_estimators=400, learning_rate=0.03, num_leaves=15, min_child_samples=10,
                            random_state=config.RANDOM_SEED, verbose=-1).fit(pre[FEATURES], pre["energy_kwh"])
    wd = post[post["is_workday"] == 1]
    p = gbm.predict(wd[FEATURES]).clip(0)
    return {"wape_first_28_days": wape(wd["actual"] if "actual" in wd else wd["energy_kwh"], p),
            "actual_mean_kwh": float(wd["energy_kwh"].mean()), "predicted_mean_kwh": float(p.mean())}


def plot(p: pd.DataFrame, best: str) -> None:
    fig, ax = plt.subplots(figsize=(10, 3.6))
    ax.plot(p["date_day"], p["actual"], color="#222", lw=1.4, label="actual")
    ax.plot(p["date_day"], p[best], color="#2a6f97", lw=1.4, label=f"{best} forecast")
    ax.plot(p["date_day"], p["seasonal_naive"], color="#bbb", lw=1, ls="--", label="seasonal naive")
    ax.set_ylabel("kWh per day")
    ax.set_title("Rolling-origin backtest: daily site energy (6 x 28-day folds)")
    ax.legend(frameon=False, ncol=3, loc="upper left")
    ax.spines[["top", "right"]].set_visible(False)
    fig.tight_layout()
    config.FIGURES_DIR.mkdir(parents=True, exist_ok=True)
    fig.savefig(config.FIGURES_DIR / "forecast_backtest.png", dpi=130)
    plt.close(fig)


def run() -> dict:
    d = make_features(load_daily())
    scores, p = backtest(d)
    best = min(scores, key=lambda m: scores[m]["wape_workdays"])
    plot(p, best)
    p.to_csv(config.RESULTS_DIR / "forecast_backtest.csv", index=False)
    section = {
        "target": "site energy kWh per day",
        "folds": FOLDS, "fold_days": FOLD_DAYS,
        "backtest_period": [str(p["date_day"].min().date()), str(p["date_day"].max().date())],
        "scores": scores,
        "best_model": best,
        "wape_improvement_vs_seasonal_naive": 1 - scores[best]["wape_workdays"] / scores["seasonal_naive"]["wape_workdays"],
        "covid_structural_break": covid_break(d),
    }
    metrics.save_section("forecast", section)
    return {"best": best, "wape": round(scores[best]["wape_workdays"], 3)}
