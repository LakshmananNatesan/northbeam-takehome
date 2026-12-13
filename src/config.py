"""
config.py - shared paths, business rules, expected schemas and small helpers.

Keeping the rules in ONE place means that when the panel asks
"what counts as NNA?", you can point to a single file.
"""
from pathlib import Path
import pandas as pd

# ---------------------------------------------------------------
# Paths  (project root = folder containing src/, data_raw/, data_clean/)
# ---------------------------------------------------------------
ROOT = Path(__file__).resolve().parent.parent
RAW = ROOT / "data_raw"
CLEAN = ROOT / "data_clean"
OUT = ROOT / "outputs"
CLEAN.mkdir(exist_ok=True)
OUT.mkdir(exist_ok=True)

# ---------------------------------------------------------------
# Reporting conventions
# ---------------------------------------------------------------
REPORT_TZ = "America/Toronto"   # timestamps arrive in UTC; Northbeam reports in Toronto time
REPORT_CCY = "CAD"
FX_PAIR = "USD/CAD"             # quoted as CAD per 1 USD
REPORT_START = "2025-10"
REPORT_END = "2026-03"

# ---------------------------------------------------------------
# Expected schema: file -> required columns
# Scripts check these BEFORE using any column, and stop with a clear message.
# ---------------------------------------------------------------
EXPECTED_COLUMNS = {
    "accounts": ["account_number", "client_id", "ownership", "account_type",
                 "currency", "open_date", "status", "close_date"],
    "advisor_history": ["client_id", "advisor_id", "advisor_name",
                        "effective_from", "effective_to"],
    "clients": ["client_id", "full_name", "email", "address_line1", "postal_code",
                "province_state", "country", "signup_date", "service_tier", "referral_code"],
    "fx_rates": ["rate_date", "currency_pair", "rate"],
    "leadership_kpis": ["metric", "period", "value", "source", "comment"],
    "month_end_holdings": ["as_of_date", "account_number", "symbol", "quantity",
                           "price", "currency", "market_value"],
    "transactions": ["txn_id", "account_number", "txn_type", "txn_ts", "amount", "currency",
                     "description", "related_txn_id", "batch_id", "loaded_at"],
}

# Columns that must be numbers / dates (validated, never blindly cast)
NUMERIC_COLUMNS = {
    "fx_rates": ["rate"],
    "leadership_kpis": ["value"],
    "month_end_holdings": ["quantity", "price", "market_value"],
    "transactions": ["amount"],
}
DATE_COLUMNS = {
    "accounts": ["open_date", "close_date"],
    "advisor_history": ["effective_from", "effective_to"],
    "clients": ["signup_date"],
    "fx_rates": ["rate_date"],
    "month_end_holdings": ["as_of_date"],
    "transactions": ["txn_ts", "loaded_at"],
}

# Candidate keys = the grain we EXPECT. Profiling tests them; they are not assumed.
CANDIDATE_KEYS = {
    "accounts": ["account_number", "client_id"],   # joint accounts -> 1 row per holder
    "advisor_history": ["client_id", "effective_from"],
    "clients": ["client_id"],
    "fx_rates": ["rate_date", "currency_pair"],
    "leadership_kpis": ["metric", "period", "source"],
    "month_end_holdings": ["as_of_date", "account_number", "symbol"],
    "transactions": ["txn_id"],
}

# ---------------------------------------------------------------
# Transaction rules
# The raw file is NOT consistent on signs (e.g. TFO stored positive),
# so the sign comes from the type, never from the raw amount.
# ---------------------------------------------------------------
INFLOW_TYPES = {"DEP", "TFI", "DIV", "BON"}
OUTFLOW_TYPES = {"WDR", "TFO", "FEE"}
INTERNAL_TYPES = {"ITR"}               # sign kept as-is (+ receiving leg / - sending leg)
KNOWN_TYPES = INFLOW_TYPES | OUTFLOW_TYPES | INTERNAL_TYPES
# Any other type -> flagged 'unknown_txn_type' and excluded until its meaning is confirmed.

