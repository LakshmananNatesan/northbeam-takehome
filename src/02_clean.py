# ai use: ai used for the syntax, code style only. the cleaning rules
# (sign from type, duplicate batch, toronto month, fx at month-end, nbus split) are mine
# and checked on the outputs.
"""
02_clean.py - clean the raw files so they are ready for nna and aum

rules for every table:
  - we never delete a row
  - a bad row gets a reason in the 'flags' column
  - transactions and holdings also get use_in_reporting = true/false, decided only from the flags
  - every check writes one line to outputs/data_quality_issues.csv

run:    python src/02_clean.py
output: data_clean/*.csv and outputs/data_quality_issues.csv
"""
import re
import sys
import numpy as np
import pandas as pd
from config import (CLEAN, OUT, FX_PAIR, INFLOW_TYPES, OUTFLOW_TYPES, KNOWN_TYPES,
                    KNOWN_DESCRIPTION_PATTERNS, missing_files,
                    load_raw, to_number, to_date, add_report_month, add_flag)

# stop if a raw file is missing
if missing_files():
    sys.exit(f"Cannot clean: missing raw files {missing_files()}")

# small helpers: issue() logs one line per check, ids() lists example ids,
# parse_numbers() and parse_dates() convert text and flag what fails
issues = []
def issue(table, check, mask_or_n, detail="", action="flag"):
    n = int(mask_or_n.sum()) if hasattr(mask_or_n, "sum") else int(mask_or_n)
    issues.append(dict(table=table, check=check, rows_affected=n, detail=detail, action=action))

def ids(df, mask, col, limit=15):
    vals = df.loc[mask, col].astype(str).unique()
    return ", ".join(vals[:limit]) + (" ..." if len(vals) > limit else "")

def parse_numbers(df, table, cols):
    for c in cols:
        raw = df[c]
        df[c] = to_number(raw)
        bad = df[c].isna() & raw.notna()
        add_flag(df, bad, f"invalid_{c}")
        issue(table, f"invalid number in {c}", bad, ids(df, bad, df.columns[0]), "flag; exclude from reporting")

def parse_dates(df, table, cols, utc=False):
    for c in cols:
        raw = df[c]
        df[c] = to_date(raw, utc=utc)
        bad = df[c].isna() & raw.notna()
        add_flag(df, bad, f"invalid_{c}")
        issue(table, f"invalid date in {c}", bad, ids(df, bad, df.columns[0]), "flag")


# 1. fx rates - keep only usd/cad, one rate per date
fx = load_raw("fx_rates")
fx["flags"] = ""
fx["currency_pair"] = fx["currency_pair"].str.strip().str.upper()
parse_numbers(fx, "fx_rates", ["rate"])
parse_dates(fx, "fx_rates", ["rate_date"])

other_pair = fx["currency_pair"] != FX_PAIR
add_flag(fx, other_pair, "other_currency_pair")
issue("fx_rates", f"pair other than {FX_PAIR}", other_pair, ids(fx, other_pair, "currency_pair"), "not used")

dup_rate = fx.duplicated(["rate_date", "currency_pair"], keep=False)
conflict = dup_rate & fx.groupby(["rate_date", "currency_pair"])["rate"].transform("nunique").gt(1)
add_flag(fx, dup_rate, "duplicate_rate_date")
issue("fx_rates", "more than one rate for a date+pair", dup_rate,
      f"{int(conflict.sum())} rows with conflicting values", "stop if conflicting")
if conflict.any():
    sys.exit("Conflicting FX rates for the same date - resolve before reporting.")

bad_rate = fx["rate"].le(0)
add_flag(fx, bad_rate, "non_positive_rate")
not_eom = fx["rate_date"].notna() & ~fx["rate_date"].dt.is_month_end
add_flag(fx, not_eom, "not_calendar_month_end")
issue("fx_rates", "rate not on calendar month-end", not_eom,
      ids(fx, not_eom, "rate_date"), "as-of join: latest rate on or before each date")

fx["usable"] = fx["flags"].str.replace("not_calendar_month_end;", "", regex=False).eq("")
fx["period"] = fx["rate_date"].dt.to_period("M").astype(str)       # 2026-01
fx_ok = (fx[fx["usable"] & (fx["currency_pair"] == FX_PAIR)]
         .drop_duplicates(["rate_date"]).sort_values("rate_date"))
