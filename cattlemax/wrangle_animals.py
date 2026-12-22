"""animals.csv -> animals.parquet (port of R/wrangle_animals.R).

ONE JOB: turn the all-text read into declared types. Nothing else. No
presence logic, no phases, no weaning rules, no joins to other files.

The rules, all LVR's (2026-08-15):
  - Every row is carried, including Reference animals. Filtering is a
    downstream decision, not a property of the mirror.
  - Every column is carried, including ones empty in this pull.
  - Types convert; VALUES DO NOT CHANGE. A 1900-01-01 placeholder stays
    1900-01-01; a zero weight stays zero.
  - An id is never a number.

The type spec is reference/animals_column_types.csv - editable without
touching code. The build fails if the export and the spec disagree in either
direction, so a CattleMax schema change cannot pass silently.

A value that was present as text but is missing after conversion is a
FAILURE, not a missing value: its raw text is kept in <col>_raw and flagged in
flag_<col>_unparsed. Companion columns exist only where something failed.

    python -m cattlemax.wrangle_animals
"""
from __future__ import annotations

import csv
import sys
from collections import OrderedDict

import pyarrow as pa

from . import exclusions as ex
from .config import Config, cm_announce, cm_config
from .io import (read_export_csv, to_boolean, to_date, to_datetime_utc, to_integer,
                 to_number, write_silver)

VALID = ["id", "text", "code", "date", "datetime", "number", "integer", "boolean", "exclude"]

CONVERT = {
    "id": (lambda x: x, pa.string()),
    "text": (lambda x: x, pa.string()),
    "code": (lambda x: x, pa.string()),
    "date": (to_date, pa.date32()),
    "datetime": (to_datetime_utc, pa.timestamp("us", tz="UTC")),
    "number": (to_number, pa.float64()),
    "integer": (to_integer, pa.int32()),
    "boolean": (to_boolean, pa.bool_()),
}


class SpecMismatch(Exception):
    pass


def _is_missing(v) -> bool:
    """Missing after conversion, in R's sense (NaN counts: is.na(NaN) is TRUE)."""
    return v is None or (isinstance(v, float) and v != v)


def read_spec(cfg: Config) -> list[dict]:
    with open(cfg.root / "reference" / "animals_column_types.csv", newline="", encoding="utf-8-sig") as fh:
        spec = [{k: (v if v != "" else None) for k, v in row.items()} for row in csv.DictReader(fh)]
    bad = sorted({s["type"] for s in spec} - set(VALID))
    if bad:
        raise SpecMismatch(f"unknown type(s) in animals_column_types.csv: {', '.join(map(str, bad))}\n"
                           f"valid: {', '.join(VALID)}")
    return spec


def build(cfg: Config) -> pa.Table:
    spec = read_spec(cfg)
    names, raw = read_export_csv(cfg.pull_dir / "animals.csv")
    nrow = len(next(iter(raw.values()), []))
    print(f"read animals.csv: {nrow} rows x {len(names)} cols (all text)\n")

    spec_names = [s["name"] for s in spec]
    missing_from_spec = [n for n in names if n not in spec_names]
    missing_from_export = [n for n in spec_names if n not in names]
    if missing_from_spec or missing_from_export:
        msg = "animals.csv and reference/animals_column_types.csv disagree.\n"
        if missing_from_spec:
            msg += "  in the export, not in the spec: " + ", ".join(missing_from_spec) + "\n"
        if missing_from_export:
            msg += "  in the spec, not in the export: " + ", ".join(missing_from_export) + "\n"
        raise SpecMismatch(msg + "Add or remove the row in the spec - do not edit the code.")

    out: "OrderedDict[str, pa.Array]" = OrderedDict()
    report = []
    for s in spec:
        nm, ty = s["name"], s["type"]
        x = raw[nm]
        n_in = sum(v is not None for v in x)
        if ty == "exclude":
            report.append((nm, ty, n_in, None, None))
            continue
        fn, atype = CONVERT[ty]
        v = [fn(xi) for xi in x]
        lost = [xi is not None and _is_missing(vi) for xi, vi in zip(x, v)]
        out[nm] = pa.array(v, type=atype)
        if any(lost):
            out[f"{nm}_raw"] = pa.array([xi if l else None for xi, l in zip(x, lost)], type=pa.string())
            out[f"flag_{nm}_unparsed"] = pa.array(lost, type=pa.bool_())
        report.append((nm, ty, n_in, sum(not _is_missing(vi) for vi in v), sum(lost)))

    # what happened
    print("=== conversion report ===")
    by = OrderedDict()
    for nm, ty, filled, conv, unp in report:
        r = by.setdefault(ty, [0, 0, 0])
        r[0] += 1; r[1] += filled; r[2] += unp or 0
    print(f"  {'type':<9} {'columns':>7} {'values_filled':>13} {'unparsed':>8}")
    for ty in sorted(by):
        c, f, u = by[ty]
        print(f"  {ty:<9} {c:>7} {f:>13} {u:>8}")
    fails = [r for r in report if r[4]]
    if fails:
        print("\ncolumns with values that would not convert (raw kept + flagged):")
        for nm, ty, filled, conv, unp in fails:
            print(f"  {nm:<28} {ty:<9} filled={filled} converted={conv} unparsed={unp}")
    else:
        print("\nno conversion failures: every non-empty value converted cleanly.")

    # the excluded columns go in the ledger, not into silence
    ex.reset()
    for s in spec:
        if s["type"] == "exclude":
            n = sum(v is not None for v in raw[s["name"]])
            ex.add("animals.parquet", reason=f"column not carried: {s['name']}",
                   n_records=n, n_animals=n, detail=s.get("note") or "",
                   recoverable=True)   # a one-line spec edit brings the column back

    t = pa.table(out)
    assert t.num_rows == nrow
    write_silver(t, cfg.silver, "animals")
    ex.write(cfg.silver)
    return t


def main() -> int:
    cfg = cm_config(sys.argv[1] if len(sys.argv) > 1 else None)   # pull folder or account id
    cm_announce(cfg)
    build(cfg)
    return 0


if __name__ == "__main__":
    sys.exit(main())
