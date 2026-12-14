# Northbeam Invest – Q1 2026: what happened, and can we trust our numbers?

The Head of Wealth reported Q1 2026 as the "best quarter ever" from the Wealth dashboard.
Finance reported that Net New Assets (NNA) went negative in March. This repository rebuilds
both metrics from the raw files, explains the difference to the cent, and turns the work into a
repeatable, checked pipeline with a gold data model for Power BI.

---

## The answer in short

| Board question | Answer |
|---|---|
| **What happened?** | Q1 2026 NNA was **−$584,692** (Q4 2025: +$456,055). NNA was positive every month until March (**−$1,455,960**). 96% of March outflows were 12 transfers (**$1,589,179**) to an external firm, Harbourline Wealth, from the 7 clients of one advisor whose assignments ended on 13 February. Excluding those transfers, Q1 would have been +$1,004,487. |
| **Can we trust our numbers?** | **Finance: yes.** NNA, AUM and average balance were rebuilt independently and match to the cent in every period. **Wealth dashboard: no.** Its Gross New Money counted $1.66M of transfers *out* as new money (plus duplicates, internal transfers, bonuses, test rows, no FX, UTC months); its AUM skipped FX conversion and missed a fund split. Both were reproduced exactly, so the errors are known, not guessed. |
| **What else should leadership know?** | One advisor now manages 38% of AUM. On 28 Feb, 21% of AUM had no named advisor. Q1 organic growth was −9.6% (markets added +2.8%). A transaction description contained a hidden instruction asking AI tools to hide the $1.59M of outflows. |
| **What next?** | Three proposals: [Advisor Departure Watch](documents/advisor_departure_watch_solution.pdf), [Corporate Actions Control](documents/02_corporate_actions_control_solution.pdf) and [Certified metrics with AI guardrails](documents/03_certified_metrics_agents_solution.pdf).|

---

## How to run

Requirements: Python 3.10+.

```bash
# 1. set up (once)
python -m venv .venv
.venv\Scripts\activate            # Windows   (Mac/Linux: source .venv/bin/activate)
pip install -r requirements.txt

# 2. rebuild everything from the raw files
python run_all.py
```

`run_all.py` runs the seven steps below in order and **stops at the first failure**, including any
failed check, so wrong numbers are never exported. A full run takes a few seconds. Each step can also
be run on its own from `src/` (e.g. `cd src` then `python 06_run_nna_sql.py`).

| # | Script | What it does | Main output |
|---|---|---|---|
| 1 | `01_profile.py` | Reads the raw files without changing them: columns, nulls, invalid values, grain, links between tables, free text, KPI file consistency | `outputs/profile_report.txt` |
| 2 | `02_clean.py` | Silver layer: parse, flag every issue, fix signs, Toronto month, FX, split joint accounts | `data_clean/*.csv`, `outputs/data_quality_issues.csv` |
| 3 | `05_load_duckdb.py` | Loads silver into one DuckDB file | `northbeam.duckdb` |
| 4 | `06_run_nna_sql.py` | NNA by month and quarter, where outflows went, whose clients left, top movements, with/without Harbourline | `outputs/sql_nna_*.csv` |
| 5 | `08_run_aum_sql.py` | AUM, split detection, advisor books, concentration, roll-forward, key-person risk, unprotected AUM, organic growth | `outputs/sql_aum_*.csv` |
| 6 | `09_run_reconciliation.py` | Compares with Finance and the dashboard, reproduces the dashboard, bridges, trust scorecard — **18 checks** | `outputs/sql_recon_*.csv`, `sql_trust_scorecard.csv` |
| 7 | `10_build_gold.py` | Gold star schema — **12 checks**; exports Parquet/CSV only if all pass | `outputs/gold/` |

The SQL files (`03`, `04`, `06`, `07` in `sql/`) are run by the scripts above, which is why the script numbers skip.

### Expected results

| Check | Value |
|---|---|
| Transactions | 622 rows: 595 used, 27 excluded |
| NNA March 2026 / Q1 2026 | −1,455,960.02 / −584,691.98 |
| AUM 31 Mar 2026 | 5,651,509.08 |
| NBUS split detected | 31 Jan 2026, factor 10 |
| Reconciliation / gold checks | 18 / 12 — all PASS |

---

## Solution design

**For this POC:** give it the 7 input files, run one command, and the outputs come out the other side.
It runs locally on Python and DuckDB tables; the same layers and SQL move to Databricks without a redesign.

### NNA and AUM Reconciliation: Process View
The 9 steps every number goes through, from ingestion to next month.
![Process View](documents/final_process_view.png)

### NNA and AUM Reconciliation: Context View
Source systems, the core engine, and who uses the results.
![Context View](documents/final_context.png)


### NNA and AUM Reconciliation: Infrastructure View
The target on Databricks, and the proof of concept that runs today.
![Infrastructure View](documents/final_infrastructure_view.png)