fx.to_csv(CLEAN / "fx_rates.csv", index=False)

def usdcad_asof(dates):
    # latest usd/cad rate on or before each date (empty if none)
    left = pd.DataFrame({"d": pd.to_datetime(dates).values, "i": np.arange(len(dates))})
    ok = left["d"].notna()
    out = np.full(len(left), np.nan)
    if ok.any():
        m = pd.merge_asof(left[ok].sort_values("d"), fx_ok[["rate_date", "rate"]],
                          left_on="d", right_on="rate_date", direction="backward")
        out[m["i"].to_numpy()] = m["rate"].to_numpy()
    return out


# 2. accounts - joint accounts have one row per holder, so split them
# accounts = one row per account, account_holders = one row per holder
acc = load_raw("accounts")
acc["flags"] = ""
parse_dates(acc, "accounts", ["open_date", "close_date"])

primary_count = acc[acc["ownership"] == "Primary"].groupby("account_number").size()
acc["primary_holders"] = acc["account_number"].map(primary_count).fillna(0).astype(int)
bad_primary = acc["primary_holders"] != 1
add_flag(acc, bad_primary, "not_exactly_one_primary")
issue("accounts", "account without exactly one Primary holder", bad_primary,
      ids(acc, bad_primary, "account_number"), "flag; cannot attribute to one client")

joint = acc["ownership"] == "Joint"
add_flag(acc, joint, "joint_holder_row")
issue("accounts", "joint accounts listed once per holder", joint,
      ids(acc, joint, "account_number"), "split into accounts + account_holders")

closed_no_date = (acc["status"] == "Closed") & acc["close_date"].isna()
open_with_date = (acc["status"] == "Open") & acc["close_date"].notna()
close_before_open = acc["close_date"] < acc["open_date"]
add_flag(acc, closed_no_date, "closed_without_close_date")
add_flag(acc, open_with_date, "open_with_close_date")
add_flag(acc, close_before_open, "close_before_open")
issue("accounts", "closed without close_date", closed_no_date)
issue("accounts", "open but has close_date", open_with_date)
issue("accounts", "close_date before open_date", close_before_open)

holders = acc[["account_number", "client_id", "ownership", "flags"]]
accounts = (acc[acc["ownership"] == "Primary"].drop(columns="ownership")
            .rename(columns={"client_id": "primary_client_id"})
            .drop_duplicates("account_number"))
accounts.to_csv(CLEAN / "accounts.csv", index=False)
holders.to_csv(CLEAN / "account_holders.csv", index=False)


# 3. clients
cl = load_raw("clients")
cl["flags"] = ""
for c in ["full_name", "email", "address_line1", "referral_code"]:
    cl[c] = cl[c].str.strip()
parse_dates(cl, "clients", ["signup_date"])

dup_client = cl.duplicated("client_id", keep=False)
add_flag(cl, dup_client, "duplicate_client_id")
issue("clients", "duplicate client_id", dup_client, ids(cl, dup_client, "client_id"))

# same address written differently ("unit 3", "apt 3", nothing)
cl["address_norm"] = (cl["address_line1"].str.upper()
                      .str.replace(r"\b(UNIT|APT|SUITE)\b\s*\d+", "", regex=True)
                      .str.replace(r"\s+", " ", regex=True).str.strip())
cl["clients_at_same_address"] = cl.groupby("address_norm")["client_id"].transform("count")
shared = cl["clients_at_same_address"] > 1
add_flag(cl, shared, "shared_address")
issue("clients", "multiple clients at one address", shared,
      "some are family/joint, others cluster around referral codes")

alias = cl["email"].str.contains(r"\+\d+@", regex=True, na=False)
add_flag(cl, alias, "email_plus_alias")
issue("clients", "email '+N' alias", alias, "one mailbox can open many accounts")

code_uses = cl["referral_code"].map(cl["referral_code"].value_counts()).fillna(0).astype(int)
cl["referral_code_uses"] = code_uses
heavy = code_uses >= 5
add_flag(cl, heavy, "heavily_used_referral_code")
issue("clients", "referral code used by 5+ clients", heavy, ids(cl, heavy, "referral_code"))

