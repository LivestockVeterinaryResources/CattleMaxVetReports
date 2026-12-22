"""animals.parquet + calves.parquet -> heifers_sale_bulls.parquet
(port of R/build_heifers_sale_bulls.R).

The GROWING phase: weaning -> sold / calved / used as sire. One row per animal
that REACHED weaning - a subset of calves.

Membership (LVR 2026-08-17: "we need every animal reaching weaning; it is ok
if weaning date is unknown; do not invent a weaning date"): an animal reached
weaning if there is real evidence of it - a weaning date, a weaning or yearling
weight, a yearling date, adult classification (animal_type Cow/Bull), or it
later became a dam or a sire. The weaning DATE is carried only where recorded;
where absent it stays missing and is flagged. Nothing is manufactured.

birth_cohort is carried straight from calves (same animals, same births).

    python -m cattlemax.build_heifers_sale_bulls
"""
from __future__ import annotations

import sys
from collections import Counter, OrderedDict

import pyarrow as pa
import pyarrow.compute as pc

from . import exclusions as ex
from .config import Config, cm_announce, cm_config
from .io import read_silver, write_silver

CARRY = ["ear_tag", "name", "sex", "animal_type", "breed_id", "status", "birth_date",
         "weaning_date", "weaning_weight", "adj_weaning_weight", "percent_dam_weight",
         "yearling_date", "yearling_weight", "adj_yearling_weight",
         "sale_date", "sale_weight", "reason_for_sale", "death_date", "cause_of_death"]

ORDER = ["animal_id", "ear_tag", "name", "sex", "animal_type", "breed_id", "status",
         "birth_date", "birth_cohort", "cohort_season", "cohort_year", "flag_offseason",
         "weaning_date", "weaning_weight", "adj_weaning_weight", "percent_dam_weight",
         "yearling_date", "yearling_weight", "adj_yearling_weight",
         "sale_date", "sale_weight", "reason_for_sale", "death_date", "cause_of_death",
         "became_cow", "became_herd_bull", "reached_via", "flag_weaning_undated"]


def build(cfg: Config) -> pa.Table:
    a = read_silver(cfg.silver, "animals")
    c = read_silver(cfg.silver, "calves")
    print("animals:", a.num_rows, " calves:", c.num_rows, "\n")

    col = lambda nm: a.column(nm).to_pylist()
    ids = col("id")
    dams = {d for d in col("dam_animal_id") if d is not None}
    sires = {s for s in col("sire_animal_id") if s is not None}
    is_dam = [i in dams for i in ids]
    is_sire = [i in sires for i in ids]

    pos = lambda v: v is not None and v > 0
    ev_wean_date = [v is not None for v in col("weaning_date")]
    ev_wean_wt = [pos(v) for v in col("weaning_weight")]
    ev_year = [d is not None or pos(w) for d, w in zip(col("yearling_date"), col("yearling_weight"))]
    ev_adult = [t in ("Cow", "Bull") for t in col("animal_type")]
    any_ev = [any(t) for t in zip(ev_wean_date, ev_wean_wt, ev_year, ev_adult, is_dam, is_sire)]

    # Reference animals are pedigree ancestors - excluded, held in reference_animals.parquet
    is_ref = [s == "Reference" for s in col("status")]
    reached = [e and not r for e, r in zip(any_ev, is_ref)]

    # what qualified each animal (first evidence that applies)
    def via(k):
        for flag, label in ((ev_wean_date, "weaning_date"), (ev_adult, "adult_type"),
                            (is_dam, "became_dam"), (is_sire, "became_sire"),
                            (ev_year, "yearling_record"), (ev_wean_wt, "weaning_weight")):
            if flag[k]:
                return label
        return None

    cols: "OrderedDict[str, pa.Array]" = OrderedDict(animal_id=a.column("id"))
    for nm in CARRY:
        cols[nm] = a.column(nm)

    # birth_cohort from calves (single source), aligned by animal_id
    cpos = {aid: i for i, aid in enumerate(c.column("animal_id").to_pylist())}
    take = pa.array([cpos.get(i) for i in ids], pa.int64())
    for nm in ("birth_cohort", "cohort_season", "cohort_year", "flag_offseason"):
        cols[nm] = c.column(nm).take(take)

    cols["became_cow"] = pa.array(is_dam, pa.bool_())
    cols["became_herd_bull"] = pa.array(is_sire, pa.bool_())
    cols["reached_via"] = pa.array([via(k) for k in range(len(ids))], pa.string())
    cols["flag_weaning_undated"] = pa.array([not v for v in ev_wean_date], pa.bool_())

    h = pa.table(cols).filter(pa.array(reached, pa.bool_())).select(ORDER)

    print("reached weaning:", h.num_rows, "of", a.num_rows, "animals\n")
    print("by status:")
    for k, v in sorted(Counter(h.column("status").to_pylist()).items(), key=lambda kv: str(kv[0])):
        print(f"  {k}: {v}")
    print("\nqualified via (first evidence):")
    for k, v in sorted(Counter(h.column("reached_via").to_pylist()).items(), key=lambda kv: str(kv[0])):
        print(f"  {k}: {v}")
    und = sum(h.column("flag_weaning_undated").to_pylist())
    print(f"\nweaning_date recorded: {h.num_rows - und} | undated (kept, not invented): {und}")
    print("became a cow:", sum(h.column("became_cow").to_pylist()),
          " | became a herd bull:", sum(h.column("became_herd_bull").to_pylist()))
    print("has a birth_cohort:", h.num_rows - h.column("birth_cohort").null_count)

    n_ref = sum(r and e for r, e in zip(is_ref, any_ev))
    ex.reset()
    ex.add("heifers_sale_bulls.parquet",
           reason="status == Reference (pedigree ancestor, never in this herd)",
           n_records=n_ref, n_animals=n_ref,
           detail="held in reference_animals.parquet", recoverable=True)
    write_silver(h, cfg.silver, "heifers_sale_bulls")
    ex.write(cfg.silver)
    return h


def main() -> int:
    cfg = cm_config(sys.argv[1] if len(sys.argv) > 1 else None)   # pull folder or account id
    cm_announce(cfg)
    build(cfg)
    return 0


if __name__ == "__main__":
    sys.exit(main())
