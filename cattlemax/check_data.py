"""THE ONE GUARD (port of R/check_data.R): does this export still have the
shape the pipeline depends on?

It STOPS only when a file or column the pipeline actually READS is missing
(LVR 2026-12-22: herds differ - other accounts' exports lack columns in files
we never read, and that must not block setup). What counts as "read" is not a
list kept here: every build step declares its own READS, and animals.csv is
required to match reference/animals_column_types.csv (wrangle_animals enforces
the same). Every other difference from the cached baseline schema is LISTED,
never silently ignored, but does not stop the build.

Silver tables are NOT guarded here (LVR 2026-08-17).

    python -m cattlemax.check_data [pull]          compare the export to the cached schema
    python -m cattlemax.check_data accept [pull]   adopt this export's schema as baseline
"""
from __future__ import annotations

import datetime as dt
import json
import sys

from .config import Config, cm_announce, cm_config
from .io import read_header


class SchemaChanged(Exception):
    pass


def required(cfg: Config) -> dict[str, list[str]]:
    """{file: [columns]} the pipeline reads, collected from each step's READS."""
    from . import build_animal_phases, build_cow_lactations, build_herd_presence, build_treatments
    from .wrangle_animals import read_spec
    req: dict[str, list[str]] = {"animals.csv": [s["name"] for s in read_spec(cfg)]}
    for mod in (build_herd_presence, build_animal_phases, build_cow_lactations, build_treatments):
        for f, cols in mod.READS.items():
            req.setdefault(f, [])
            req[f] += [c for c in cols if c not in req[f]]
    return req


def check(cfg: Config, mode: str = "check") -> bool:
    base = cfg.root / "reference" / "cattlemax_schema.json"
    base.parent.mkdir(parents=True, exist_ok=True)

    files = sorted(p.name for p in cfg.pull_dir.iterdir() if p.suffix == ".csv")
    now = {f: read_header(cfg.pull_dir / f) for f in files}

    # accept (or first run): cache this pull's schema as the baseline
    if mode == "accept" or not base.is_file():
        j = {"captured": dt.date.today().isoformat(), "fromPull": cfg.pull,
             "files": [{"file": f, "cols": now[f]} for f in now]}
        base.write_text(json.dumps(j, separators=(",", ":")), encoding="utf-8")
        print("schema baseline cached from this pull:", len(now), "files,",
              sum(len(v) for v in now.values()), "columns")
        if mode == "accept":
            return True

    b = json.loads(base.read_text(encoding="utf-8"))
    old = {x["file"]: list(x["cols"]) for x in b["files"]}

    gone_files = [f for f in old if f not in now]       # a cached file no longer present
    new_files = [f for f in now if f not in old]        # a file the cache never had
    gone_cols, new_cols = {}, {}
    for f in [f for f in old if f in now]:
        g = [c for c in old[f] if c not in now[f]]
        n = [c for c in now[f] if c not in old[f]]
        if g:
            gone_cols[f] = g                             # an original column has vanished
        if n:
            new_cols[f] = n                              # a column the cache never had

    print(f"SCHEMA vs baseline ({b['captured']}): files -{len(gone_files)} +{len(new_files)} | "
          f"columns -{sum(map(len, gone_cols.values()))} +{sum(map(len, new_cols.values()))}")
    # additions do not break identity of the originals - report, do not fail
    if new_files:
        print("  new file(s):", ", ".join(new_files))
    for f, c in new_cols.items():
        print("  new column(s) in", f, ":", ", ".join(c))

    # STOP only when something the pipeline reads is missing
    req = required(cfg)
    need_files = [f for f in req if f not in now]
    need_cols = {f: [c for c in cols if c not in now[f]] for f, cols in req.items() if f in now}
    need_cols = {f: c for f, c in need_cols.items() if c}
    other_files = [f for f in gone_files if f not in req]
    other_cols = {f: [c for c in cols if c not in req.get(f, [])] for f, cols in gone_cols.items()}
    other_cols = {f: c for f, c in other_cols.items() if c}
    if other_files or other_cols:
        print("\nNot in this export, but the pipeline does not read them (listed, not fatal):")
        if other_files:
            print("  file(s):", ", ".join(other_files))
        for f, c in other_cols.items():
            print("  column(s) in", f, ":", ", ".join(c))
    if need_files or need_cols:
        print("\nMISSING - the pipeline reads these and this export does not have them:")
        if need_files:
            print("  file(s):", ", ".join(need_files))
        for f, c in need_cols.items():
            print("  column(s) in", f, ":", ", ".join(c))
        print("\nFAIL: this export lacks data the pipeline needs. Nothing was built.")
        if mode == "check":
            raise SchemaChanged("check_data: export is missing files/columns the pipeline reads")
        return False
    print("\nPASS: every file and column the pipeline reads is present"
          + (" (differences from the baseline are listed above)." if (gone_files or gone_cols or new_files or new_cols) else "."))
    return True


def main(argv: list[str]) -> int:
    rest = [a for a in argv if a != "accept"]
    cfg = cm_config(rest[0] if rest else None)
    cm_announce(cfg)
    try:
        check(cfg, "accept" if "accept" in argv else "check")
    except SchemaChanged as e:
        print(e, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