no_acct = ~cl["client_id"].isin(acc["client_id"])
add_flag(cl, no_acct, "no_account")
issue("clients", "client with no account", no_acct, ids(cl, no_acct, "client_id"),
      "keep; excluded from funded counts")
cl.to_csv(CLEAN / "clients.csv", index=False)


# 4. advisor history - find gaps and overlaps between advisors
adv = load_raw("advisor_history")
adv["flags"] = ""
parse_dates(adv, "advisor_history", ["effective_from", "effective_to"])   # empty end date = current advisor
adv = adv.sort_values(["client_id", "effective_from"]).reset_index(drop=True)
adv["next_from"] = adv.groupby("client_id")["effective_from"].shift(-1)  # when the next advisor starts
adv["gap_days"] = (adv["next_from"] - adv["effective_to"]).dt.days - 1

gap = adv["gap_days"] > 0
overlap = adv["gap_days"] < 0
open_not_last = adv["effective_to"].isna() & adv["next_from"].notna()
to_before_from = adv["effective_to"] < adv["effective_from"]
add_flag(adv, gap, "gap_before_next_assignment")
add_flag(adv, overlap | open_not_last, "overlaps_next_assignment")
add_flag(adv, to_before_from, "end_before_start")
issue("advisor_history", "gap between assignments", gap, ids(adv, gap, "client_id"),
      "treat gap days as 'unassigned'")
issue("advisor_history", "overlapping assignments", overlap | open_not_last)
issue("advisor_history", "effective_to before effective_from", to_before_from)
unknown_client = ~adv["client_id"].isin(cl["client_id"])
add_flag(adv, unknown_client, "unknown_client")
issue("advisor_history", "client not in clients.csv", unknown_client)
adv.drop(columns="next_from").to_csv(CLEAN / "advisor_history.csv", index=False)


# 5. holdings
h = load_raw("month_end_holdings")
h["flags"] = ""
parse_numbers(h, "month_end_holdings", ["quantity", "price", "market_value"])
parse_dates(h, "month_end_holdings", ["as_of_date"])

dup_pos = h.duplicated(["as_of_date", "account_number", "symbol"], keep=False)
add_flag(h, dup_pos, "duplicate_position")
issue("month_end_holdings", "duplicate account+symbol+date", dup_pos, action="exclude")

neg = (h["quantity"] < 0) | (h["price"] < 0)
add_flag(h, neg, "negative_qty_or_price")
issue("month_end_holdings", "negative quantity or price", neg)

# (a) market value should be quantity x price
h["mv_recalc"] = (h["quantity"] * h["price"]).round(2)
h["mv_diff"] = (h["market_value"] - h["mv_recalc"]).round(2)
bad_mv = h["mv_diff"].abs() > 1
add_flag(h, bad_mv, "mv_not_qty_x_price")
issue("month_end_holdings", "market_value != qty x price (> $1)", bad_mv)

# (b) big price jumps per fund (a split or a pricing error?)
px = (h.groupby(["symbol", "as_of_date"])["price"].median().rename("px").reset_index()
        .sort_values(["symbol", "as_of_date"]))
px["px_ratio"] = px["px"] / px.groupby("symbol")["px"].shift()
h = h.merge(px[["symbol", "as_of_date", "px_ratio"]], on=["symbol", "as_of_date"], how="left")
jump = (h["px_ratio"] > 3) | (h["px_ratio"] < 1 / 3)
add_flag(h, jump, "symbol_price_jump")
for _, r in px[(px["px_ratio"] > 3) | (px["px_ratio"] < 1 / 3)].iterrows():
    issue("month_end_holdings", "price jump between snapshots", int((jump & (h.symbol == r.symbol)
          & (h.as_of_date == r.as_of_date)).sum()),
          f"{r['symbol']} on {r['as_of_date'].date()} ratio {r['px_ratio']:.3f}",
          "split or pricing error? compare quantities (see sql/04_aum.sql)")

