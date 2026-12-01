"""
test_ml.py  -  STEP 8f: Checks that protect the modelling from silent mistakes.

Run from the project folder:   python src/test_ml.py

Typical ML bugs are silent: the code runs and the scores look fine, but the model has peeked at the future,
the split overlaps, or a metric is computed wrongly. These checks catch exactly those.
"""

import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).parent))
from cleaning import clean_all  # noqa: E402
from features import TRAIN_END, build_all  # noqa: E402
from load_data import load_data_tables  # noqa: E402
from ml_customers import run_customers  # noqa: E402
from ml_demand import FEATURE_SETS, make_model, run_demand  # noqa: E402
from ml_qc import CAT, ENG_ROUNDED, make_model as make_qc_model, qc_dataset, specification_rule  # noqa: E402
from ml_utils import bootstrap_auc_ci, bootstrap_month_diff, classification_metrics, make_pipeline, month_folds, regression_metrics  # noqa: E402

RESULTS = []


def check(label, condition):
    RESULTS.append(bool(condition))
    print(f"  [{'OK  ' if condition else 'FAIL'}] {label}")


def main():
    clean, *_ = clean_all(load_data_tables())
    F = build_all(clean)

    print("1. Metrics are computed correctly (toy examples with known answers)")
    m = regression_metrics([100, 200, 300], [110, 190, 330])
    check("MAE of errors 10, 10, 30 is 16.67", np.isclose(m["MAE"], 50 / 3))
    check("RMSE of errors 10, 10, 30 is 19.15", np.isclose(m["RMSE"], np.sqrt((100 + 100 + 900) / 3)))
    check("a perfect forecast has R2 = 1", np.isclose(regression_metrics([1, 2, 3], [1, 2, 3])["R2"], 1.0))
    c = classification_metrics([1, 1, 0, 0], [1, 0, 0, 0], [0.9, 0.4, 0.2, 0.1])
    check("precision 1.0, recall 0.5, accuracy 0.75 for one missed positive", np.isclose(c["precision"], 1) and np.isclose(c["recall"], 0.5) and np.isclose(c["accuracy"], 0.75))
    check("AUC is 1.0 when every positive scores above every negative", np.isclose(c["roc_auc"], 1.0))
    check("AUC is 0.5 for a constant score (guessing)", np.isclose(classification_metrics([1, 0, 1, 0], [0, 0, 0, 0], [0.3] * 4)["roc_auc"], 0.5))

    print("\n2. The split is honest")
    d = F["demand_features"]
    d = d[d["units_lag3"].notna()]
    train, test = d[d["month"] <= TRAIN_END], d[d["month"] > TRAIN_END]
    check("every training month is earlier than every test month", train["month"].max() < test["month"].min())
    check("no row appears in both train and test", len(set(train.index) & set(test.index)) == 0)
    folds = month_folds(train)
    check("every validation fold lies AFTER its training months", all(train.loc[a, "month"].max() < train.loc[b, "month"].min() for a, b in folds))
    check("training windows grow from fold to fold (expanding window)", all(len(folds[i][0]) < len(folds[i + 1][0]) for i in range(len(folds) - 1)))

    print("\n3. No peeking at the future")
    tampered = {k: v.copy() for k, v in F.items()}
    td = tampered["demand_features"]
    td.loc[td["month"] > TRAIN_END, "units_sold"] = 10_000_000
    R1, R2 = run_demand(F), run_demand(tampered)
    check("changing 2026 actuals does not change the 2026 baseline forecasts (product averages use training rows only)",
          np.allclose(R1["test_predictions"]["Product average"], R2["test_predictions"]["Product average"]))
    check("changing 2026 actuals does not change a trained model's 2026 forecasts",
          np.allclose(R1["test_predictions"]["Ridge [calendar]"], R2["test_predictions"]["Ridge [calendar]"]))
    feats = FEATURE_SETS["calendar"] + ["product_id"]
    pipe = make_pipeline(make_model("Ridge", {"alpha": 10}), FEATURE_SETS["calendar"], ["product_id"]).fit(train[feats], train["units_sold"])
    scaler = pipe.named_steps["prep"].named_transformers_["num"].named_steps["scale"]
    check("the scaler's means equal the TRAINING means (not the test means)", np.allclose(scaler.mean_, train[FEATURE_SETS["calendar"]].mean().values))
    leaky = np.abs(test["units_sold"] - test["product_id"].map(d.groupby("product_id")["units_sold"].mean())).mean()    # mean taken over ALL data
    clean_bl = np.abs(test["units_sold"] - R1["test_predictions"]["Product average"]).mean()
    check("a baseline built from ALL data would score differently, so the check above can really fail", not np.isclose(leaky, clean_bl))

    print("\n4. The models behave sensibly")
    check("same settings give the same results twice (reproducible)", np.allclose(R1["results"]["MAE"].values, run_demand(F)["results"]["MAE"].values))
    newrow = test.iloc[[0]].copy()
    newrow["product_id"] = "NEW_PRODUCT"
    check("a product never seen in training does not crash the pipeline", np.isfinite(pipe.predict(newrow[feats])).all())
    check("all demand forecasts are finite numbers", np.isfinite(R1["test_predictions"].drop(columns=["month", "product_id"]).fillna(0).values).all())

    q = qc_dataset(F, clean)
    check("the specification rule reproduces the Step 7 accuracy (99.35%)", np.isclose((specification_rule(q) == q["y"]).mean(), 0.9935, atol=0.0005))
    qtr = q[q["production_date"] <= TRAIN_END]
    qpipe = make_pipeline(make_qc_model("Decision tree (depth 3)"), ENG_ROUNDED, CAT).fit(qtr[ENG_ROUNDED + CAT], qtr["y"])
    check("a decision tree on the engineered features reaches at least 95% accuracy on the 2026 test batches",
          (qpipe.predict(q.loc[q["production_date"] > TRAIN_END, ENG_ROUNDED + CAT]) == q.loc[q["production_date"] > TRAIN_END, "y"]).mean() >= 0.95)
    y_toy = [1, 0, 1, 0, 1, 0, 1, 0, 1, 0]
    p_toy = [0.9, 0.2, 0.8, 0.4, 0.7, 0.3, 0.6, 0.5, 0.55, 0.45]
    lo, hi = bootstrap_auc_ci(y_toy, p_toy, n_boot=300)
    observed = classification_metrics(y_toy, [int(v >= 0.5) for v in p_toy], p_toy)["roc_auc"]
    check("the bootstrap AUC interval contains the observed AUC", lo <= observed <= hi)
    diff, lo, hi = bootstrap_month_diff(np.repeat(np.arange(8), 3), np.full(24, 90.0), np.full(24, 100.0), n_boot=300)
    check("a model that is always 10 units better gives a month-bootstrap interval entirely below zero", hi < 0 and np.isclose(diff, -10))

    print("\n5. Customer clusters")
    C = run_customers(F, n_boot=8, n_null=5)
    check("every customer with orders gets exactly one cluster", len(C["labels"]) == C["n"] and set(C["labels"]) == set(range(C["k"])))
    check("at least 3 groups are used (minimum for a useful segmentation)", C["k"] >= 3)
    check("stability (adjusted Rand index) stays between -1 and 1", C["scores"]["stability_ari"].between(-1, 1).all())
    check("segment shares add up to 100%", abs(C["profile"]["share_pct"].sum() - 100) <= 3)

    ok = all(RESULTS)
    print("\nALL ML TESTS PASSED" if ok else "\nSOME ML TESTS FAILED")
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
