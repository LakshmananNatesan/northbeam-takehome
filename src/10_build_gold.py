"""build gold layer"""
import duckdb
import pandas as pd
from config import ROOT, OUT

gold_dir = OUT / "gold"
gold_dir.mkdir(exist_ok=True)

pd.set_option("display.width", 200, "display.max_colwidth", 80)


# 1. run the sql files (gold needs the nna, aum and reconciliation tables first)

con = duckdb.connect(str(ROOT / "northbeam.duckdb"))
for f in ["03_nna.sql", "04_aum.sql", "06_reconciliation.sql", "07_gold.sql"]:
    con.execute((ROOT / "sql" / f).read_text(encoding="utf-8"))


# 2. show the checks and stop if any failed

checks = con.execute("select * from gold_checks").df()
print("=" * 100 + "\ngold checks\n" + "=" * 100)
print(checks.to_string(index=False))

if (checks.status == "FAIL").any():
    con.close()
    raise SystemExit("gold checks failed - nothing exported")


# 3. export every gold table (not the checks table)

tables = [r[0] for r in con.execute(
    "select table_name from information_schema.tables "
    "where table_name like 'gold_%' and table_name <> 'gold_checks' order by table_name").fetchall()]

print("\n" + "=" * 100 + "\ngold tables (saved to outputs/gold/)\n" + "=" * 100)
for t in tables:
    rows = con.execute(f"select count(*) from {t}").fetchone()[0]
    cols = len(con.execute(f"select * from {t} limit 0").description)
    con.execute(f"copy {t} to '{(gold_dir / f'{t}.parquet').as_posix()}' (format parquet)")
    con.execute(f"copy {t} to '{(gold_dir / f'{t}.csv').as_posix()}' (header, delimiter ',')")
    print(f"  {t:32s} {rows:>6} rows  {cols:>3} columns")

con.close()
print(f"\nsaved to {gold_dir}")
print("all gold checks passed")