# (c) units now / units last month (empty if there was no last month)
h = h.sort_values(["account_number", "symbol", "as_of_date"]).reset_index(drop=True)
h["prev_qty"] = h.groupby(["account_number", "symbol"])["quantity"].shift()
h["qty_ratio"] = np.where(h["prev_qty"] > 0, h["quantity"] / h["prev_qty"], np.nan)

# (d) fx rate on or before the snapshot date
h["fx_rate"] = np.where(h["currency"] == "CAD", 1.0, np.nan)
usd = h["currency"] == "USD"
h.loc[usd, "fx_rate"] = usdcad_asof(h.loc[usd, "as_of_date"])
no_fx = h["fx_rate"].isna()
add_flag(h, no_fx & ~h["currency"].isin(["CAD", "USD"]), "unsupported_currency")
add_flag(h, no_fx, "missing_fx_rate")
issue("month_end_holdings", "no FX rate (or unsupported currency)", no_fx, action="exclude")
h["market_value_cad"] = (h["market_value"] * h["fx_rate"]).round(2)

# (e) account checks: unknown, closed or not yet open
h = h.merge(accounts[["account_number", "status", "open_date", "close_date"]],
            on="account_number", how="left")
unknown_acct = h["status"].isna()
add_flag(h, unknown_acct, "unknown_account")
issue("month_end_holdings", "account not in accounts.csv", unknown_acct, action="exclude")
after_close = h["close_date"].notna() & (h["as_of_date"] > h["close_date"])
before_open = h["open_date"].notna() & (h["as_of_date"] < h["open_date"])
add_flag(h, after_close, "after_account_close")
add_flag(h, before_open, "before_account_open")
issue("month_end_holdings", "holding after account close", after_close)
issue("month_end_holdings", "holding before account open", before_open)

h["use_in_reporting"] = ~h["flags"].str.contains(
    "invalid_|duplicate_position|missing_fx_rate|unknown_account")
h.to_csv(CLEAN / "month_end_holdings.csv", index=False)


# 6. transactions
t = load_raw("transactions")
t["flags"] = ""
t["txn_type"] = t["txn_type"].str.strip().str.upper()
t["currency"] = t["currency"].str.strip().str.upper()
parse_numbers(t, "transactions", ["amount"])
parse_dates(t, "transactions", ["txn_ts", "loaded_at"], utc=True)

# (a) same txn_id loaded twice - keep the first load
t = t.sort_values(["txn_id", "loaded_at"]).reset_index(drop=True)
t["is_duplicate_load"] = t.duplicated("txn_id", keep="first")
# if the copies have different content, that is worse, so drop all of them
content_cols = ["account_number", "txn_type", "txn_ts", "amount", "currency"]
differs = t.groupby("txn_id")[content_cols].transform("nunique").gt(1).any(axis=1)
add_flag(t, t["is_duplicate_load"], "duplicate_load")
add_flag(t, differs, "txn_id_conflicting_content")
issue("transactions", "same txn_id loaded twice", t["is_duplicate_load"],
      ids(t, t["is_duplicate_load"], "batch_id"), "keep first load, exclude later copies")
issue("transactions", "same txn_id with DIFFERENT content", differs, ids(t, differs, "txn_id"),
      "exclude all copies; raise with source system")

# (b) test rows
is_test = (t["account_number"].str.startswith("TEST", na=False)
           | t["description"].str.contains("QA test", case=False, na=False))
add_flag(t, is_test, "test_record")
issue("transactions", "QA test records", is_test, ids(t, is_test, "txn_id"), "exclude")

# (c) account not in accounts
orphan = ~t["account_number"].isin(accounts["account_number"]) & ~is_test
add_flag(t, orphan, "unknown_account")
issue("transactions", "account not in accounts.csv", orphan,
      ids(t, orphan, "account_number"), "exclude, raise with Ops")

# (d) type must be one we know
unknown_type = ~t["txn_type"].isin(KNOWN_TYPES)
add_flag(t, unknown_type, "unknown_txn_type")
issue("transactions", "unknown txn_type", unknown_type, ids(t, unknown_type, "txn_type"),
      "exclude until meaning is confirmed")

