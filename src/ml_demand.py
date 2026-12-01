"""
ml_demand.py  -  STEP 8b: Demand forecasting (regression).

Question: can a model predict a product's units sold next month better than very simple baselines?

  Baselines   product average | product average x seasonal index | same as last month | same as last year
  Models      Ridge (linear), Random Forest, Gradient Boosting  x  two feature sets
  Feature sets  "calendar"       month cycle, seasonal index, trend, promotion, price, product
                "calendar+lags"  the same plus last months' units (Step 7 said these carry little signal)
  Evaluation  hyper-parameters chosen by rolling-origin CV on 2023-2025 ONLY; the final model is
              judged ONCE on 2026 (Jan-Oct). A model must beat the best baseline reliably to be adopted.
"""

import numpy as np
import pandas as pd
from sklearn.ensemble import HistGradientBoostingRegressor, RandomForestRegressor
from sklearn.linear_model import Ridge

from features import TRAIN_END
from ml_utils import SEED, bootstrap_month_diff, make_pipeline, month_folds, regression_metrics

CAL = ["month_sin", "month_cos", "seasonal_index", "time_index", "promotion_discount_rate", "wholesale_price_eur", "months_since_launch"]
LAGS = ["units_lag1", "units_lag2", "units_lag3", "units_roll_mean_3", "total_units_lag1", "promo_lag1"]
FEATURE_SETS = {"calendar": CAL, "calendar+lags": CAL + LAGS}
CATEGORICAL = ["product_id"]
GRID = {"Ridge": [{"alpha": a} for a in (1, 10, 100)],
        "Random forest": [{"max_depth": d} for d in (3, 6)],
        "Gradient boosting": [{"learning_rate": lr} for lr in (0.03, 0.1)]}


def make_model(name, params):
    if name == "Ridge":
        return Ridge(**params)
    if name == "Random forest":
        return RandomForestRegressor(n_estimators=300, min_samples_leaf=5, random_state=SEED, n_jobs=-1, **params)
    return HistGradientBoostingRegressor(max_depth=3, max_iter=100, random_state=SEED, **params)


def baseline_predictions(train, test):
    """The four naive forecasts. Product averages come from TRAINING rows only."""
    prod_mean = test["product_id"].map(train.groupby("product_id")["units_sold"].mean())
    return {"Product average": prod_mean,
            "Product average x seasonal index": prod_mean * (1 + test["seasonal_index"] / 100),
            "Same as last month": test["units_lag1"],
            "Same as last year": test["units_lag12"]}


def run_demand(F, train_end=TRAIN_END):
    d = F["demand_features"]
    d = d[d["units_lag3"].notna()].copy()                       # first 3 months have no history
    train, test = d[d["month"] <= train_end].copy(), d[d["month"] > train_end].copy()
    folds = month_folds(train)
    y_tr, y_te = train["units_sold"], test["units_sold"]

    # ---- baselines (test) and their CV score (the two that are fitted)
    base = baseline_predictions(train, test)
    rows = [{"model": n, "features": "-", "cv_mae": np.nan, "cv_mae_sd": np.nan, **regression_metrics(y_te, p)} for n, p in base.items()]
    cv_base = {}
    for name in ("Product average", "Product average x seasonal index"):
        errs = []
        for tr_i, va_i in folds:
            a, b = train.loc[tr_i], train.loc[va_i]
            errs.append(np.abs(b["units_sold"] - baseline_predictions(a, b)[name]).mean())
        cv_base[name] = (np.mean(errs), np.std(errs))
    for r in rows:
        if r["model"] in cv_base:
            r["cv_mae"], r["cv_mae_sd"] = cv_base[r["model"]]
    best_base_name = min(rows, key=lambda r: r["MAE"])["model"]
    ref_name = "Product average x seasonal index"

    # ---- models
    preds = {n: p for n, p in base.items()}
    for fs_name, feats in FEATURE_SETS.items():
        for mname, grid in GRID.items():
            scores = []
            for params in grid:
                errs = []
                for tr_i, va_i in folds:
                    a, b = train.loc[tr_i], train.loc[va_i]
                    pipe = make_pipeline(make_model(mname, params), feats, CATEGORICAL).fit(a[feats + CATEGORICAL], a["units_sold"])
                    errs.append(np.abs(b["units_sold"] - pipe.predict(b[feats + CATEGORICAL])).mean())
                scores.append((np.mean(errs), np.std(errs), params))
            cv_mae, cv_sd, best_params = min(scores, key=lambda s: s[0])
            pipe = make_pipeline(make_model(mname, best_params), feats, CATEGORICAL).fit(train[feats + CATEGORICAL], y_tr)
            pred = pipe.predict(test[feats + CATEGORICAL])
            preds[f"{mname} [{fs_name}]"] = pd.Series(pred, index=test.index)
            diff, lo, hi = bootstrap_month_diff(test["month"], np.abs(y_te - pred), np.abs(y_te - base[ref_name]))
            rows.append({"model": mname, "features": fs_name, "cv_mae": cv_mae, "cv_mae_sd": cv_sd, **regression_metrics(y_te, pred),
                         "mae_diff_vs_ref": diff, "diff_ci_low": lo, "diff_ci_high": hi, "params": str(best_params)})

    res = pd.DataFrame(rows)
    ref_mae = res.loc[res["model"] == ref_name, "MAE"].iloc[0]
    res["skill_vs_ref_pct"] = (1 - res["MAE"] / ref_mae) * 100
    res["beats_reference"] = res["diff_ci_high"] < 0                     # CI entirely below zero = reliably better
    res = res.sort_values("MAE").reset_index(drop=True)

    # ---- total demand per month (sum of the 13 products)
    out = test[["month", "product_id", "units_sold"]].copy()
    for k, v in preds.items():
        out[k] = v
    tot = out.groupby("month").sum(numeric_only=True)
    total_rows = []
    for k in preds:
        e_k, e_ref = np.abs(tot["units_sold"] - tot[k]), np.abs(tot["units_sold"] - tot[ref_name])
        diff, lo, hi = bootstrap_month_diff(tot.index, e_k, e_ref)          # 10 test months only: expect wide intervals
        total_rows.append({"model": k, "MAE": float(e_k.mean()), "MAPE_pct": float((e_k / tot["units_sold"]).mean() * 100),
                           "mae_diff_vs_ref": diff, "diff_ci_low": lo, "diff_ci_high": hi})
    total = pd.DataFrame(total_rows).sort_values("MAE").reset_index(drop=True)
    total.loc[total["model"] == ref_name, ["mae_diff_vs_ref", "diff_ci_low", "diff_ci_high"]] = np.nan

    return {"results": res, "total": total, "test_predictions": out, "reference": ref_name, "best_baseline": best_base_name,
            "n_train": len(train), "n_test": len(test), "test_mean": float(y_te.mean()), "train": train, "test": test}
