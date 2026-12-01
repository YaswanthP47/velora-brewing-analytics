"""
ml_utils.py  -  STEP 8a: Shared helpers for model building and evaluation (scikit-learn).

Plain-English guide
  baseline        a very simple prediction any model must beat (otherwise the model adds nothing)
  train / test    fit on the PAST (2023-2025), judge on the FUTURE (2026). Never judge on training rows.
  cross-validation (CV)  repeat train/validate several times, to see how stable a score is
  MAE / RMSE      average size of the forecast error (RMSE punishes big misses more); R2 = share of variation explained
  precision / recall / F1 / ROC-AUC   classification scores (AUC 0.5 = guessing, 1.0 = perfect)
"""

import warnings

import numpy as np
import pandas as pd
from sklearn.compose import ColumnTransformer
from sklearn.impute import SimpleImputer
from sklearn.metrics import (accuracy_score, average_precision_score, f1_score, mean_absolute_error,
                             mean_squared_error, precision_score, r2_score, recall_score, roc_auc_score)
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import OneHotEncoder, StandardScaler

warnings.filterwarnings("ignore", category=UserWarning)
SEED = 42


def make_preprocessor(numeric, categorical):
    """Numbers: median fill + scale. Words: most-common fill + one-hot. Fitted on TRAINING rows only (inside the pipeline)."""
    num = Pipeline([("impute", SimpleImputer(strategy="median")), ("scale", StandardScaler())])
    cat = Pipeline([("impute", SimpleImputer(strategy="most_frequent")),
                    ("onehot", OneHotEncoder(handle_unknown="ignore", sparse_output=False))])
    parts = [("num", num, list(numeric))]
    if categorical:
        parts.append(("cat", cat, list(categorical)))
    return ColumnTransformer(parts)


def make_pipeline(model, numeric, categorical):
    return Pipeline([("prep", make_preprocessor(numeric, categorical)), ("model", model)])


# ------------------------------------------------------------------ metrics
def regression_metrics(y, pred):
    y, pred = np.asarray(y, float), np.asarray(pred, float)
    return {"MAE": mean_absolute_error(y, pred), "RMSE": float(np.sqrt(mean_squared_error(y, pred))),
            "R2": r2_score(y, pred), "MAPE_pct": float(np.mean(np.abs(y - pred) / y) * 100)}


def classification_metrics(y, pred, proba):
    return {"accuracy": accuracy_score(y, pred), "precision": precision_score(y, pred, zero_division=0),
            "recall": recall_score(y, pred, zero_division=0), "f1": f1_score(y, pred, zero_division=0),
            "roc_auc": roc_auc_score(y, proba), "pr_auc": average_precision_score(y, proba)}


# ------------------------------------------------------------------ time-aware validation
def month_folds(df, month_col="month", n_folds=3, fold_months=6):
    """Expanding-window folds: validate on a block of months, train on everything BEFORE it.
    Returns a list of (train_index, validation_index)."""
    months = np.sort(df[month_col].unique())
    folds = []
    for k in range(n_folds, 0, -1):
        valid = months[len(months) - k * fold_months: len(months) - (k - 1) * fold_months]
        train = months[: len(months) - k * fold_months]
        folds.append((df.index[df[month_col].isin(train)], df.index[df[month_col].isin(valid)]))
    return folds


def bootstrap_month_diff(months, err_model, err_base, n_boot=5000, seed=SEED):
    """95% CI of (model error - baseline error), resampling whole MONTHS (products in one month move together).
    A CI entirely below 0 means the model is reliably better."""
    df = pd.DataFrame({"m": months, "d": np.asarray(err_model) - np.asarray(err_base)}).groupby("m")["d"].mean().values
    rng = np.random.default_rng(seed)
    boots = np.array([rng.choice(df, len(df)).mean() for _ in range(n_boot)])
    return df.mean(), *np.percentile(boots, [2.5, 97.5])


def bootstrap_auc_ci(y, proba, n_boot=2000, seed=SEED):
    """95% CI for ROC-AUC by resampling rows (keeps both classes). Returns (low, high)."""
    y, proba = np.asarray(y), np.asarray(proba)
    rng = np.random.default_rng(seed)
    out = []
    while len(out) < n_boot:
        i = rng.integers(0, len(y), len(y))
        if len(np.unique(y[i])) == 2:
            out.append(roc_auc_score(y[i], proba[i]))
    return tuple(np.percentile(out, [2.5, 97.5]))
