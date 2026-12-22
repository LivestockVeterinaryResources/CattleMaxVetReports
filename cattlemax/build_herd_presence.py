"""animals.parquet + sale_tickets.csv -> herd_presence.parquet : WHEN each herd
animal was in the herd. One row per herd animal (not Reference).

This is the presence layer every head count stands on ("who was present on
which date"). RECORDED DATES ONLY (golden rule 13) - nothing is estimated:

  entry_date  purchased animal -> purchase_date (birth_date if the recorded
                                  purchase_date is before birth - flagged
                                  flag_purchase_before_birth, purchase_date kept)
              purchased, NO purchase_date
                               -> its first recorded breeding (as the female,
                                  breedings.animal_id, or as the bull,
                                  breedings.bull_animal_id) or its first calving
                                  (dam_animal_id), WHICHEVER COMES FIRST. Rule
                                  approved by LVR 2026-12-22: an animal used in
                                  a breeding is counted even if its purchase
                                  date is missing. entry_source names the event
                                  ("first_breeding (no purchase_date)" /
                                  "first_calving (no purchase_date)") so the
                                  date is never mistaken for a purchase date.
                                  Events dated before birth are ignored. Not
                                  counted before that event: no arrival date is
                                  estimated.
              home-raised      -> birth_date
  exit_date   status Sold      -> sale_date, else its sale ticket's sale_date
              status Dead      -> death_date
              status Active    -> none (still here)

An animal whose entry or exit date is not recorded cannot be placed on a
calendar. It stays in this table with placed = false and a reason, it is
recorded in the exclusions ledger, and every report that counts heads names
how many were left out. The old R build filled these gaps with last-activity
and created_at estimates; none of those was approved, so none is used.

Sale tickets are read for their DATE only - never price (golden rule 11).
updated_at is never a departure date (golden rule 8).

    python -m cattlemax.build_herd_presence
"""
from __future__ import annotations

import sys
from collections import Counter

import pyarrow as pa

from . import exclusions as ex
from .config import Config, cm_announce, cm_config
from .io import read_export_csv, read_silver, to_date, write_silver

# export files/columns this step reads - check_data refuses a pull that lacks them
READS = {"sale_tickets.csv": ["id", "sale_date"],
         "breedings.csv": ["id", "animal_id", "bull_animal_id", "breeding_date"]}

SCHEMA = pa.schema([
    ("animal_id", pa.string()), ("ear_tag", pa.string()), ("sex", pa.string()),
    ("status", pa.string()), ("birth_date", pa.date32()), ("purchased", pa.bool_()),
    ("entry_date", pa.date32()), ("entry_source", pa.string()),
    ("exit_type", pa.string()), ("exit_date", pa.date32()), ("exit_source", pa.string()),
    ("placed", pa.bool_()), ("not_placed_reason", pa.string()),
    ("flag_exit_before_entry", pa.bool_()),
    ("purchase_date", pa.date32()), ("flag_purchase_before_birth", pa.bool_()),
    ("reason_for_sale", pa.string()), ("cause_of_death", pa.string()),
    ("first_calving_date", pa.date32()),
])


