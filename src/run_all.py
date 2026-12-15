"""
run_all.py - run every step from the raw files to the gold tables with one command

run:  python run_all.py

each script runs from the src folder, in order
if any step fails (including a failed check), it stops so wrong numbers are never exported
"""
import subprocess
import sys
import time
from pathlib import Path

src = Path(__file__).resolve().parent / "src"

# 1. the steps, in order

steps = [
    ("01_profile.py",            "profile the raw files"),
    ("02_clean.py",              "clean the data, write data_clean/"),
    ("05_load_duckdb.py",        "load the clean files into duckdb"),
    ("06_run_nna_sql.py",        "nna (sql/03_nna.sql)"),
    ("08_run_aum_sql.py",        "aum (sql/04_aum.sql)"),
    ("09_run_reconciliation.py", "compare with finance and the dashboard"),
    ("10_build_gold.py",         "build and export the gold tables"),
    
]


# 2. run them one by one and stop at the first failure

start = time.time()
for i, (script, what) in enumerate(steps, 1):
    print(f"\n{'#' * 100}\n# [{i}/{len(steps)}] {script} - {what}\n{'#' * 100}", flush=True)
    result = subprocess.run([sys.executable, script], cwd=src)
    if result.returncode != 0:
        sys.exit(f"\nstopped at {script} (exit code {result.returncode}) - fix this step first")

print(f"\nall {len(steps)} steps finished in {time.time() - start:.0f}s, results in outputs/")