### Where each process step lives in the code

| Process step | Where it lives |
|---|---|
| Data ingestion | `data_raw/` and `src/05_load_duckdb.py` |
| Data profiling | `src/01_profile.py` |
| Data cleansing and standardisation | `src/02_clean.py` |
| Metric calculation | `sql/03_nna.sql`, `sql/04_aum.sql` |
| Reconciliation and discrepancy assessment | `sql/06_reconciliation.sql` (18 checks) |
| Publication (gold) | `sql/07_gold.sql`, `src/10_build_gold.py` (12 checks) |
| One command for everything | `run_all.py` |

---

## Approach

**Trust neither report; rebuild from the raw data, then compare and explain every difference.**

1. **Understand the question.** Two reports disagree. Define the metrics precisely before building.
2. **Profile** the raw files without changing them.
3. **Clean** into a silver layer. Nothing is deleted: every questionable row keeps a reason in `flags`,
   and `use_in_reporting` is derived from the flags only.
4. **Calculate independently.** NNA and AUM in SQL from clean data, without looking at either report.
5. **Reconcile.** Match Finance; reproduce the dashboard exactly; bridge one to the other step by step.
6. **Explain the cause.** March → transfers out → Harbourline → one advisor's 7 clients → a coverage gap.
7. **Make it repeatable.** Gold star schema, automated checks that stop the run, and proposals to prevent recurrence.

### How the dashboard error was found
The dashboard's Q1 Gross New Money ($2,904,551.75) was 2.5× real inflows. March had the largest gap
(~$1.78M), and profiling had shown transfers out stored as positive amounts (~$1.61M in March). Summing
every positive amount came out $12,015.87 too high — exactly the dividends. Summing every positive amount
except dividends, by UTC month, in original currency, matched **to the cent in all 8 reported periods**.
The Q1 bridge (`outputs/sql_recon_bridge_q1.csv`) then removes each difference between that rule and the
correct one, one step at a time, and ends exactly at −$584,691.98.

### Metric definitions

| Metric | Definition | Type |
|---|---|---|
| Net new assets | DEP + TFI − WDR − TFO, in CAD, by Toronto month. Excludes internal transfers (ITR), dividends (DIV), fees (FEE), referral bonuses (BON). | Flow: quarter = sum of months |
| Gross inflows | DEP + TFI, same rules | Flow |
| AUM | Σ quantity × split-adjusted price × FX at each month-end | Stock: quarter = last month-end |

Money is rounded **once**, after summing, never row by row.

---

## Assumptions

| Area | Assumption | Why |
|---|---|---|
| Reporting time | A transaction belongs to its **America/Toronto** calendar month | Northbeam is a Canadian firm; this is how Finance's numbers reproduce |
| FX – transactions | USD converted at the **month-end USD/CAD rate of the Toronto month** | Matches Finance exactly |
| FX – holdings | USD converted at the **latest rate on or before** the snapshot date | FX dates fall on the last business day, not always the calendar month-end |
| Signs | Sign is set from the transaction type (inflow +, outflow −), not from the stored amount | 19 transfers out were stored as positive |
| Duplicates | Same `txn_id` loaded twice → keep the first load | 23 rows re-sent in batch `B20260227-02-R1`, identical content |
| Test / unknown | `TEST-*` accounts, "QA test" rows and accounts not in the master are excluded | Not client money |
| Joint accounts | Counted once, under the primary holder | Avoids double counting; holders kept in a bridge table |
| Internal transfers | Excluded from NNA | Money stays inside Northbeam; checked to net to 0 each month |
| Fund split | NBUS 31 Jan: units ×10 but price not updated → price ÷ 10 | Inferred from the data; to be confirmed with Operations |
| Market movement | AUM roll-forward market effect is the residual | No trade or price-return data |
| Advisor A and Harbourline | That the advisor left and joined Harbourline is an **inference** | The data shows only that assignments ended and clients transferred; confirm with HR/Compliance |
| Free text | Descriptions are treated as untrusted data and never used as instructions | T439335 contains an instruction aimed at AI tools |

## Limits of the data
- Six months only (two quarters): "best quarter ever" can only be tested as Q4 vs Q1.
- Holdings are month-end snapshots; anything between snapshots is invisible to AUM.
- No CRM, HR or fee-schedule data: reasons for leaving and exact revenue impact are estimates.

---

## Repository structure

