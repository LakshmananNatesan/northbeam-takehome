"""
01_profile.py - look at the raw data before we change anything

it answers: are all the files and columns there, how big is each file, where are the nulls,
which numbers and dates do not parse, is one row what we think it is, and do the tables link up

run:    python src/01_profile.py
output: outputs/profile_report.txt (the report to read)
        outputs/data_profiling_report.csv (one row per table and column)
"""
import io
import pandas as pd
from config import (RAW, OUT, EXPECTED_COLUMNS, NUMERIC_COLUMNS, DATE_COLUMNS,
                    CANDIDATE_KEYS, FLOW_METRICS, STOCK_METRICS,
                    MissingInputError, load_raw, to_number, to_date)

# log() prints a line and also keeps it for the report file
buf = io.StringIO()
def log(*a):
    print(*a)
    print(*a, file=buf)


# 0. load every file, list what is missing instead of crashing
dfs, problems = {}, []
for name in EXPECTED_COLUMNS:
    try:
        dfs[name] = load_raw(name)
    except MissingInputError as e:
        problems.append(str(e))
log("=" * 70)
log("input check")
log("all files and columns present" if not problems else "\n".join(problems))


# 1. profile every column: nulls, distinct values, bad values, min and max
rows = []
for name, df in dfs.items():
    for col in df.columns:
        s = df[col]
        r = dict(table=name, column=col, rows=len(df), nulls=int(s.isna().sum()),
                 distinct=int(s.nunique()), example=s.dropna().iloc[0] if s.notna().any() else "")
        if col in NUMERIC_COLUMNS.get(name, []):
            num = to_number(s)
            r.update(kind="numeric", invalid=int((num.isna() & s.notna()).sum()),
                     min=num.min(), max=num.max())
        elif col in DATE_COLUMNS.get(name, []):
            d = to_date(s, utc=(name == "transactions"))
            r.update(kind="date", invalid=int((d.isna() & s.notna()).sum()),
                     min=d.min(), max=d.max())   # min and max on real dates, not text
        else:
            r.update(kind="text", invalid=0, min=None, max=None)
        rows.append(r)
profile = pd.DataFrame(rows)

for name, df in dfs.items():
    p = profile[profile.table == name]
    log("=" * 70)
    log(f"{name}: {len(df)} rows x {df.shape[1]} cols")
    log(p[["column", "kind", "nulls", "distinct", "invalid", "min", "max"]].to_string(index=False))
    bad = p[p.invalid > 0]
    for _, r in bad.iterrows():   # show the bad values
        s = df[r["column"]]
        parsed = to_number(s) if r["kind"] == "numeric" else to_date(s, utc=(name == "transactions"))
        log(f"  invalid {r['column']} values:", s[parsed.isna() & s.notna()].unique()[:10].tolist())


# 2. grain: is the key really unique (one row per thing)?
log("=" * 70)
log("grain / key check")
for name, key in CANDIDATE_KEYS.items():
    if name not in dfs:
        continue
    df = dfs[name]
    dup = df.duplicated(subset=key, keep=False)
    status = "unique -> confirmed grain" if not dup.any() else f"{dup.sum()} rows share a key"
    log(f"{name:20s} key={key}: {status}")
    if dup.any():
        log(df[dup].sort_values(key).head(6).to_string(index=False))

if "accounts" in dfs:
    a = dfs["accounts"]
    n = a.groupby("account_number").size()
    log(f"\naccounts: {(n > 1).sum()} account_numbers appear on more than one row "
        "(account_number alone is not a unique key)")
    log("ownership values:", a["ownership"].value_counts().to_dict())
    primaries = a[a["ownership"] == "Primary"].groupby("account_number").size()
    log("accounts without exactly one Primary holder:",
        sorted(set(n.index) - set(primaries[primaries == 1].index)))


# 3. the values that matter for money: types, signs, currencies, duplicate ids
if "transactions" in dfs:
    t = dfs["transactions"].copy()
    t["amount_num"] = to_number(t["amount"])
    log("=" * 70)
    log("txn_type counts:\n" + t["txn_type"].value_counts().to_string())
    log("\nsign by type (raw):")
    sign = pd.cut(t["amount_num"], [-float("inf"), -1e-9, 1e-9, float("inf")],
                  labels=["negative", "zero", "positive"])
    log(pd.crosstab(t["txn_type"], sign).to_string())
    log("\ncurrency:\n" + t["currency"].value_counts().to_string())
    dups = t[t.duplicated("txn_id", keep=False)]
    log(f"\ntxn_ids appearing more than once: {dups['txn_id'].nunique()} ids, {len(dups)} rows")
    if len(dups):
        log("batches involved:", sorted(dups["batch_id"].unique()))

