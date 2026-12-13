"""
06_run_nna_sql.py - runs sql/03_nna.sql in duckdb, shows the results and saves them as csv files

run:    python 06_run_nna_sql.py      (after 05_load_duckdb.py)
output: outputs/sql_nna_*.csv
"""
import duckdb
import pandas as pd
from config import ROOT, OUT

# open the database and run every query in the sql file
con = duckdb.connect(str(ROOT / "northbeam.duckdb"))
con.execute((ROOT / "sql" / "03_nna.sql").read_text(encoding="utf-8"))

# show numbers with commas and 2 decimals
pd.set_option("display.width", 220, "display.max_columns", 20, "display.float_format", "{:,.2f}".format)

# the tables made by 03_nna.sql
results = [
    "nna_monthly",              # nna for each month
    "nna_quarterly",            # q4 2025 vs q1 2026
    "nna_outflows_by_firm",     # where the money went
    "nna_outflows_by_advisor",  # whose clients left
    "nna_top_movements",        # 10 biggest inflows and outflows
    "nna_excl_harbourline",     # each month without harbourline
]

# print each table and save it as a csv
for name in results:
    df = con.execute(f"select * from {name}").df()
    df.to_csv(OUT / f"sql_{name}.csv", index=False)
    print("\n" + "=" * 80 + f"\n{name}  ({len(df)} rows)\n" + "=" * 80)
    print(df.to_string(index=False))

con.close()
print(f"\nsaved {len(results)} files -> {OUT}/sql_nna_*.csv")