"""EXCLUSIONS LEDGER (port of R/exclusions.R).

Standing rule (LVR, 2026-08-14): nothing is ever silently discarded. If a
record falls out of a table or a report, it is recorded here with what it was,
why it went, and how many. A report that excludes records without naming them
is not finished.

    from cattlemax import exclusions as ex
    ex.reset()
    ex.add("calves.parquet", "status == Reference ...", n_records=12, n_animals=12,
           detail="...", recoverable=True)
    ex.write(cfg.silver)

The ledger accumulates across build steps through its CSV twin: each step
replaces only its own table's rows.
"""
from __future__ import annotations

import datetime as dt
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq

from .io import read_export_csv, write_csv_twin

_ROWS: list[dict] = []

SCHEMA = pa.schema([
    ("table", pa.string()), ("reason", pa.string()),
    ("n_records", pa.int64()), ("n_animals", pa.int64()),
    ("detail", pa.string()), ("recoverable", pa.bool_()),
    ("recorded", pa.date32()),
])


def reset() -> None:
    _ROWS.clear()


def add(table: str, reason: str, n_records: int, n_animals: int | None = None,
        detail: str = "", recoverable: bool = False) -> None:
    _ROWS.append({"table": table, "reason": reason, "n_records": int(n_records),
                  "n_animals": None if n_animals is None else int(n_animals),
                  "detail": detail, "recoverable": bool(recoverable)})


def write(silver_dir: Path, stamp: dt.date | None = None) -> pa.Table | None:
    if not _ROWS:
        print("\n(no exclusions recorded)")
        return None
    stamp = stamp or dt.date.today()
    new = [dict(r, recorded=stamp) for r in _ROWS]
    tables_now = {r["table"] for r in new}

    rows: list[dict] = []
    fc = Path(silver_dir) / "exclusions.csv"
    if fc.is_file():
        _, old = read_export_csv(fc)              # all text; converted deliberately below
        for i in range(len(old.get("table", []))):
            if old["table"][i] in tables_now:      # this step's rows are replaced
                continue
            num = lambda v: None if v is None else int(float(v))
            rows.append({
                "table": old["table"][i], "reason": old["reason"][i],
                "n_records": num(old["n_records"][i]), "n_animals": num(old["n_animals"][i]),
                "detail": old["detail"][i] or "",
                "recoverable": (old["recoverable"][i] or "").upper() == "TRUE",
                "recorded": dt.date.fromisoformat(old["recorded"][i]) if old["recorded"][i] else None,
            })
    rows.extend(new)

    t = pa.Table.from_pylist(rows, schema=SCHEMA)
    pq.write_table(t, Path(silver_dir) / "exclusions.parquet", compression="snappy")
    write_csv_twin(t, fc)

    print("\n=== EXCLUSIONS RECORDED (nothing is dropped silently) ===")
    for r in sorted(rows, key=lambda r: (r["table"], -r["n_records"])):
        print(f"  {r['table']:<28} {r['n_records']:>7}  recoverable={r['recoverable']}  {r['reason']}")
    print("total records excluded:", sum(r["n_records"] for r in rows))
    return t
