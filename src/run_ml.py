"""
run_ml.py  -  STEP 8e: Run all models, compare them, and write the report.

Run from the project folder:   python src/run_ml.py        (takes about 2-3 minutes)

Writes:
    reports/ml_demand_results.csv, ml_demand_total.csv, ml_qc_results.csv, ml_customer_scores.csv, ml_customer_profile.csv
    reports/ml_report.md     comparison, selection decisions and DOCUMENTED LIMITATIONS (numbers filled in by the code)
"""

import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).parent))
from cleaning import clean_all  # noqa: E402
from features import build_all  # noqa: E402
from load_data import load_data_tables  # noqa: E402
from ml_customers import run_customers  # noqa: E402
from ml_demand import run_demand  # noqa: E402
from ml_qc import run_qc  # noqa: E402

REPORT = Path("reports/ml_report.md")


def md_table(df):
    head = "| " + " | ".join(df.columns) + " |\n|" + "|".join("---" for _ in df.columns) + "|\n"
    return head + "\n".join("| " + " | ".join(str(v).replace("|", "/") for v in r) + " |" for r in df.itertuples(index=False))


def pm(mean, sd, d=3):
    return f"{mean:.{d}f} +/- {sd:.{d}f}"


def main():
    clean, *_ = clean_all(load_data_tables())
    F = build_all(clean)
    print("Demand models ..."); D = run_demand(F)
    print("QC models (about 2 minutes) ..."); Q = run_qc(F, clean)
    print("Customer clustering ..."); C = run_customers(F)

    Path("reports").mkdir(exist_ok=True)
    D["results"].to_csv("reports/ml_demand_results.csv", index=False)
    D["total"].to_csv("reports/ml_demand_total.csv", index=False)
    Q["results"].to_csv("reports/ml_qc_results.csv", index=False)
    C["scores"].to_csv("reports/ml_customer_scores.csv", index=False)
    C["profile"].to_csv("reports/ml_customer_profile.csv")

    # ------------------------------------------------------------------ decisions (made by code, not by hand)
    res, ref = D["results"], D["reference"]
    ml = res[res["features"] != "-"]
    ref_row = res[res["model"] == ref].iloc[0]
    best_ml = ml.sort_values("MAE").iloc[0]
    adopt_demand = bool(ml["beats_reference"].any())
    tot = D["total"]
    tot_ml = tot[tot["model"].str.contains(r"\[")]
    tot_any = bool((tot_ml["diff_ci_high"] < 0).any())

    qr = Q["results"]
    rule = Q["rule"]
    eng_r = qr[(qr["features"] == "ENGINEERED, gap rounded") & (qr["model"] != "Majority class")].sort_values("cv_accuracy", ascending=False).iloc[0]
    raw_best = qr[(qr["features"] == "RAW") & (qr["model"] != "Majority class")].sort_values("cv_auc", ascending=False).iloc[0]
    eng_best = qr[(qr["features"] == "ENGINEERED") & (qr["model"] != "Majority class")].sort_values("cv_auc", ascending=False).iloc[0]
    pre = qr[(qr["features"] == "PRE-TEST") & (qr["model"] != "Majority class")]
    pre_best = pre.sort_values("cv_auc", ascending=False).iloc[0]
    pre_useful = bool((pre["test_auc_low"] > 0.5).any())
    logi_raw = qr[(qr["features"] == "RAW") & (qr["model"] == "Logistic regression")].iloc[0]
    logi_eng = qr[(qr["features"] == "ENGINEERED") & (qr["model"] == "Logistic regression")].iloc[0]
    rule_wins = eng_r["cv_accuracy"] <= rule["accuracy_all"] + 0.005

    sc, k = C["scores"], C["k"]
    kr = sc[sc["k"] == k].iloc[0]
    p_meaning = C["meaning"]

    summary = pd.DataFrame([
        ["Demand (regression)", f"{ref}: MAE {ref_row['MAE']:,.0f} units", f"{best_ml['model']} [{best_ml['features']}]: MAE {best_ml['MAE']:,.0f}",
         "No, keep the baseline" if not adopt_demand else "Yes", "No model beats the baseline reliably (all intervals include 0)" if not adopt_demand else "Interval below 0"],
        ["QC after the test (classification)", f"Specification rule: accuracy {rule['accuracy_all'] * 100:.1f}%", f"{eng_best['model']} on engineered features: AUC {eng_best['cv_auc']:.3f}",
         "Use the rule" if rule_wins else "Use the model", "Learned models only match the rule once the gap is rounded; the rule is explainable"],
        ["QC before the test (early warning)", "Majority class: AUC 0.500", f"{pre_best['model']}: AUC {pre_best['cv_auc']:.3f}",
         "No", "No model is better than guessing" if not pre_useful else "A model beats guessing"],
        ["Customer segments (clustering)", "Same-correlation noise: silhouette " + f"{kr['null_silhouette']:.2f}", f"K-Means k={k}: silhouette {kr['silhouette']:.2f}",
         "Yes, as a descriptive tool", f"Beats noise (95th percentile {kr['null_silhouette_p95']:.2f}); stability {kr['stability_ari']:.2f}"],
    ], columns=["Problem", "Baseline", "Best model", "Adopt the model?", "Why"])

    # ------------------------------------------------------------------ tables for the report
    dem = res.copy()
    dem_t = pd.DataFrame({
        "Model": dem["model"], "Features": dem["features"],
        "CV MAE": dem["cv_mae"].map(lambda v: "-" if pd.isna(v) else f"{v:,.0f}"), "Test MAE": dem["MAE"].map(lambda v: f"{v:,.0f}"),
        "Test RMSE": dem["RMSE"].map(lambda v: f"{v:,.0f}"), "Test R2": dem["R2"].map(lambda v: f"{v:.2f}"),
        "Change vs reference": dem["skill_vs_ref_pct"].map(lambda v: f"{v:+.1f}%"),
        "95% CI of error change (units)": [("-" if pd.isna(a) else f"{a:,.0f} to {b:,.0f}") for a, b in zip(dem["diff_ci_low"], dem["diff_ci_high"])]})
    tot_t = pd.DataFrame({"Model": tot["model"], "Test MAE of monthly total": tot["MAE"].map(lambda v: f"{v:,.0f}"), "MAPE": tot["MAPE_pct"].map(lambda v: f"{v:.1f}%"),
                          "95% CI of error change": [("-" if pd.isna(a) else f"{a:,.0f} to {b:,.0f}") for a, b in zip(tot["diff_ci_low"], tot["diff_ci_high"])]})

    def qc_table(feat):
        s = qr[qr["features"] == feat]
        return pd.DataFrame({"Model": s["model"], "CV AUC": [pm(a, b) for a, b in zip(s["cv_auc"], s["cv_auc_sd"])], "CV accuracy": s["cv_accuracy"].map(lambda v: f"{v:.3f}"),
                             "Test accuracy": s["test_accuracy"].map(lambda v: f"{v:.3f}"), "Test precision": s["test_precision"].map(lambda v: f"{v:.2f}"),
                             "Test recall": s["test_recall"].map(lambda v: f"{v:.2f}"), "Test F1": s["test_f1"].map(lambda v: f"{v:.2f}"),
                             "Test AUC (95% CI)": [f"{a:.3f} ({lo:.2f}-{hi:.2f})" for a, lo, hi in zip(s["test_roc_auc"], s["test_auc_low"], s["test_auc_high"])]})

    imp = lambda fs: ", ".join(f"{r.feature} ({r.importance:.2f})" for r in Q["best"][fs]["importance"].head(3).itertuples())
    sct = sc.copy()
    sct_t = pd.DataFrame({"k": sct["k"], "Silhouette": sct["silhouette"].map(lambda v: f"{v:.3f}"), "Noise silhouette (mean / 95th pct)": [f"{a:.3f} / {b:.3f}" for a, b in zip(sct["null_silhouette"], sct["null_silhouette_p95"])],
                          "Stability (ARI)": [pm(a, b, 2) for a, b in zip(sct["stability_ari"], sct["stability_sd"])], "Beats noise": sct["beats_noise"].map({True: "yes", False: "no"})})
    prof = C["profile"].reset_index(drop=True)[["segment", "customers", "share_pct", "monetary_median", "frequency_median", "recency_median", "avg_order_value_median"]]
    prof.columns = ["Segment", "Customers", "Share %", "Median spend (EUR)", "Median orders", "Median days since last order", "Median order value (EUR)"]

    cm = Q["best"]["ENGINEERED, gap rounded"]["confusion"]
    B = Q["boundary"]
    L = [
        "# Machine Learning Report (Weeks 7 and 8)", "",
        "_Generated by `python src/run_ml.py`; every number is filled in by the code. Code: `src/ml_utils.py`, `ml_demand.py`, `ml_qc.py`, `ml_customers.py`. Data: synthetic._", "",
        "## 1. Decisions at a glance", md_table(summary), "",
        "**The main lesson:** a model is only worth using if it beats a simple baseline reliably. Here that was true for **none of the demand models** and **none of the early-warning models**, "
        "and the QC classifier succeeded only after feature engineering, by rediscovering a rule.", "",
        "## 2. How the models were evaluated",
        "- **Time-based split:** train on 2023-2025, test once on 2026 (Jan-Oct). A random split would let a model peek at the future.",
        f"- **Sizes:** demand {D['n_train']} training and {D['n_test']} test product-months; QC {Q['n_train']} training and {Q['n_test']} test batches "
        f"(Review share {Q['base_rate_train'] * 100:.1f}% in training, {Q['base_rate_test'] * 100:.1f}% in test); customers {C['n']}.",
        "- **Cross-validation:** demand uses rolling-origin CV (train on the past, validate on the next 6 months, 3 times); QC uses repeated stratified 5-fold CV (3 repeats). Hyper-parameters are chosen on training data only.",
        "- **Leakage controls:** scalers, encoders and product averages are fitted on training rows only, inside each pipeline; lag and seasonal features come from Step 7 (tested).",
        "- **Metrics:** MAE and RMSE (average size of the error, in units), R2 (share of variation explained), precision, recall, F1 and ROC-AUC (0.5 = guessing, 1.0 = perfect).",
        "- **Is a model really better?** For demand we resample whole test months (products in the same month move together) to get a 95% interval for the change in error; "
        "a model counts as better only if the whole interval is below zero.", "",
        "## 3. Demand forecasting (regression)",
        f"Reference baseline: **{ref}** (the best simple forecast). Rows are sorted by test MAE.", "", md_table(dem_t), "",
        f"**Result.** The best machine-learning model ({best_ml['model']} with {best_ml['features']} features) has test MAE {best_ml['MAE']:,.0f} against {ref_row['MAE']:,.0f} for the reference "
        f"({best_ml['skill_vs_ref_pct']:+.1f}%), and its interval ({best_ml['diff_ci_low']:,.0f} to {best_ml['diff_ci_high']:,.0f} units) includes zero. "
        f"The best R2 is only {ml['R2'].max():.2f}: even the best model explains about {ml['R2'].max() * 100:.0f}% of the variation between product-months, so most of it is noise. "
        "Adding last months' units (`calendar+lags`) does not help, as Step 7 predicted. \"Same as last month\" and \"same as last year\" are clearly worse than the baseline.", "",
        "**Total monthly demand (the 13 products added up):**", "", md_table(tot_t), "",
        ("Some models look better at the total level, but with only 10 test months every interval includes zero, so this is **not** evidence of improvement."
         if not tot_any else "At least one model beats the baseline at the total level."), "",
        "## 4. QC classification",
        "### 4a. After the lab test: can a model find the specification rule?",
        "**Raw columns only:**", "", md_table(qc_table("RAW")), "",
        "**With two engineered distance features** (`abs_abv_deviation` = ABV gap from the declared ABV, `ph_dist` = distance from mid-range pH):", "", md_table(qc_table("ENGINEERED")), "",
        "**Engineered, with the ABV gap rounded to 2 decimals (as the lab reports it):**", "", md_table(qc_table("ENGINEERED, gap rounded")), "",
        f"- **Feature engineering is the story:** logistic regression goes from CV AUC {logi_raw['cv_auc']:.2f} (raw) to {logi_eng['cv_auc']:.2f} (engineered), "
        f"and the best tree-based model from {raw_best['cv_auc']:.2f} to {eng_best['cv_auc']:.2f}. Linear models cannot represent a window or an absolute gap from the raw columns.",
        f"- **The hand-written specification rule** (ABV gap above 0.30 or pH outside 4.1-5.0) scores accuracy {rule['accuracy_all'] * 100:.1f}% on all batches "
        f"({rule['false_alarms_all']} false alarms, {rule['missed_all']} missed). With the gap rounded, the best learned model reaches CV accuracy {eng_r['cv_accuracy'] * 100:.1f}% "
        f"({eng_r['model']}): the same as the rule.",
        f"- **Floating-point caveat:** of the {B['n']} batches (inside the pH window) whose ABV gap is exactly 0.30, the status of {B['noise_decides']} is decided by rounding noise in the 15th decimal "
        f"(0.2999999999999998 = Pass, 0.30000000000000004 = Review); the other {B['n'] - B['noise_decides']} is Review although its gap is exactly 0.3 (reason unknown). "
        f"With the unrounded gap, gradient boosting reaches CV accuracy {eng_best['cv_accuracy'] * 100:.1f}%; rounded to the 2 decimals the lab reports, the best model drops to {eng_r['cv_accuracy'] * 100:.1f}%. "
        "The extra accuracy comes from boundary cases, not from real insight.",
        f"- **Most important features (permutation importance, drop in test AUC):** raw model: {imp('RAW')}; engineered model: {imp('ENGINEERED, gap rounded')}.",
        f"- **Confusion matrix** of the best engineered model on the {Q['n_test']} test batches (rows = actual Pass/Review, columns = predicted): "
        f"Pass {cm[0].tolist()}, Review {cm[1].tolist()}.",
        "- **Interpretation:** this is not forecasting. The model reproduces the specification from the measurements, so it should be described as rule discovery, and the explicit rule is the better tool to deploy.", "",
        "### 4b. Before the lab test: an early warning",
        "Features known before testing (volume, yield, cost, shifts, month, previous batches on the line):", "", md_table(qc_table("PRE-TEST")), "",
        f"No model is better than guessing: cross-validated AUC is {pre['cv_auc'].min():.2f} to {pre['cv_auc'].max():.2f} (0.5 = guessing), and no test interval lies above 0.5. "
        "This matches the Step 7 tests. **Do not deploy an early-warning model.**", "",
        "## 5. Customer segmentation (clustering)",
        f"Features: log monetary value, log frequency, recency in days and log average order value, standardised ({C['n']} customers with orders).", "", md_table(sct_t), "",
        f"- {'Every k' if sc['beats_noise'].all() else 'Only k = ' + ', '.join(str(int(v)) for v in sc.loc[sc['beats_noise'], 'k'])} beats same-correlation noise (silhouette above the noise 95th percentile). We use **k = {k}** (best silhouette among k >= 3; k = 2 would only split big from small customers). Stability at k = {k}: ARI {pm(kr['stability_ari'], kr['stability_sd'], 2)}.",
        "", md_table(prof), "",
        f"- The groups are **behavioural**: they are not explained by customer type (p = {p_meaning['customer_type']:.2f}), account size (p = {p_meaning['account_size']:.2f}) "
        f"or country (p = {p_meaning['country']:.2f}).",
        "- Segments are descriptive. They have not been tested against any business outcome, so treat them as a starting point for questions, not as proven customer types.", "",
        "## 6. Limitations (documented)",
        "1. **Synthetic data.** Findings describe this dataset and are not evidence about a real brewery.",
        f"2. **Small test sets.** Demand has only 10 test months and QC only {Q['n_test']} test batches ({int(round(Q['base_rate_test'] * Q['n_test']))} Review), so test scores carry wide intervals.",
        "3. **Demand is mostly noise at product level,** and Demand_History does not reconcile with the order lines (known issue 11); a better model needs different data, not more tuning.",
        "4. **QC rule thresholds were discovered from the same data** (Step 7), so the high scores are in-sample knowledge. Confirm the thresholds with the brewery before relying on them.",
        "5. **QC after-test classification is not prediction.** It reproduces a specification; it cannot warn in advance.",
        f"6. **Floating-point boundary:** perfect accuracy depends on unrounded gaps; {B['noise_decides']} of the {B['n']} batches on the 0.30 boundary are decided by rounding noise, so it is not meaningful.",
        "7. **Small hyper-parameter grids** were used (2 to 3 settings per model). Full tuning is Week 9 and would not change the conclusions where no signal exists.",
        "8. **Probabilities are not calibrated** and a 0.5 threshold was used; a real deployment would choose the threshold from the cost of missed Review batches.",
        "9. **Clusters depend on the features and on k.** Different features would give different segments.", "",
        "## 7. Handover to Step 9",
        "Anomaly detection (isolation forest on batches and deliveries), tuning, and NLP on customer feedback (sentiment and issue category).",
    ]
    REPORT.write_text("\n".join(L) + "\n", encoding="utf-8")
    print(f"Report written: {REPORT}")
    print(summary[["Problem", "Adopt the model?"]].to_string(index=False))


if __name__ == "__main__":
    main()
