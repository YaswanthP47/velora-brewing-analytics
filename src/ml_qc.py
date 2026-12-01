"""
ml_qc.py  -  STEP 8c: Quality-control classification (Review vs Pass).

Two DIFFERENT questions (Step 7 showed they behave very differently):

  Problem A - "after the lab test": classify Review from the lab measurements.
      Review is a specification check, so the real question is: can a model FIND that rule?
      We compare feature sets:  RAW (columns as measured)
                                ENGINEERED (+ distance features: ABV gap from declared ABV, pH distance from mid-range)
                                ENGINEERED, GAP ROUNDED (same, gap rounded to 2 decimals like the lab reports it)
      and a hand-written rule (the specification) as the "answer key".

  Problem B - "before the lab test": predict Review from information known BEFORE testing (an early warning).
"""

import numpy as np
import pandas as pd
from sklearn.dummy import DummyClassifier
from sklearn.ensemble import HistGradientBoostingClassifier, RandomForestClassifier
from sklearn.inspection import permutation_importance
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import confusion_matrix
from sklearn.model_selection import RepeatedStratifiedKFold, cross_validate
from sklearn.tree import DecisionTreeClassifier

from features import TRAIN_END
from ml_utils import SEED, bootstrap_auc_ci, classification_metrics, make_pipeline

CAT = ["product_name", "production_line"]
RAW = ["temperature_c", "ph_value", "specific_gravity", "measured_abv_percent", "declared_abv", "colour_ebc", "defect_units",
       "planned_volume_litre", "yield_rate", "shift_count"]
ENG = RAW + ["abs_abv_deviation", "ph_dist"]
ENG_ROUNDED = RAW + ["abv_gap_rounded", "ph_dist"]
BEFORE = ["planned_volume_litre", "yield_rate", "loss_pct", "cost_per_litre", "shift_count", "month_no", "days_since_prev_batch_line",
          "prev_batch_review_line", "review_rate_prev10_line", "prev_yield_line", "yield_roll5_prev_line"]
PROBLEMS = [("A: after the test", "RAW", RAW), ("A: after the test", "ENGINEERED", ENG),
            ("A: after the test", "ENGINEERED, gap rounded", ENG_ROUNDED), ("B: before the test", "PRE-TEST", BEFORE)]
COMPLEXITY = ["Majority class", "Logistic regression", "Decision tree (depth 3)", "Random forest", "Gradient boosting"]


def make_model(name):
    return {"Majority class": lambda: DummyClassifier(strategy="prior"),
            "Logistic regression": lambda: LogisticRegression(max_iter=3000),
            "Decision tree (depth 3)": lambda: DecisionTreeClassifier(max_depth=3, random_state=SEED),
            "Random forest": lambda: RandomForestClassifier(n_estimators=300, random_state=SEED, n_jobs=-1),
            "Gradient boosting": lambda: HistGradientBoostingClassifier(max_depth=3, random_state=SEED)}[name]()


def qc_dataset(F, clean):
    q = F["qc_features"].copy()
    q["declared_abv"] = q["product_name"].map(clean["Product_Master"].set_index("product_name")["abv_percent"])
    q["ph_dist"] = (q["ph_value"] - 4.55).abs()                         # distance from the middle of the observed pH range
    q["abv_gap_rounded"] = q["abs_abv_deviation"].round(2)
    q["y"] = q["is_review"].astype(int)
    return q


def specification_rule(q):
    """The hand-written rule found in Step 7 (NOT learned): Review if ABV gap > 0.30 or pH outside 4.1-5.0."""
    return ((q["abv_gap_rounded"] > 0.30) | (q["ph_value"] < 4.1) | (q["ph_value"] > 5.0)).astype(int)


def run_qc(F, clean, n_repeats=3):
    q = qc_dataset(F, clean)
    train, test = q[q["production_date"] <= TRAIN_END], q[q["production_date"] > TRAIN_END]
    cv = RepeatedStratifiedKFold(n_splits=5, n_repeats=n_repeats, random_state=SEED)
    rows, fitted = [], {}
    scoring = ["roc_auc", "accuracy", "f1"]
    for problem, fs_name, feats in PROBLEMS:
        for mname in COMPLEXITY:
            pipe = make_pipeline(make_model(mname), feats, CAT)
            sc = cross_validate(pipe, q[feats + CAT], q["y"], cv=cv, scoring=scoring)
            pipe.fit(train[feats + CAT], train["y"])
            proba = pipe.predict_proba(test[feats + CAT])[:, 1]
            m = classification_metrics(test["y"], (proba >= 0.5).astype(int), proba)
            lo, hi = bootstrap_auc_ci(test["y"], proba)
            rows.append({"problem": problem, "features": fs_name, "model": mname,
                         "cv_auc": sc["test_roc_auc"].mean(), "cv_auc_sd": sc["test_roc_auc"].std(),
                         "cv_accuracy": sc["test_accuracy"].mean(), "cv_f1": sc["test_f1"].mean(),
                         **{f"test_{k}": v for k, v in m.items()}, "test_auc_low": lo, "test_auc_high": hi,
                         "complexity": COMPLEXITY.index(mname)})
            fitted[(fs_name, mname)] = pipe
    res = pd.DataFrame(rows)

    # the hand-written rule on the same rows (not learned, so no cross-validation)
    rule = specification_rule(test)
    rule_all = specification_rule(q)
    rule_row = {"accuracy_test": float((rule == test["y"]).mean()), "accuracy_all": float((rule_all == q["y"]).mean()),
                "recall_test": float(((rule == 1) & (test["y"] == 1)).sum() / max(test["y"].sum(), 1)),
                "false_alarms_all": int(((rule_all == 1) & (q["y"] == 0)).sum()), "missed_all": int(((rule_all == 0) & (q["y"] == 1)).sum())}

    # best learned model per problem/feature set (by cross-validated AUC), with importance and confusion matrix
    best = {}
    for (problem, fs_name, feats) in PROBLEMS:
        sub = res[(res["features"] == fs_name) & (res["model"] != "Majority class")]
        bm = sub.sort_values(["cv_auc", "complexity"], ascending=[False, True]).iloc[0]["model"]
        pipe = fitted[(fs_name, bm)]
        imp = permutation_importance(pipe, test[feats + CAT], test["y"], scoring="roc_auc", n_repeats=20, random_state=SEED)
        imp_df = pd.DataFrame({"feature": feats + CAT, "importance": imp.importances_mean, "sd": imp.importances_std}).sort_values("importance", ascending=False)
        pred = pipe.predict(test[feats + CAT])
        best[fs_name] = {"model": bm, "importance": imp_df, "confusion": confusion_matrix(test["y"], pred),
                         "proba": pipe.predict_proba(test[feats + CAT])[:, 1]}

    # batches whose ABV gap is exactly 0.30 (after rounding): is their status decided by floating-point noise?
    edge = q[(q["abv_gap_rounded"] == 0.30) & q["ph_value"].between(4.1, 5.0)]
    boundary = {"n": len(edge), "noise_decides": int(((edge["abs_abv_deviation"] > 0.30) == edge["is_review"]).sum()),
                "review": int(edge["is_review"].sum())}
    return {"results": res, "rule": rule_row, "best": best, "boundary": boundary, "train": train, "test": test, "data": q,
            "n_train": len(train), "n_test": len(test), "base_rate_train": float(train["y"].mean()), "base_rate_test": float(test["y"].mean())}