if "fx_rates" in dfs:
    log("\nfx currency pairs:", dfs["fx_rates"]["currency_pair"].value_counts().to_dict())


# 4. links: does every id find its row in the other table?
log("=" * 70)
log("links between tables")
def check(child, ccol, parent, pcol):
    if child in dfs and parent in dfs:
        orphans = sorted(set(dfs[child][ccol].dropna()) - set(dfs[parent][pcol]))
        log(f"{child}.{ccol} not in {parent}.{pcol}: {orphans if orphans else 'none'}")
check("transactions", "account_number", "accounts", "account_number")
check("month_end_holdings", "account_number", "accounts", "account_number")
check("accounts", "client_id", "clients", "client_id")
check("advisor_history", "client_id", "clients", "client_id")
if "clients" in dfs and "accounts" in dfs:
    log("clients with no account:",
        sorted(set(dfs["clients"]["client_id"]) - set(dfs["accounts"]["client_id"])))


# 5. the longest descriptions
# we only read this text, we never act on what it says
if "transactions" in dfs:
    t["desc_len"] = t["description"].fillna("").str.len()
    log("=" * 70)
    log("longest descriptions (only for reading)")
    for _, r in t.nlargest(5, "desc_len").iterrows():
        log(f"  {r['txn_id']} {r['txn_type']} len={r['desc_len']}: {r['description'][:120]}")


# 6. does the kpi file add up by itself?
# only flow metrics (money in and out) can be checked as quarter = sum of its months
# stock metrics (aum, average balance) are a value on one day, so a quarter is its last month-end, not a sum
if "leadership_kpis" in dfs:
    k = dfs["leadership_kpis"].copy()
    k["value"] = to_number(k["value"])
    log("=" * 70)
    log("kpi check: does each quarter = the sum of its months?")

    unknown = sorted(set(k["metric"]) - FLOW_METRICS - STOCK_METRICS)
    if unknown:
        log(f"  metrics not classified as flow or stock (skipped): {unknown}")
    log(f"  skipped as point-in-time (stock): {sorted(set(k['metric']) & STOCK_METRICS)}")

    for (metric, source), g in k.groupby(["metric", "source"]):
        if metric not in FLOW_METRICS:
            continue
        months = g[g["period"].str.match(r"^\d{4}-\d{2}$")]
        quarters = g[g["period"].str.match(r"^\d{4}-Q\d$")]
        if months.empty:
            continue
        mq = pd.PeriodIndex(months["period"], freq="M").asfreq("Q").strftime("%Y-Q%q")
        month_sum = months.groupby(mq.values)["value"].sum().round(2)

        for _, q in quarters.iterrows():
            calc = month_sum.get(q["period"])
            calc_txt = "n/a (no monthly rows)" if calc is None else f"{calc:,.2f}"
            diff = None if calc is None else round(q["value"] - calc, 2)
            log(f"  {metric} / {source} {q['period']}: reported {q['value']:,.2f} "
                f"vs sum of months {calc_txt} -> diff {diff}")

        missing_q = sorted(set(month_sum.index) - set(quarters["period"]))
        if missing_q:
            log(f"  {metric} / {source}: no quarterly figure reported for {missing_q} "
                f"(sum of months = {[f'{month_sum[x]:,.2f}' for x in missing_q]})")


# 7. txn ids out of order
# ids go up in load order, so compare each id with the median of its 20 neighbours
# a much higher id was made later and dated back
if "transactions" in dfs:
    s = t.drop_duplicates("txn_id").copy()
    s["id_num"] = pd.to_numeric(s["txn_id"].str.extract(r"(\d+)")[0], errors="coerce")
    s["loaded"] = to_date(s["loaded_at"], utc=True)
    s = s.sort_values("loaded").reset_index(drop=True)
    s["id_above_neighbours"] = s["id_num"] - [
        s["id_num"].iloc[max(0, i - 10):i + 11].drop(i).median() for i in range(len(s))]
    log("=" * 70)
    log("txn ids much higher than their neighbours")
    log(s.nlargest(8, "id_above_neighbours")[["txn_id", "account_number", "txn_type", "txn_ts",
        "amount", "id_above_neighbours"]].to_string(index=False))
    log("(02_clean.py flags gaps > 1,000 as 'out_of_sequence_id')")


# 8. save the report
profile.to_csv(OUT / "data_profiling_report.csv", index=False)
(OUT / "profile_report.txt").write_text(buf.getvalue(), encoding="utf-8")
print(f"\nsaved to {OUT / 'profile_report.txt'}\nand {OUT / 'data_profiling_report.csv'}")