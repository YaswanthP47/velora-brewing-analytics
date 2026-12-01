"""
ml_customers.py  -  STEP 8d: Customer segmentation (clustering, no target).

Clustering always returns groups, even in pure noise, so a result is only worth reporting if it passes checks:
  1. Silhouette: how well separated are the groups (0 = overlapping, 1 = clearly separate)?
  2. A fair NOISE comparison: random data with the SAME means and correlations but no groups.
  3. Stability: re-cluster bootstrap samples; do the same groups come back? (adjusted Rand index, 1 = identical)
  4. Meaning: do the groups relate to anything we know (customer type, account size)?
"""

import numpy as np
import pandas as pd
from scipy import stats
from sklearn.cluster import KMeans
from sklearn.metrics import adjusted_rand_score, davies_bouldin_score, silhouette_score
from sklearn.preprocessing import StandardScaler

from ml_utils import SEED

FEATURES = ["monetary", "frequency", "recency_days", "avg_order_value"]


def prepare_matrix(F):
    c = F["customer_features"]
    c = c[c["has_orders"]].reset_index(drop=True)
    raw = np.column_stack([np.log1p(c["monetary"]), np.log1p(c["frequency"]), c["recency_days"], np.log1p(c["avg_order_value"])])
    return c, StandardScaler().fit_transform(raw)


def name_segments(profile):
    """Name each group by what makes it DIFFERENT (not by size): the most lapsed group, the group with the smallest
    orders, and the rest. Falls back to 'Group n' when k is not 3."""
    if len(profile) != 3:
        return {cl: f"Group {i + 1}" for i, cl in enumerate(profile.index)}
    lapsed = profile["recency_median"].idxmax()
    rest = profile.drop(index=lapsed)
    small = rest["avg_order_value_median"].idxmin()
    return {lapsed: "Lapsed customers", small: "Small-order customers", **{cl: "Active core" for cl in rest.index if cl != small}}


def run_customers(F, k_range=range(2, 9), n_boot=30, n_null=20, min_k=3):
    c, X = prepare_matrix(F)
    rng = np.random.default_rng(SEED)
    ref = {k: KMeans(k, n_init=20, random_state=SEED).fit(X) for k in k_range}

    # noise with the same means and correlations as the real data but no groups
    mean, cov = X.mean(axis=0), np.cov(X, rowvar=False)
    null = [rng.multivariate_normal(mean, cov, size=len(X)) for _ in range(n_null)]

    rows = []
    for k in k_range:
        labels = ref[k].labels_
        stab = []
        for _ in range(n_boot):
            i = rng.integers(0, len(X), len(X))
            km = KMeans(k, n_init=5, random_state=int(rng.integers(1e6))).fit(X[i])
            stab.append(adjusted_rand_score(labels, km.predict(X)))
        null_sil = [silhouette_score(Z, KMeans(k, n_init=5, random_state=SEED).fit_predict(Z)) for Z in null]
        rows.append({"k": k, "inertia": ref[k].inertia_, "silhouette": silhouette_score(X, labels), "davies_bouldin": davies_bouldin_score(X, labels),
                     "stability_ari": np.mean(stab), "stability_sd": np.std(stab), "null_silhouette": np.mean(null_sil),
                     "null_silhouette_p95": np.percentile(null_sil, 95)})
    scores = pd.DataFrame(rows)
    scores["beats_noise"] = scores["silhouette"] > scores["null_silhouette_p95"]

    # chosen k: best silhouette among k >= min_k (2 groups would only say 'big vs small customers')
    eligible = scores[scores["k"] >= min_k]
    k_best = int(eligible.sort_values("silhouette", ascending=False).iloc[0]["k"])
    labels = ref[k_best].labels_
    c = c.assign(cluster=labels)
    profile = c.groupby("cluster").agg(customers=("customer_id", "count"), monetary_median=("monetary", "median"), frequency_median=("frequency", "median"),
                                       recency_median=("recency_days", "median"), avg_order_value_median=("avg_order_value", "median"),
                                       cancel_rate=("cancel_rate", "mean")).round(1)
    profile["share_pct"] = (profile["customers"] / len(c) * 100).round(0)
    names = name_segments(profile)
    profile.insert(0, "segment", profile.index.map(names))
    c["segment"] = c["cluster"].map(names)

    meaning = {}
    for col in ("customer_type", "account_size", "country"):
        ct = pd.crosstab(c["cluster"], c[col])
        meaning[col] = float(stats.chi2_contingency(ct)[1])
    return {"scores": scores, "k": k_best, "profile": profile.sort_values("monetary_median", ascending=False), "meaning": meaning,
            "customers": c, "X": X, "labels": labels, "n": len(c), "ref": ref}