# Net New Assets = external client money only
#   DEP deposit | WDR withdrawal | TFI ATON in | TFO ATON out      -> included
#   ITR internal move between Northbeam accounts (nets to zero)    -> excluded
#   DIV income, FEE advisory fee (investment result / revenue)     -> excluded (part of AUM change)
#   BON referral bonus (Northbeam's own marketing money)           -> excluded
NNA_TYPES = {"DEP", "WDR", "TFI", "TFO"}
GROSS_TYPES = {"DEP", "TFI"}           # gross new money = external inflows only

# Description patterns we EXPECT. Anything else is flagged for manual review.
# Free text is untrusted: it never changes how a transaction is classified.
KNOWN_DESCRIPTION_PATTERNS = [
    r"^PAD deposit$",
    r"^e-Transfer deposit$",
    r"^Bill payment deposit$",
    r"^RRSP contribution$",
    r"^Client withdrawal - (e-Transfer|EFT)$",
    r"^ATON IN - from: .+$",
    r"^ATON OUT - recv inst: .+$",
    r"^Internal transfer (to|from) NB-\d{4}-[A-Z]{2}$",
    r"^Distribution$",
    r"^Quarterly advisory fee$",
    r"^Referral bonus [A-Z0-9-]+$",
    r"^QA test - ignore$",
]

# KPI metric types: flows add up over time, stocks are a level at a point in time
FLOW_METRICS = {"Gross new money", "Net new assets"}
STOCK_METRICS = {"AUM", "Average balance per funded account"}
# ---------------------------------------------------------------
# Helpers used by every script
# ---------------------------------------------------------------
class MissingInputError(Exception):
    pass


def missing_files():
    """Names of expected raw files that are not on disk."""
    return [n for n in EXPECTED_COLUMNS if not (RAW / f"{n}.csv").exists()]


def load_raw(name):
    """Read a raw CSV as text, after checking the file and its columns exist.
    Everything stays a string here; numbers and dates are parsed explicitly later."""
    path = RAW / f"{name}.csv"
    if not path.exists():
        raise MissingInputError(f"Missing file: {path}")
    df = pd.read_csv(path, dtype=str, keep_default_na=False, na_values=[""], encoding="utf-8")
    df.columns = df.columns.str.strip().str.lower()
    missing = [c for c in EXPECTED_COLUMNS[name] if c not in df.columns]
    if missing:
        raise MissingInputError(f"{name}.csv is missing columns {missing}; found {list(df.columns)}")
    return df


def to_number(s):
    """Text -> float. Bad values become NaN (reported by the caller) instead of crashing."""
    return pd.to_numeric(s.str.replace(",", "", regex=False).str.strip(), errors="coerce")


def to_date(s, utc=False):
    """Text -> datetime. Unparseable values become NaT (reported by the caller)."""
    return pd.to_datetime(s, errors="coerce", utc=utc)


def add_report_month(df, ts_col):
    """UTC timestamp column -> Toronto local time + reporting month (DST-aware)."""
    ts_utc = pd.to_datetime(df[ts_col], utc=True, errors="coerce")     # parse as UTC
    df[ts_col + "_local"] = ts_utc.dt.tz_convert(REPORT_TZ)            # convert to Toronto
    df["report_month"] = df[ts_col + "_local"].dt.strftime("%Y-%m")    # month in Toronto time
    df["utc_month"] = ts_utc.dt.strftime("%Y-%m")                      # kept to show the difference
    return df


def add_flag(df, mask, text, col="flags"):
    """Append a reason to the row-level flag column for rows where mask is True."""
    if col not in df.columns:
        df[col] = ""
    mask = pd.Series(mask, index=df.index).fillna(False).astype(bool)
    df.loc[mask, col] = df.loc[mask, col] + text + ";"
    return df
