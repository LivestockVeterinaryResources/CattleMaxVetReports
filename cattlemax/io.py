"""Reading the export and writing silver tables (port of R/common.R + the
conversions in R/wrangle_animals.R).

GOLDEN RULE 5. Read with a real quoted parser, EVERY COLUMN AS TEXT, and treat
ONLY "" as missing - never the text "NA" (a sale ticket's invoice is literally
"NA"). pandas' defaults break both halves of that rule, so the reader below
turns every default off and does the two jobs explicitly.

The R reader (readr) also TRIMS surrounding spaces/tabs from every field,
quoted or not, so " 5" reads as "5" and a field of only spaces reads as
missing. Every herd tested has such fields, so this is replicated exactly.

The parsers below reproduce what R accepted, verified case by case against R
4.5 (2026-12-21) - a value R converted must convert here, and a value R
flagged as unparsed must be flagged here, or parity fails.
"""
from __future__ import annotations

import csv
import datetime as dt
import math
import re
from pathlib import Path

import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq

EPOCH = dt.date(1970, 1, 1)
_TRIM = " \t"


# ---------------------------------------------------------------------------
# the raw read
# ---------------------------------------------------------------------------
def read_export_csv(path: str | Path) -> tuple[list[str], dict[str, list]]:
    """Read one export CSV. Returns (column names in file order, {name: values}).

    Values are str or None. Only an empty (after trimming) field is None.
    Duplicate column names keep the FIRST occurrence in the dict (as R's
    df[[name]] does); the name list keeps them all.
    """
    p = Path(path)
    if not p.is_file():
        raise FileNotFoundError(f"missing export file: {p}")
    df = pd.read_csv(p, header=None, dtype=object, keep_default_na=False,
                     na_filter=False, encoding="utf-8-sig", skip_blank_lines=True)
    if df.empty:
        return [], {}
    names = [str(v) for v in df.iloc[0].tolist()]
    body = df.iloc[1:]
    cols: dict[str, list] = {}
    for j, name in enumerate(names):
        if name in cols:
            continue
        out = []
        for v in body.iloc[:, j].tolist():
            s = v.strip(_TRIM) if isinstance(v, str) else ""
            out.append(s if s != "" else None)
        cols[name] = out
    return names, cols


def read_header(path: str | Path) -> list[str]:
    """Just the column names of a CSV ([] if unreadable)."""
    try:
        with open(path, newline="", encoding="utf-8-sig") as fh:
            return next(csv.reader(fh), [])
    except (OSError, UnicodeDecodeError, csv.Error):
        return []


# ---------------------------------------------------------------------------
# typed conversion - deliberate and strict; a failure is flagged, never fixed
# ---------------------------------------------------------------------------
_DEC = re.compile(r"[+-]?(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?")
_HEX = re.compile(r"[+-]?0[xX][0-9a-fA-F]+")
_DATE = re.compile(r"(\d{4})-(\d{1,2})-(\d{1,2})")
_DTTM = re.compile(r"(\d{4})-(\d{1,2})-(\d{1,2}) (\d{1,2}):(\d{1,2}):(\d{1,2}) ([+-])(\d{2})(\d{2})")


def to_number(s: str | None) -> float | None:
    """R's as.numeric: strict. "1,234" and "12 lb" fail; "1_000" fails (Python's
    float() would accept it - R does not). Hex, Inf and exponents pass, as in R."""
    if s is None:
        return None
    t = s.strip(" \t\n\r\f\v")
    if _DEC.fullmatch(t):
        return float(t)
    if _HEX.fullmatch(t):
        return float(int(t, 16))
    low = t.lower().lstrip("+-")
    if low in ("inf", "infinity"):
        return -math.inf if t.startswith("-") else math.inf
    if low == "nan":
        return math.nan          # stored as NaN, but counts as unparsed (is.na(NaN) in R)
    return None


def to_integer(s: str | None) -> int | None:
    """R's as.integer after as.numeric: 2.5 is not an integer - fail it."""
    v = to_number(s)
    if v is None or math.isnan(v) or math.isinf(v) or v != math.floor(v):
        return None
    if abs(v) > 2147483647:      # outside R's integer range -> NA
        return None
    return int(v)


