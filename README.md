# Velora Brewing - End-to-End Data Science Project

Synthetic brewery dataset (fictional Slovenian brewery, 13 beers, 2023-2026, EUR).
Goal: Excel -> Python -> SQL -> EDA -> Cleaning -> Statistics -> ML -> NLP/GenAI -> Streamlit.

> The data is synthetic and for education only. It is not real brewery data.

## Project structure

    data/raw/         original Excel file (never edit this)
    data/processed/   cleaned data (created later)
    notebooks/        Jupyter notebooks
    src/              reusable Python code
    sql/              SQL queries
    app/              Streamlit dashboard
    reports/          validation report, EDA report

## How to run

    pip install -r requirements.txt
    python src/load_data.py                   # load all sheets
    python src/validate_data.py               # run 6 quality checks -> reports/validation_report.txt
    python src/build_database.py              # build SQLite database -> data/velora.db
    python src/run_queries.py                 # run 20 SQL queries -> reports/sql_results/
    python src/generate_docs.py               # create docs/ (dictionary, KPIs, data model)
    python src/generate_synthetic_data.py     # create synthetic CSVs in data/synthetic/

## Progress

- [x] Step 1: Project setup
- [x] Step 2: Load and validate data
- [x] Step 3: SQL database
- [x] Step 4: Documentation and synthetic data generator
- [x] Step 5: EDA and visualization
- [x] Step 6: Data cleaning and preprocessing
- [x] Step 7: Statistics and Feature Engineering
- [x] Step 8: Machine Learning

## Known data issues (found in Step 2 validation)

1. **Supplier on-time rate conflict.** The Suppliers sheet states about 90%,
   but calculating from Procurement_Orders (actual vs expected delivery)
   gives about 43%. I use the calculated value, following the KPI_Glossary formula.
2. **Customer first_order_date is unreliable.** About 52% of orders happen
   before the customer's stated first_order_date. I derive it from Sales_Orders instead.

## SQL Analysis (Step 3)

The Excel data is loaded into a SQLite database (`data/velora.db`).
20 business queries are in [sql/queries.sql](sql/queries.sql); results are saved
as CSV files in `reports/sql_results/`.
Techniques used: JOIN, GROUP BY, CASE WHEN, CTEs and window functions (LAG, RANK, moving average).
Cancelled orders are excluded from all revenue figures.

### Key findings

- **Revenue and margin:** net sales of about EUR 6.77 million with a 66.0% gross margin.
- **Top products:** Royal Reserve, Midnight Stout and Alpine IPA lead on revenue.
- **Discounts hurt margin:** margin falls from 68.3% (0-5% discount) to 63.0% (15%+ discount).
- **Suppliers:** calculated on-time delivery rates (33%-57%) are far below the rates
  stated in the Suppliers sheet (84%-97%).

### Example result

<!-- ![Revenue by product](images/q03_revenue_by_product.png) -->

### Data limitations

- Inventory movements have no opening stock, so absolute stock levels cannot be calculated.
- Monthly expenses exceed gross profit in every month of this synthetic dataset.
- 2026 contains data only up to October, so year-on-year comparison needs care.

## Documentation (Step 4)

- [Data dictionary](docs/data_dictionary.md): all 17 tables and 134 columns
- [KPI definitions](docs/kpi_definitions.md): formulas, SQL and current values
- [Data model, assumptions and known issues](docs/data_model.md)
- Reproducible generator: `python src/generate_synthetic_data.py --seed 42`

## Exploratory Data Analysis (Step 5)

Full report: [reports/eda_report.md](reports/eda_report.md) | Notebook: [notebooks/02_eda.ipynb](notebooks/02_eda.ipynb) | 19 charts in [reports/figures/](reports/figures/)

**How to run:** open `notebooks/02_eda.ipynb` in Jupyter or VS Code and choose **Run All**. The charts are saved to `reports/figures/`.

Revenue and profit figures exclude cancelled orders. 2026 contains data only up to 31 October, so years are compared January to October.

### Key findings

