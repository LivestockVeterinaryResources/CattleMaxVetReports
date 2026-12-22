"""R -> Python port gate: two silver directories must hold identical tables.

    python tools/parity_check.py <r_silver_dir> <py_silver_dir> [table ...]

For every table: same column names in the same order, same Arrow types, same
row count, and the same value in every cell (missing in the same places,
floats bit-equal or both NaN, timestamps as the same UTC instant). The
exclusions ledger is compared on content, ignoring the `recorded` date and the
count columns' integer width (R widens them to double when it accumulates).

An R script is retired only after its tables pass this on every local herd.
Exit status 0 = identical, 1 = any difference.
"""
from __future__ import annotations

import math
import sys
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq

DEFAULT = ["animals", "calves", "heifers_sale_bulls", "reference_animals"]
SHOW = 5


def _norm(v):
    if isinstance(v, float) and math.isnan(v):
        return "NaN"
    return v


def _known_r_quirk(r, p) -> bool:
    """The ONE documented, accepted difference (LVR 2026-12-21): readr strips a
    leading carriage return from a field ("\\r\\nxyz" -> "\\nxyz"); Python keeps the
    source bytes exactly as the client typed them (golden rule 5). Matched
    narrowly - text cells only, and only that exact difference - and counted out
    loud, never silently."""
    return isinstance(r, str) and isinstance(p, str) and p.startswith("\r") and p[1:] == r


def compare_table(r: pa.Table, p: pa.Table, name: str) -> list[str]:
    errs = []
    if r.column_names != p.column_names:
        only_r = [c for c in r.column_names if c not in p.column_names]
        only_p = [c for c in p.column_names if c not in r.column_names]
        errs.append(f"{name}: columns differ. only R: {only_r}  only Py: {only_p}"
                    + ("" if only_r or only_p else "  (same set, different ORDER)"))
    if r.num_rows != p.num_rows:
        errs.append(f"{name}: rows R={r.num_rows} Py={p.num_rows}")
        return errs
    for c in [c for c in r.column_names if c in p.column_names]:
        tr, tp = r.schema.field(c).type, p.schema.field(c).type
        if tr != tp:
            errs.append(f"{name}.{c}: type R={tr} Py={tp}")
        a, b = r.column(c).to_pylist(), p.column(c).to_pylist()
        diff = [i for i, (x, y) in enumerate(zip(a, b)) if _norm(x) != _norm(y)]
        quirk = [i for i in diff if _known_r_quirk(a[i], b[i])]
        bad = [i for i in diff if i not in set(quirk)]
        if quirk:
            print(f"    note: {name}.{c}: {len(quirk)} cell(s) differ only by R stripping a "
                  "leading \\r - accepted (Python keeps the source bytes)")
        if bad:
            ex = "; ".join(f"row {i}: R={a[i]!r} Py={b[i]!r}" for i in bad[:SHOW])
            errs.append(f"{name}.{c}: {len(bad)} cell(s) differ - {ex}")
    return errs


def compare_ledger(rdir: Path, pdir: Path) -> list[str]:
    fr, fp = rdir / "exclusions.parquet", pdir / "exclusions.parquet"
    if not fr.is_file() or not fp.is_file():
        return [f"exclusions: present R={fr.is_file()} Py={fp.is_file()}"]
    key = lambda t: sorted(
        (row["table"], row["reason"],
         None if row["n_records"] is None else int(row["n_records"]),
         None if row["n_animals"] is None else int(row["n_animals"]),
         row["detail"] or "", bool(row["recoverable"]))
        for row in t.to_pylist())
    r, p = key(pq.read_table(fr)), key(pq.read_table(fp))
    if r == p:
        return []
    return ["exclusions: ledger differs\n  only R : " + str([x for x in r if x not in p][:SHOW])
            + "\n  only Py: " + str([x for x in p if x not in r][:SHOW])]


def main(argv: list[str]) -> int:
    if len(argv) < 2:
        print(__doc__)
        return 2
    rdir, pdir = Path(argv[0]), Path(argv[1])
    tables = argv[2:] or DEFAULT
    errs = []
    for t in tables:
        fr, fp = rdir / f"{t}.parquet", pdir / f"{t}.parquet"
        if not fr.is_file() or not fp.is_file():
            errs.append(f"{t}: present R={fr.is_file()} Py={fp.is_file()}")
            continue
        e = compare_table(pq.read_table(fr), pq.read_table(fp), t)
        print(f"  {t:<22} {'IDENTICAL' if not e else 'DIFFERS'}")
        errs += e
    le = compare_ledger(rdir, pdir)
    print(f"  {'exclusions (ledger)':<22} {'IDENTICAL' if not le else 'DIFFERS'}")
    errs += le
    for e in errs:
        print("   -", e)
    return 1 if errs else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
