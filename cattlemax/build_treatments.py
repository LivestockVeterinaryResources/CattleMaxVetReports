"""treatments.csv + the APPROVED treatment lists -> treatments.parquet : one row
per treatment record, raw values kept, with the clean diagnosis / disease group,
clean product / product class, and the animal's stage on the treatment date.

A treatment record is not a disease case (one animal treated three days running
is one case); cases are a report-level definition, not this table's.

Refuses to run unless this pull's lists are APPROVED and unchanged since
(cattlemax.treatment_lists.require_approved - golden rule 3).

Nothing is dropped: every treatments.csv row is here. A row with no stage
(Reference animal, animal not on the calendar, no treatment date, or a date
outside its time in the herd) keeps stage empty and a reason; reports that
count by stage name those rows.

    python -m cattlemax.build_treatments <herd>
"""
from __future__ import annotations

import sys
from collections import Counter

import pyarrow as pa

from .config import Config, PullRequired, cm_announce, cm_config
from .io import read_export_csv, read_silver, to_date, write_silver
from .metrics.phases import tag_events
from .treatment_lists import ListsNotApproved, norm, require_approved

READS = {"treatments.csv": ["id", "animal_id", "treatment_date", "category", "medication", "diagnosis"]}

# A diagnosis whose meaning depends on what was given with it (LVR 2026-12-22):
# "Navel" with a navel-care product is navel CARE, not disease; with anything
# else (antibiotic, anti-inflammatory, ...) it stays as the list says.
# (diagnosis clean_name, product_class of that record) -> (diagnosis, disease_group)
CONTEXT_RULES = {
    ("Navel infection", "Colostrum & newborn care"): ("Navel care", "Not a disease (management)"),
}

SCHEMA = pa.schema([
    ("treatment_id", pa.string()), ("animal_id", pa.string()), ("treatment_date", pa.date32()),
    ("diagnosis_raw", pa.string()), ("diagnosis", pa.string()), ("disease_group", pa.string()),
    ("medication_raw", pa.string()), ("product", pa.string()), ("product_class", pa.string()),
    ("category_raw", pa.string()), ("context_rule", pa.string()), ("report_flag", pa.string()),
    ("animal_status", pa.string()), ("sex", pa.string()),
    ("stage", pa.string()), ("day_of_stage", pa.int32()), ("stage_start_recorded", pa.bool_()),
    ("no_stage_reason", pa.string()),
])


def build(cfg: Config) -> pa.Table:
    mp = require_approved(cfg)
    _, t = read_export_csv(cfg.pull_dir / "treatments.csv")
    animals = {r["id"]: r for r in read_silver(cfg.silver, "animals").to_pylist()}
    placed = {r["animal_id"]: r["placed"] for r in read_silver(cfg.silver, "herd_presence").to_pylist()}
    phases = read_silver(cfg.silver, "animal_phases").to_pylist()

    ev = [{"i": i, "animal_id": t["animal_id"][i], "date": to_date(t["treatment_date"][i])}
          for i in range(len(t["id"]))]
    tagged = tag_events(phases, [e for e in ev if e["date"] is not None])
    by_i = {e["i"]: e for e in tagged}

    rows, why = [], Counter()
    for e in ev:
        i, aid = e["i"], e["animal_id"]
        dx, med = t["diagnosis"][i], t["medication"][i]
        dclean, dgroup = (mp["diagnoses"][norm(dx)][:2] if dx else (None, None))
        mclean, mgroup = (mp["medications"][norm(med)][:2] if med else (None, None))
        flags = [f for f in ((mp["diagnoses"][norm(dx)][4] if dx else ""),
                             (mp["medications"][norm(med)][4] if med else "")) if f]
        rule = None
        if (dclean, mgroup) in CONTEXT_RULES:
            dclean, dgroup = CONTEXT_RULES[(dclean, mgroup)]
            rule = f"diagnosis read as {dclean} because it was given with a {mgroup} product"
        a = animals.get(aid)
        tg = by_i.get(i, {})
        stage = tg.get("phase")
        reason = None
        if stage is None:
            if a is None:
                reason = "animal id not in animals.csv"
            elif a["status"] == "Reference":
                reason = "Reference animal (never in this herd)"
            elif e["date"] is None:
                reason = "no treatment date"
            elif not placed.get(aid):
                reason = "animal not on the calendar (see herd inventory 'left out')"
            else:
                reason = "treatment date outside the animal's time in the herd"
            why[reason] += 1
        rows.append({
            "treatment_id": t["id"][i], "animal_id": aid, "treatment_date": e["date"],
            "diagnosis_raw": dx, "diagnosis": dclean or None, "disease_group": dgroup or None,
            "medication_raw": med, "product": mclean or None, "product_class": mgroup or None,
            "category_raw": t["category"][i], "context_rule": rule,
            "report_flag": "; ".join(flags) or None,
            "animal_status": a["status"] if a else None, "sex": a["sex"] if a else None,
            "stage": stage, "day_of_stage": tg.get("day_of_phase"),
            "stage_start_recorded": tg.get("phase_start_recorded"), "no_stage_reason": reason})
    tab = pa.Table.from_pylist(rows, schema=SCHEMA)

    print(f"treatment records: {len(rows)} | with a diagnosis: {sum(r['diagnosis_raw'] is not None for r in rows)}")
    print("by disease group:", dict(Counter(r["disease_group"] for r in rows if r["disease_group"]).most_common()))
    print("by product class:", dict(Counter(r["product_class"] for r in rows).most_common()))
    print("no stage on the treatment date (kept, reason given):", dict(why))
    write_silver(tab, cfg.silver, "treatments")
    return tab


def main(argv: list[str]) -> int:
    try:
        cfg = cm_config(argv[0] if argv else None)
        cm_announce(cfg)
        build(cfg)
    except (PullRequired, ListsNotApproved) as e:
        print("STOP:", e, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