- **Manufacturing:** average yield is 88.6% and 11.3% of planned volume is lost. Production lines and batch status make no difference to yield.
- **Quality:** 29.7% of batches go to Review. Review is a specification check: pH outside 4.1 to 5.0, or a measured ABV more than 0.30 points from the declared ABV (matches 99.4% of batches).
- **Sales:** January to October sales are flat across all four years (EUR 1.47M to 1.50M), with no stable seasonality. Gross margin is 66.0%.
- **Margin follows price:** the cheapest beers earn about 60% margin, the most expensive about 69% (r = 0.85).
- **Discounts do not pay off:** margin falls from 68.3% to 63.0% as discounts rise, while units per order stay the same.
- **Online channel:** 26% of orders but only 2.2% of sales, because online orders are very small.
- **Supply:** 57% of supplier deliveries are late, and the on-time rate stated in the Suppliers sheet cannot be trusted (stated about 90%, calculated about 43%).

![Margin vs price](reports/figures/fig09_margin_vs_price.png)

![Net sales trend](reports/figures/fig07_sales_trend.png)

### Known data issues

13 issues are documented in [docs/data_model.md](docs/data_model.md). Besides the two listed above, the main new ones are: 3. Procurement purchases (EUR 28.2M) are about four times net sales (EUR 6.8M). 4. Demand_History does not reconcile with the order lines (54% to 63% of the units, rising while orders are flat). 5. `customer_type` and `sales_channel` are unrelated.

## Data Cleaning and Preprocessing (Step 6)

Report: [reports/cleaning_report.md](reports/cleaning_report.md) | Notebook: [notebooks/03_cleaning.ipynb](notebooks/03_cleaning.ipynb)

**How to run:**

```
python src/test_cleaning.py     # 14 checks on deliberately messy data
python src/run_cleaning.py      # clean all tables -> data/processed/ and the report
```

**Pipeline design:** `src/cleaning.py` has 4 reusable cleaners (types, duplicates, missing values, outliers) plus the Velora business fixes. `src/preprocess.py` handles encoding and scaling with a date-based train/test split to avoid data leakage.

### Results

- The raw file needed no row removals; the work was fixing contradictions.
- `first_order_date` rebuilt from orders (52% of orders preceded the stated date, now 0%).
- `season` rebuilt from the month (24% matched, now 100%).
- Supplier on-time rate calculated from deliveries (42.7%, not the stated 90%).
- Cancelled orders and forecast-period months are flagged, not deleted.
- Outliers are judged within groups and flagged, never deleted.

![Outliers judged within groups](reports/figures/fig20_outliers_grouped.png)

## Statistics and Feature Engineering (Step 7)

Reports: [statistics](reports/statistics_report.md) | [features](reports/feature_report.md) | Notebook: [notebooks/04_statistics_features.ipynb](notebooks/04_statistics_features.ipynb)

**How to run:**

```
python src/test_features.py     # leakage tests
python src/run_statistics.py    # 34 tests, 37 confidence intervals -> reports/
python src/run_features.py      # 5 feature tables -> data/features/
```

### Key findings

- 7 of 34 hypothesis tests survive Holm correction; 26 found no evidence of a difference.
- QC Review is a specification check (pH outside 4.1-5.0 or ABV more than 0.30 points from the declared ABV), found with the engineered feature `abv_gap`.
- Margin rises with price (+12.2 points per EUR 1); discounts cut margin (-0.39 points per point) without raising order size.
- Total demand is seasonal (calendar month explains 71% of variation) and trending up (+257 units per month).
- Lag features carry almost no signal: "same as last month" is a worse forecast than the product average.

![Test overview](reports/figures/fig23_test_overview.png)

## Machine Learning (Step 8)

Report: [reports/ml_report.md](reports/ml_report.md) | Notebook: [notebooks/05_machine_learning.ipynb](notebooks/05_machine_learning.ipynb)

**How to run:**

```
python src/test_ml.py    # 24 checks (leakage, split, metrics)
python src/run_ml.py     # all models and the report (2-3 minutes)
```

**Method:** time-based split (train 2023-2025, test 2026), rolling-origin and repeated cross-validation, every model compared with a simple baseline, and intervals for whether a model is _reliably_ better.

### Results

- **Demand:** no model beats "product average x seasonal index" (error 1,440 units); best R2 is 0.07.
- **QC after the test:** feature engineering lifts AUC from 0.53 to 0.87 (logistic) and 0.88 to 1.00 (trees); the explicit specification rule (99.4%) is the better tool.
- **QC before the test:** no model beats guessing (AUC 0.47 to 0.49).
- **Customers:** 3 behavioural segments (Active core 65%, Lapsed 19%, Small-order 16%) that beat a noise baseline.

![QC feature sets](reports/figures/fig29_qc_feature_sets.png)