# (e) set the sign from the type (deposits +, withdrawals -)
t["signed_amount"] = t["amount"]
t.loc[t["txn_type"].isin(INFLOW_TYPES), "signed_amount"] = t["amount"].abs()
t.loc[t["txn_type"].isin(OUTFLOW_TYPES), "signed_amount"] = -t["amount"].abs()
flipped = t["signed_amount"].ne(t["amount"]) & t["amount"].notna()
to_neg = flipped & (t["signed_amount"] < 0)
to_pos = flipped & (t["signed_amount"] > 0)
add_flag(t, flipped, "sign_corrected")
issue("transactions", "outflow stored positive -> made negative", to_neg,
      ids(t, to_neg, "txn_type"), "sign derived from txn_type")
issue("transactions", "inflow stored negative -> made positive", to_pos,
      ids(t, to_pos, "txn_type"), "sign derived from txn_type")
itr_zero = t["txn_type"].isin(["ITR"]) & t["amount"].eq(0)
add_flag(t, itr_zero, "zero_internal_transfer")

# (f) report month in toronto time
t = add_report_month(t, "txn_ts")             # adds txn_ts_local, report_month, utc_month
shifted = t["report_month"] != t["utc_month"]
add_flag(t, shifted, "month_differs_utc_vs_toronto")
issue("transactions", "month differs UTC vs Toronto", shifted, ids(t, shifted, "txn_id"),
      "report on Toronto local date")

# (g) loaded in a later month than it happened
t["loaded_month_local"] = t["loaded_at"].dt.tz_convert("America/Toronto").dt.strftime("%Y-%m")
late = t["loaded_month_local"] > t["report_month"]
add_flag(t, late, "late_arriving")
issue("transactions", "loaded after its month ended", late,
      "a report run on day 1 misses these", "re-run after loads complete")

# (h) usd uses the month-end rate of the report month, no rate = excluded
rate_by_month = dict(zip(fx_ok["period"], fx_ok["rate"]))
t["fx_rate"] = np.where(t["currency"] == "CAD", 1.0, np.nan)
usd = t["currency"] == "USD"
t.loc[usd, "fx_rate"] = t.loc[usd, "report_month"].map(rate_by_month)
t["fx_valid"] = t["fx_rate"].notna()
add_flag(t, ~t["currency"].isin(["CAD", "USD"]), "unsupported_currency")
add_flag(t, ~t["fx_valid"], "missing_fx_rate")
issue("transactions", "no FX rate for txn month (or unsupported currency)", ~t["fx_valid"],
      ids(t, ~t["fx_valid"], "txn_id"), "exclude from CAD reporting")
t["amount_cad"] = (t["signed_amount"] * t["fx_rate"]).round(2)

# (i) other firm name for transfers ("HARBOURLINE WEALTH INC" -> "HARBOURLINE WEALTH")
cp = t["description"].str.extract(r"(?:from:|recv inst:)\s*(.+)$")[0]
t["counterparty"] = (cp.str.upper().str.replace(r"\b(INC|PARTNERS|LTD|CORP)\.?$", "", regex=True)
                       .str.strip())

# (j) each internal transfer needs exactly one matching other side
itr = t[(t["txn_type"] == "ITR") & ~t["is_duplicate_load"]]
def pair_status(r):
    rel = r["related_txn_id"]
    if pd.isna(rel):
        return "no_related_id"
    cand = itr[itr["txn_id"] == rel]
    if len(cand) != 1:
        return "counterpart_missing" if len(cand) == 0 else "counterpart_ambiguous"
    c = cand.iloc[0]
    if c["related_txn_id"] != r["txn_id"]:
        return "not_mutual"
    if abs(c["amount"] + r["amount"]) > 0.01 or c["currency"] != r["currency"]:
        return "amounts_dont_offset"
    if c["account_number"] == r["account_number"]:
        return "same_account"
    return "ok"
t["itr_pair_status"] = ""
t.loc[itr.index, "itr_pair_status"] = itr.apply(pair_status, axis=1)
bad_pair = t["itr_pair_status"].ne("") & t["itr_pair_status"].ne("ok")
add_flag(t, bad_pair, "itr_unpaired")
issue("transactions", "internal transfer without one valid counterpart", bad_pair,
      ids(t, bad_pair, "txn_id"), "flag; check if it is really external")

