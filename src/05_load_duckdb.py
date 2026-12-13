"""
05_load_duckdb.py - load data_clean/*.csv into one DuckDB database file.

Run:    python 05_load_duckdb.py      (after 02_clean.py)
Output: northbeam.duckdb in the project folder
"""
import duckdb
from config import CLEAN, ROOT

con = duckdb.connect(str(ROOT / "northbeam.duckdb"))
tables = ["accounts", "account_holders", "clients", "advisor_history",
          "fx_rates", "month_end_holdings", "transactions", "leadership_kpis"]

for name in tables:
    path = (CLEAN / f"{name}.csv").as_posix()
    con.execute(f"""
        CREATE OR REPLACE TABLE {name} AS
        SELECT * FROM read_csv_auto('{path}', header = true)
    """)
    n = con.execute(f"SELECT COUNT(*) FROM {name}").fetchone()[0]
    print(f"{name:20s} {n:>5} rows")

con.close()
print(f"\nDatabase -> {ROOT / 'northbeam.duckdb'}")