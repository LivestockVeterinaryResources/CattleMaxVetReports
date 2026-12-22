"""animals.parquet -> reference_animals.parquet (port of R/build_reference_animals.R).

Reference animals (status == "Reference") are pedigree ancestors that were
never in this herd. They are excluded from the herd tables (LVR 2026-08-17)
but cannot vanish: a real calf's sire or dam can be a Reference animal, so
they stay findable for parentage. One flat identity + pedigree record - no
phase, no cohort.

    python -m cattlemax.build_reference_animals
"""
from __future__ import annotations

import sys
from collections import OrderedDict

import pyarrow as pa
import pyarrow.compute as pc

from .config import Config, cm_announce, cm_config
from .io import read_silver, write_silver

KEEP = ["ear_tag", "name", "sex", "animal_type", "breed_id", "status",
        "reg_num", "reg_num_2", "electronic_id", "birth_date",
        "sire_animal_id", "dam_animal_id", "genetic_dam_animal_id", "real_dam_animal_id",
        "death_date"]


def build(cfg: Config) -> pa.Table:
    a = read_silver(cfg.silver, "animals")
    miss = [c for c in ["id", *KEEP] if c not in a.column_names]
    if miss:
        raise KeyError("animals.parquet missing: " + ", ".join(miss))
    r = a.filter(pc.equal(a.column("status"), "Reference"))
    print("Reference animals:", r.num_rows, "of", a.num_rows)
    cols: "OrderedDict[str, pa.Array]" = OrderedDict(animal_id=r.column("id"))
    for nm in KEEP:
        cols[nm] = r.column(nm)
    ref = pa.table(cols)
    write_silver(ref, cfg.silver, "reference_animals")
    return ref


def main() -> int:
    cfg = cm_config(sys.argv[1] if len(sys.argv) > 1 else None)   # pull folder or account id
    cm_announce(cfg)
    build(cfg)
    return 0


if __name__ == "__main__":
    sys.exit(main())