# (k) transactions after the account closed
t = t.merge(accounts[["account_number", "close_date"]], on="account_number", how="left")
local_day = t["txn_ts_local"].dt.tz_localize(None).dt.normalize()
post_close = t["close_date"].notna() & (local_day > t["close_date"])
add_flag(t, post_close, "after_account_close")
issue("transactions", "transaction after account close", post_close,
      ids(t, post_close, "txn_id"), "flag; confirm with Ops (fees on closed accounts?)")

# (l) referral bonus is northbeam money, not client money
add_flag(t, t["txn_type"] == "BON", "referral_bonus")

# (m) descriptions that look unusual (only flagged, never used to decide anything)
known = re.compile("|".join(KNOWN_DESCRIPTION_PATTERNS))
odd = ~t["description"].fillna("").str.match(known)
add_flag(t, odd, "nonstandard_description")
issue("transactions", "description matches no expected pattern", odd,
      ids(t, odd, "txn_id"), "manual review; does not change classification")

# (n) txn ids much higher than the ids loaded around the same time
# ids go up in load order, so compare each id with the median of its 20 neighbours
# normal difference here is under ~800, the odd ones are over 1,300, so 1,000 is the limit
oos_threshold = 1000
s = t[~t["is_duplicate_load"]][["txn_id", "loaded_at"]].copy()
s["id_num"] = pd.to_numeric(s["txn_id"].str.extract(r"(\d+)")[0], errors="coerce")
s = s.sort_values("loaded_at").reset_index(drop=True)
neigh_median = [s["id_num"].iloc[max(0, i - 10):i + 11].drop(i).median() for i in range(len(s))]
s["id_above_neighbours"] = s["id_num"] - neigh_median
oos_ids = set(s.loc[s["id_above_neighbours"] > oos_threshold, "txn_id"])
oos = t["txn_id"].isin(oos_ids)
add_flag(t, oos, "out_of_sequence_id")
issue("transactions", "txn_id out of sequence (possible back-dated / manual entry)", oos,
      ids(t, oos, "txn_id"), "flag; confirm origin with Ops")

# (o) internal transfers between two different clients (family moves)
# no effect on firm nna, but real money in/out for each client and advisor
itr_ok = t[(t["txn_type"] == "ITR") & (t["itr_pair_status"] == "ok")]
owner = accounts.set_index("account_number")["primary_client_id"]
other_leg_acct = itr_ok.set_index("txn_id")["account_number"]
cross = pd.Series(False, index=t.index)
for i, r in itr_ok.iterrows():
    other = other_leg_acct.get(r["related_txn_id"])
    if other is not None and owner.get(other) != owner.get(r["account_number"]):
        cross.loc[i] = True
add_flag(t, cross, "cross_client_transfer")
issue("transactions", "internal transfer between different clients", cross,
      ids(t, cross, "txn_id"), "neutral for firm NNA; counts at client/advisor level")

# use_in_reporting comes only from these flags
exclude = ("duplicate_load|txn_id_conflicting_content|test_record|unknown_account|"
           "unknown_txn_type|missing_fx_rate|unsupported_currency|invalid_")
t["use_in_reporting"] = ~t["flags"].str.contains(exclude)

t = t.sort_values("txn_ts").reset_index(drop=True)
t.to_csv(CLEAN / "transactions.csv", index=False)


# 7. leadership kpis - the numbers we test, only converted to numbers
k = load_raw("leadership_kpis")
k["flags"] = ""
parse_numbers(k, "leadership_kpis", ["value"])
k.to_csv(CLEAN / "leadership_kpis.csv", index=False)


# 8. save the issue log and print a short summary
log = pd.DataFrame(issues)
log.to_csv(OUT / "data_quality_issues.csv", index=False)
pd.set_option("display.width", 160, "display.max_colwidth", 60)
print(log[log.rows_affected > 0][["table", "check", "rows_affected"]].to_string(index=False))
print(f"\n{len(t)} transactions: {int(t['use_in_reporting'].sum())} used in reporting, "
      f"{int((~t['use_in_reporting']).sum())} excluded")
print(f"clean files saved to {CLEAN}\nissue log saved to {OUT / 'data_quality_issues.csv'}")
