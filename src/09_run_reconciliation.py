"""
09_run_reconciliation.py - run the reconciliation sql, print the results, save them as csv

runs 03_nna.sql and 04_aum.sql first, because reconciliation uses their tables
if any check fails, it stops so the numbers are not published

run after 05_load_duckdb.py:  python 09_run_reconciliation.py
output: outputs/sql_recon_*.csv, sql_kpi_reconciliation.csv, sql_trust_scorecard.csv
"""
import duckdb
import pandas as pd
from config import ROOT, OUT

pd.set_option("display.width", 240, "display.max_columns", 20, "display.max_colwidth", 70,
              "display.float_format", "{:,.2f}".format)


# 1. run the sql files (reconciliation needs the nna and aum tables first)

con = duckdb.connect(str(ROOT / "northbeam.duckdb"))
for f in ["03_nna.sql", "04_aum.sql", "06_reconciliation.sql"]:
    con.execute((ROOT / "sql" / f).read_text(encoding="utf-8"))


# 2. print each table and save it as csv

results = {
    "recon_nna_vs_finance":     "1. nna vs finance",
    "recon_aum_methods":        "2. aum three ways vs finance and the dashboard",
    "recon_gross_vs_dashboard": "3. our gross inflows vs the dashboard",
    "recon_bridge_q1":          "4b. bridge: dashboard q1 gross -> our q1 nna",
    "recon_bridge_aum":         "4c. bridge: dashboard aum -> our aum",
    "recon_checks":             "5. checks (all should pass)",
    "kpi_reconciliation":       "every kpi leadership saw vs our number",
    "trust_scorecard":          "trust scorecard",
}

for name, title in results.items():
    df = con.execute(f"select * from {name}").df()
    df.to_csv(OUT / f"sql_{name}.csv", index=False)
    print("\n" + "=" * 110 + f"\n{title}   [{name}]\n" + "=" * 110)
    print(df.to_string(index=False))


# 3. stop if any check failed

failed = con.execute("select count(*) from recon_checks where status = 'FAIL'").fetchone()[0]
con.close()
print(f"\nsaved to {OUT}")

if failed:
    raise SystemExit(f"{failed} reconciliation check(s) failed - do not publish these numbers")
print("all reconciliation checks passed")