"""
08_run_aum_sql.py - runs sql/04_aum.sql in duckdb, shows the results and saves them as csv files

run:    python 08_run_aum_sql.py      (after 05_load_duckdb.py)
output: outputs/sql_aum_*.csv
"""
import duckdb
import pandas as pd
from config import ROOT, OUT

# open the database and run every query in the sql file
con = duckdb.connect(str(ROOT / "northbeam.duckdb"))
con.execute((ROOT / "sql" / "04_aum.sql").read_text(encoding="utf-8"))

# show numbers with commas and 2 decimals
pd.set_option("display.width", 240, "display.max_columns", 20, "display.float_format", "{:,.2f}".format)

# the tables made by 04_aum.sql (aum_positions is left out: it is one row per holding, used by the others)
results = {
    "aum_split_detection": "1. funds whose price missed a split (split_factor above 1 = price fixed)",
    "aum_monthly":         "3. aum for each month-end",
    "aum_by_advisor":      "4. what happened to each advisor's clients (advisor on 31 dec 2025)",
    "aum_concentration":   "5. share of aum held by the biggest clients",
    "aum_rollforward":     "6. roll-forward: why aum changed from one month-end to the next",
    "aum_key_person_risk": "7. key-person risk: aum by advisor on 31 mar 2026",
    "aum_unprotected":     "8. aum with nobody looking after it",
    "aum_organic_growth":  "9. organic growth: clients vs markets",
}

# print each table and save it as a csv
for name, title in results.items():
    df = con.execute(f"select * from {name}").df()
    df.to_csv(OUT / f"sql_{name}.csv", index=False)
    print("\n" + "=" * 100 + f"\n{title}   [{name}]\n" + "=" * 100)
    print(df.to_string(index=False))

con.close()
print(f"\nsaved {len(results)} files -> {OUT}/sql_aum_*.csv")