def build(cfg: Config) -> pa.Table:
    a = [r for r in read_silver(cfg.silver, "animals").to_pylist() if r["status"] != "Reference"]
    _, st = read_export_csv(cfg.pull_dir / "sale_tickets.csv")
    ticket = {st["id"][i]: to_date(st["sale_date"][i]) for i in range(len(st["id"]))}
    print("herd animals (not Reference):", len(a), "| sale tickets:", len(ticket))

    # first calving: earliest birth_date of any calf record naming this animal as
    # dam_animal_id (the female who carried it - golden rule 7), Reference calves included
    first_calving = {}
    for c in read_silver(cfg.silver, "animals").to_pylist():
        d, dam = c["birth_date"], c["dam_animal_id"]
        if dam and d is not None and (dam not in first_calving or d < first_calving[dam]):
            first_calving[dam] = d

    # every recorded breeding date per animal, as the female or as the bull - for
    # the no-purchase-date rule (LVR 2026-12-22); the earliest on/after birth is used
    _, b = read_export_csv(cfg.pull_dir / "breedings.csv")
    breed_dates: dict[str, list] = {}
    for i in range(len(b["id"])):
        d = to_date(b["breeding_date"][i])
        if d is None:
            continue
        for k in {b["animal_id"][i], b["bull_animal_id"][i]} - {None, ""}:
            breed_dates.setdefault(k, []).append(d)

    def first_use(r) -> tuple:
        """(date, source) of the first breeding or calving on/after birth, or (None, None)."""
        born = r["birth_date"]
        cands = [(d, "first_breeding (no purchase_date)") for d in breed_dates.get(r["id"], [])]
        if first_calving.get(r["id"]) is not None:
            cands.append((first_calving[r["id"]], "first_calving (no purchase_date)"))
        cands = [c for c in cands if born is None or c[0] >= born]
        return min(cands) if cands else (None, None)

    rows = []
    for r in a:
        if r["purchased"]:
            ent, esrc = r["purchase_date"], "purchase_date"
            if ent is None:
                ent, esrc = first_use(r)
        else:
            ent, esrc = r["birth_date"], "birth_date"
        if ent is None:
            esrc = None
        before_birth = bool(r["purchased"] and ent is not None and r["birth_date"] is not None
                            and ent < r["birth_date"])
        if before_birth:                       # not counted before it was born; purchase date kept
            ent, esrc = r["birth_date"], "birth_date (purchase_date is before birth)"
        xt, xd, xsrc = None, None, None
        if r["status"] == "Sold":
            xt = "sold"
            tk = ticket.get(r["sale_ticket_id"]) if r["sale_ticket_id"] else None
            if r["sale_date"] is not None:
                xd, xsrc = r["sale_date"], "sale_date"
            elif tk is not None:
                xd, xsrc = tk, "sale_ticket"
        elif r["status"] == "Dead":
            xt = "died"
            if r["death_date"] is not None:
                xd, xsrc = r["death_date"], "death_date"
        elif r["status"] != "Active":
            raise ValueError(f"unexpected status {r['status']!r} - presence rules cover Active/Sold/Dead only")
        why = []
        if ent is None:
            why.append("no purchase_date, breeding or calving" if r["purchased"] else "no birth_date")
        if xt and xd is None:
            why.append("no " + ("sale date" if xt == "sold" else "death_date"))
        rows.append({
            "animal_id": r["id"], "ear_tag": r["ear_tag"], "sex": r["sex"], "status": r["status"],
            "birth_date": r["birth_date"], "purchased": r["purchased"],
            "entry_date": ent, "entry_source": esrc,
            "exit_type": xt, "exit_date": xd, "exit_source": xsrc,
            "placed": not why, "not_placed_reason": "; ".join(why) or None,
            "flag_exit_before_entry": ent is not None and xd is not None and xd < ent,
            "purchase_date": r["purchase_date"], "flag_purchase_before_birth": before_birth,
            "reason_for_sale": r["reason_for_sale"], "cause_of_death": r["cause_of_death"],
            "first_calving_date": first_calving.get(r["id"])})
    t = pa.Table.from_pylist(rows, schema=SCHEMA)

    nots = Counter(r["not_placed_reason"] for r in rows if not r["placed"])
    print("placed on the calendar:", sum(r["placed"] for r in rows), "of", len(rows))
    for k, v in nots.most_common():
        print(f"  not placed - {k}: {v}")
    print("entry sources:", dict(Counter(r["entry_source"] for r in rows)))
    print("exit sources:", dict(Counter(r["exit_source"] for r in rows if r["exit_type"])))
    print("purchase dated before birth (counted from birth, flagged):",
          sum(r["flag_purchase_before_birth"] for r in rows))
    print("exit before entry (flagged, kept):", sum(r["flag_exit_before_entry"] for r in rows))

    ex.reset()
    nref = sum(1 for r in read_silver(cfg.silver, "animals").column("status").to_pylist() if r == "Reference")
    ex.add("herd_presence.parquet", "status == Reference (pedigree ancestor, never in this herd)",
           nref, nref, "held in reference_animals.parquet", True)
    for k, v in nots.most_common():
        ex.add("herd_presence.parquet", f"not placed on the calendar: {k}", v, v,
               "kept in herd_presence with placed = false; left out of every head count and "
               "exit count by date", True)
    ex.write(cfg.silver)
    write_silver(t, cfg.silver, "herd_presence")
    return t


def main() -> int:
    cfg = cm_config(sys.argv[1] if len(sys.argv) > 1 else None)   # pull folder or account id
    cm_announce(cfg)
    build(cfg)
    return 0


if __name__ == "__main__":
    sys.exit(main())