def to_date(s: str | None) -> dt.date | None:
    """readr::parse_date(format = "%Y-%m-%d"): 4-digit year, 1-2 digit month/day,
    a real calendar date. A value carrying a time FAILS rather than being
    truncated - a truncation could move a calving date."""
    if s is None:
        return None
    m = _DATE.fullmatch(s.strip(_TRIM))
    if not m:
        return None
    try:
        return dt.date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
    except ValueError:
        return None


def to_datetime_utc(s: str | None) -> dt.datetime | None:
    """"%Y-%m-%d %H:%M:%S %z" -> the instant, in UTC (LVR 2026-08-15)."""
    if s is None:
        return None
    m = _DTTM.fullmatch(s.strip(_TRIM))
    if not m:
        return None
    y, mo, d, h, mi, se, sign, oh, om = m.groups()
    try:
        local = dt.datetime(int(y), int(mo), int(d), int(h), int(mi), int(se))
    except ValueError:
        return None
    off = dt.timedelta(hours=int(oh), minutes=int(om))
    utc = local - off if sign == "+" else local + off
    return utc.replace(tzinfo=dt.timezone.utc)


def to_boolean(s: str | None) -> bool | None:
    """"true"/"false" only. Anything else fails rather than guessing."""
    return True if s == "true" else False if s == "false" else None


def date_to_days(d: dt.date | None) -> float:
    return math.nan if d is None else float((d - EPOCH).days)


def days_to_date(x: float) -> dt.date:
    return EPOCH + dt.timedelta(days=int(x))


# ---------------------------------------------------------------------------
# silver tables
# ---------------------------------------------------------------------------
def _csv_cell(v) -> tuple[str, bool]:
    """(text, quote?) in the style of R's write.csv."""
    if v is None:
        return "", False
    if isinstance(v, bool):
        return ("TRUE" if v else "FALSE"), False
    if isinstance(v, float):
        if math.isnan(v):
            return "NaN", False
        if math.isinf(v):
            return ("Inf" if v > 0 else "-Inf"), False
        return format(v, ".15g"), False
    if isinstance(v, int):
        return str(v), False
    if isinstance(v, dt.datetime):
        return v.astimezone(dt.timezone.utc).strftime("%Y-%m-%d %H:%M:%S"), False
    if isinstance(v, dt.date):
        return v.isoformat(), False
    return str(v), True


def write_csv_twin(table: pa.Table, path: Path) -> None:
    """A CSV copy for eyeballing (and for the ledger's accumulate-by-CSV)."""
    cols = [table.column(i).to_pylist() for i in range(table.num_columns)]
    with open(path, "w", newline="", encoding="utf-8") as fh:
        fh.write(",".join('"' + n.replace('"', '""') + '"' for n in table.column_names) + "\n")
        for r in range(table.num_rows):
            cells = []
            for c in cols:
                text, q = _csv_cell(c[r])
                cells.append('"' + text.replace('"', '""') + '"' if q else text)
            fh.write(",".join(cells) + "\n")


def write_silver(table: pa.Table, silver_dir: Path, name: str, csv_twin: bool = True) -> Path:
    fp = Path(silver_dir) / f"{name}.parquet"
    pq.write_table(table, fp, compression="snappy")
    print("WROTE", fp, f"({fp.stat().st_size / 1024:.0f} KB)")
    if csv_twin:
        write_csv_twin(table, Path(silver_dir) / f"{name}.csv")
    print(" rows:", table.num_rows, " cols:", table.num_columns)
    return fp


def read_silver(silver_dir: Path, name: str) -> pa.Table:
    fp = Path(silver_dir) / f"{name}.parquet"
    if not fp.is_file():
        raise FileNotFoundError(f"silver table not built yet: {fp}\n"
                                "Run the build steps in order (python -m cattlemax.pipeline).")
    return pq.read_table(fp, memory_map=False)