```
northbeam-takehome/
├── README.md
├── requirements.txt
├── run_all.py                 one command: rebuild everything, stop on any failed check
├── data_raw/                  original files, never modified (bronze)
├── data_clean/                generated by 02_clean.py (silver)
├── src/
│   ├── config.py              paths, settings, expected schema, business rules, shared helpers
│   ├── 01_profile.py ... 10_build_gold.py
├── sql/
│   ├── 03_nna.sql             NNA and its analysis
│   ├── 04_aum.sql             AUM and its analysis
│   ├── 06_reconciliation.sql  comparison, bridges, checks, trust scorecard
│   └── 07_gold.sql            gold star schema and its checks
├── outputs/                   all results (CSV), gold/ (Parquet + CSV)
└── documents/
    ├── northbeam_q1_2026_report.pdf                 full findings, architecture, recommendations, 30/60/90
    ├── advisor_departure_watch_solution.pdf         proposal 1
    ├── 02_corporate_actions_control_solution.pdf    proposal 2
    ├── 03_certified_metrics_agents_solution.pdf     proposal 3
    ├── data_quality_controls.pdf                    12 data issues as permanent controls (1 page)
    ├── data_dictionary.pdf                          tables, grain, metrics, flags (3 pages)
    └── diagrams/                                    process, context and infrastructure views
```

### Gold data model (`outputs/gold/`)

| Table | One row per | Rows |
|---|---|---|
| `gold_fct_transaction` | reporting transaction (CAD, advisor at the time, quality flags) | 595 |
| `gold_fct_holding_snapshot` | account × fund × month-end (split-adjusted, CAD) | 605 |
| `gold_fct_nna_monthly` / `gold_fct_aum_monthly` | month / month-end (small aggregates for Power BI) | 6 / 4 |
| `gold_dim_date`, `gold_dim_account`, `gold_dim_client`, `gold_dim_advisor_history` (SCD2), `gold_dim_security`, `gold_dim_txn_type` | conformed dimensions; no personal data | — |
| `gold_bridge_account_holder` | account × holder (joint accounts) | 133 |
| `gold_kpi_reconciliation` | reported KPI × period, with verdict | 24 |

Business rules live upstream (e.g. `gold_dim_txn_type.in_nna`), not in report measures.

---

## Repeatability

- **Raw data is never changed**; every run rebuilds from source.
- **Idempotent**: every SQL object is `create or replace`; running twice gives the same result.
- **Gates**: reconciliation (18) and gold (12) checks stop the run on failure; nothing unchecked is exported.
- **One definition per metric**: one base view (`nna_base`, `aum_positions`) that every analysis reads.

**In production (Databricks)** the same design maps to: Auto Loader into bronze Delta tables;
declarative pipelines with expectations and quarantine for silver; SCD2 advisor history via AUTO CDC;
`MERGE` on business keys so reloads cannot double count; gold tables and certified metric views in
Unity Catalog; Lakeflow Jobs, SQL alerts and Asset Bundles for scheduling, alerting and CI.
Details are in section 6–7 of the report.

## How this answers the stated pain points

| Pain point | What was built | Where |
|---|---|---|
| Requirements handed over as finished queries | Each metric is one documented SQL file, readable by engineers and portable to Databricks | `sql/03_nna.sql`, `sql/04_aum.sql` |
| Logic scattered inside Power BI models | All business logic upstream in SQL and gold; Power BI only reads certified tables | `sql/07_gold.sql` |
| Need a clean, scalable architecture | Raw → clean → gold layers, star schema, Databricks target design | Solution design above |
| Add features without a rebuild | New analyses read the existing base views; rules stored as data (`in_nna`) | `nna_base`, `aum_positions`, `gold_dim_txn_type` |
| Many sources, different grains and time | One stated grain per table, joint-account bridge, advisor history over time, Toronto time, flow vs stock | Gold model, checks |
| An efficient gold layer | Small monthly summary tables for leadership pages, no personal data, Parquet export | `gold_fct_*_monthly` |
| A future AI / MCP interface | Certified metrics, a publish gate and guardrails; the T439335 note shows why | [certified metrics proposal](documents/03_certified_metrics_agents_solution.pdf) |

## With more time
- **More history:** at least 8 quarters, to test "best quarter" properly and set alert thresholds.
- **Why clients leave:** CRM notes, advisor exit dates and transfer requests, not only settled transfers.
- **Revenue view:** the fee schedule per account, instead of an estimate from posted fees.
- **Market returns by fund:** replace the AUM market residual with real price returns.
- **Households:** group shared addresses and joint accounts for concentration and referral analysis.
- **Engineering:** unit tests for every rule, and the Power BI report built on gold.



---

## Tools
Python (pandas, numpy) for profiling and cleaning; DuckDB SQL for metrics,

## AI usage

The brief allows AI for initial coding (boilerplate, syntax). This is everywhere I used it:

- **Code** (`02_clean.py`, `09_run_reconciliation.py`):Each file has an `ai use:` line at the top.
- **Diagrams:**  AI was used to illustrate the people in the Context View and generate the infrastructure illustration in the Infrastructure View. The diagrams' architecture and technical content were defined by me.
 

What is mine: the analysis, the cleaning and reconciliation rules, the root cause
(Advisor A and Harbourline), the gold model and every number. I checked every figure
against the pipeline outputs.
reconciliation and the gold layer. SQL was chosen for the metric logic because it ports directly to
Databricks SQL.
