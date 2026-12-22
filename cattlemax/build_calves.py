"""animals.parquet -> calves.parquet (port of R/build_calves.R).

ONE ROW PER HERD ANIMAL: the birth / origin record for every animal that was in
this herd. Carries the sourced identity, birth, parentage, ET and weaning
columns as-is, and adds the birth cohort - read from the stored, approved
calving_seasons table, never recomputed here.

Reference animals are pedigree ancestors, never in this herd - EXCLUDED here
and held in reference_animals.parquet. The drop is recorded in the exclusions
ledger (rule 12). Purchased animals stay but get a NA cohort.

    python -m cattlemax.build_calves
"""
from __future__ import annotations

import sys
from collections import Counter, OrderedDict

import pyarrow as pa
import pyarrow.compute as pc

from . import exclusions as ex
from .birth_cohorts import home_raised
from .build_calving_seasons import load_windows
from .config import Config, cm_announce, cm_config
from .io import date_to_days, read_silver, write_silver

SOURCED = [
    "ear_tag", "name", "sex", "animal_type", "breed_id", "status",
    "reg_num", "electronic_id",
    "birth_date", "birth_weight", "adj_birth_weight",
    "dam_animal_id", "real_dam_animal_id", "genetic_dam_animal_id", "sire_animal_id",
    "conception_method", "grafted_calf", "embryo_transfer_date",
    "weaning_date", "weaning_weight", "adj_weaning_weight", "percent_dam_weight",
    "purchased", "purchase_date",
    "death_date", "cause_of_death",
    "pasture_id",
]


def build(cfg: Config) -> pa.Table:
    a = read_silver(cfg.silver, "animals")
    print("read animals.parquet:", a.num_rows, "rows\n")
    miss = [c for c in ["id", *SOURCED] if c not in a.column_names]
    if miss:
        raise KeyError("animals.parquet is missing expected columns: " + ", ".join(miss))

    cols: "OrderedDict[str, pa.Array]" = OrderedDict(animal_id=a.column("id"))
    for nm in SOURCED:
        cols[nm] = a.column(nm)

    # birth cohort FROM THE STORED, APPROVED SEASONS (calving_seasons table) -
    # a home-raised calf's cohort is the season window its birth date falls in
    status = a.column("status").to_pylist()
    eligible = home_raised(status, a.column("purchased").to_pylist())
    bdays = [date_to_days(d) for d in a.column("birth_date").to_pylist()]
    win = load_windows(cfg)
    labels, sstat, off = win.assign(bdays)
    lab, cstat, flag = [], [], []
    for i in range(len(bdays)):
        if bdays[i] != bdays[i]:                      # no birth date
            lab.append(None); cstat.append("no_birth_date"); flag.append(False)
        elif not eligible[i]:                         # Reference or purchased
            lab.append(None); cstat.append("out_of_scope"); flag.append(False)
        elif sstat[i] == "outside_detected_range":    # cannot happen for the births that made the seasons
            raise RuntimeError("a home-raised birth falls outside the stored seasons - "
                               "calving_seasons was built from different data; rebuild it")
        else:
            ok = sstat[i] == "assigned"
            lab.append(labels[i] if ok else None); cstat.append(sstat[i]); flag.append(ok and off[i])
    cols["birth_cohort"] = pa.array(lab, pa.string())
    cols["cohort_season"] = pa.array([l.split(" ")[0] if l else None for l in lab], pa.string())
    cols["cohort_year"] = pa.array([int(l.split(" ")[1]) if l else None for l in lab], pa.int32())
    cols["cohort_status"] = pa.array(cstat, pa.string())
    cols["flag_offseason"] = pa.array(flag, pa.bool_())
    calves = pa.table(cols)

    # drop Reference to its own table, recorded not silent
    is_ref = pa.array([s == "Reference" for s in status], pa.bool_())
    n_ref = int(pc.sum(is_ref).as_py() or 0)
    ex.reset()
    ex.add("calves.parquet",
           reason="status == Reference (pedigree ancestor, never in this herd)",
           n_records=n_ref, n_animals=n_ref,
           detail="held in reference_animals.parquet for parentage lookups",
           recoverable=True)
    calves = calves.filter(pc.invert(is_ref))

    # what the cohorts came out as
    print("\ncohort_status (herd animals):")
    for k, v in sorted(Counter(calves.column("cohort_status").to_pylist()).items()):
        print(f"  {k:<14} {v}")
    print("off-season births folded into the nearest season:", sum(flag))

    write_silver(calves, cfg.silver, "calves")
    ex.write(cfg.silver)
    return calves


def main() -> int:
    cfg = cm_config(sys.argv[1] if len(sys.argv) > 1 else None)   # pull folder or account id
    cm_announce(cfg)
    build(cfg)
    return 0


if __name__ == "__main__":
    sys.exit(main())
