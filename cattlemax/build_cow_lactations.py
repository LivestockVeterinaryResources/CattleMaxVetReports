"""animals.parquet -> cow_lactations.parquet : ONE ROW PER CALVING, per cow.

Supersedes the R draft (R/build_cow_lactations.R, 2026-08-16). Settled rules only:

  - A calving = a calf record linked to a dam. Credited to dam_animal_id, the
    female who CARRIED the calf (golden rule 7) - never the genetic/registry dam.
  - ALL animals stay in (LVR 2026-12-21): Reference dams and Reference calves
    are kept and flagged (dam_reference, n_calves_reference), never filtered.
  - Twins: the same dam within 1 day = one calving (twin window validated by
    LVR 2026-08-16). n_calves counts them.
  - A donor's ET-genetic calf (conception ET and the dam IS the genetic/real
    dam) is not her calving - she didn't carry it. Excluded to the ledger.
  - A calf with a dam but no birth date has no calving date: to the ledger.
  - Season BY DATE (LVR 2026-12-21, option A): a calving gets the approved
    season its date falls in, whatever the calf's paperwork. Seasons are READ
    from the stored, approved calving_seasons table - the same windows the
    calves' birth cohorts come from.

  - ET RECIPIENT ROLE - no date window, and TRACEABLE (LVR 2026-12-21: "flag it
    in such a way that we can trace back why it was flagged"). Two pieces of
    evidence, both direct links, recorded side by side:
      breeding : the calf's breeding_id -> its conception breeding in
                 breedings.csv, counted only when that breeding is on THIS dam
                 (conception_breeding_id, breeding_method_linked);
      calf     : the calf's own conception_method.
    dam_role = recipient if either says ET; not_recipient if the evidence says
    AI/NS and nothing says ET; MISSING if there is no evidence (never defaulted
    to "natural"). dam_role_source names the evidence; flag_role_conflict marks
    the two disagreeing; flag_breeding_link_other_cow marks a calf whose linked
    breeding is on a different cow (not used as evidence for this calving).

NOT here yet, each waiting on LVR (they need a parameter or judgment she has
not approved): calvings known only from last_calving_date (needs a match
tolerance), short-interval flag (needs a gestation figure), any "placeholder
date" flag.

    python -m cattlemax.build_cow_lactations
"""
from __future__ import annotations

import sys
from collections import Counter, defaultdict

import pyarrow as pa

from . import exclusions as ex
from .build_calving_seasons import load_windows
from .config import Config, cm_announce, cm_config
from .io import date_to_days, read_export_csv, read_silver, write_silver

# export files/columns this step reads - check_data refuses a pull that lacks them
READS = {"breedings.csv": ["id", "animal_id", "breeding_method"]}

TWIN_WINDOW_DAYS = 1      # validated by LVR 2026-08-16
NON_ET = {"AI", "NS"}


def _role(g: list[dict], cow: str, brd: dict) -> dict:
    """ET-recipient evidence for one calving (its calves g), fully traceable."""
    linked, other_cow = {}, False
    for r in g:
        b = brd.get(r["breeding_id"]) if r["breeding_id"] is not None else None
        if b is None:
            continue
        if b["animal_id"] == cow:
            linked[b["id"]] = b["breeding_method"]
        else:
            other_cow = True
    bm = sorted({m for m in linked.values() if m is not None})
    cm = sorted({r["conception_method"] for r in g if r["conception_method"] is not None})

    def says(methods):
        return "ET" if "ET" in methods else ("non_ET" if set(methods) & NON_ET else None)

    by_b, by_c = says(bm), says(cm)
    if "ET" in (by_b, by_c):
        role = "recipient"
    elif "non_ET" in (by_b, by_c):
        role = "not_recipient"
    else:
        role = None
    src = [f"breeding {'/'.join(bm)}"] if bm else []
    src += [f"calf {'/'.join(cm)}"] if cm else []
    return {"conception_breeding_id": ";".join(sorted(linked)) or None,
            "breeding_method_linked": ";".join(bm) or None,
            "dam_role": role,
            "dam_role_source": " + ".join(src) if role else None,
            "flag_role_conflict": by_b is not None and by_c is not None and by_b != by_c,
            "flag_breeding_link_other_cow": other_cow}

SCHEMA = pa.schema([
    ("lactation_id", pa.string()), ("cow_id", pa.string()),
    ("cow_ear_tag", pa.string()), ("cow_name", pa.string()), ("cow_status", pa.string()),
    ("cow_found", pa.bool_()), ("dam_reference", pa.bool_()),
    ("calving_date", pa.date32()), ("parity", pa.int32()),
    ("calving_season", pa.string()), ("season", pa.string()), ("season_year", pa.int32()),
    ("season_status", pa.string()),
    ("n_calves", pa.int32()), ("n_calves_reference", pa.int32()), ("n_calves_purchased", pa.int32()),
    ("calf_ids", pa.string()), ("calf_sexes", pa.string()), ("conception_method", pa.string()),
    ("conception_breeding_id", pa.string()), ("breeding_method_linked", pa.string()),
    ("dam_role", pa.string()), ("dam_role_source", pa.string()),
    ("flag_role_conflict", pa.bool_()), ("flag_breeding_link_other_cow", pa.bool_()),
    ("calving_interval_days", pa.int32()), ("prev_season", pa.string()),
    ("flag_season_shift", pa.bool_()),
])


def build(cfg: Config) -> pa.Table:
    a = read_silver(cfg.silver, "animals").to_pylist()
    by_id = {r["id"]: r for r in a}
    print("read animals.parquet:", len(a), "rows")
    bnames, b = read_export_csv(cfg.pull_dir / "breedings.csv")
    brd = {b["id"][i]: {c: b[c][i] for c in ("id", "animal_id", "breeding_method")}
           for i in range(len(b["id"]))}
    print("read breedings.csv:", len(brd), "breedings\n")

    # the stored, approved season windows (calving_seasons table)
    win = load_windows(cfg)

    # candidate calvings: every calf record linked to a dam
    cand, no_date, donor = [], 0, 0
    for r in a:
        cow = r["dam_animal_id"]
        if cow is None:
            continue
        if r["birth_date"] is None:
            no_date += 1
            continue
        if r["conception_method"] == "ET" and cow in (r["real_dam_animal_id"], r["genetic_dam_animal_id"]):
            donor += 1
            continue
        cand.append(r)

    # twins: same dam within the window = one calving (chained, as the R draft)
    per_cow = defaultdict(list)
    for r in cand:
        per_cow[r["dam_animal_id"]].append(r)
    lact = []
    for cow, calves in per_cow.items():
        calves.sort(key=lambda r: (r["birth_date"], r["id"]))
        groups = []
        for r in calves:
            if groups and (r["birth_date"] - groups[-1][-1]["birth_date"]).days <= TWIN_WINDOW_DAYS:
                groups[-1].append(r)
            else:
                groups.append([r])
        for k, g in enumerate(groups, 1):
            lact.append((cow, k, g))

    labels, sstat, _ = win.assign([date_to_days(g[0]["birth_date"]) for _, _, g in lact])

    rows = []
    for (cow, k, g), lab, st in zip(lact, labels, sstat):
        dam = by_id.get(cow)
        meth = sorted({r["conception_method"] for r in g if r["conception_method"] is not None})
        rows.append({
            "lactation_id": f"{cow}_{k}", "cow_id": cow,
            "cow_ear_tag": dam["ear_tag"] if dam else None,
            "cow_name": dam["name"] if dam else None,
            "cow_status": dam["status"] if dam else None,
            "cow_found": dam is not None,
            "dam_reference": bool(dam and dam["status"] == "Reference"),
            "calving_date": g[0]["birth_date"], "parity": k,
            "calving_season": lab,
            "season": lab.split(" ")[0] if lab else None,
            "season_year": int(lab.split(" ")[1]) if lab else None,
            "season_status": st,
            "n_calves": len(g),
            "n_calves_reference": sum(r["status"] == "Reference" for r in g),
            "n_calves_purchased": sum(r["purchased"] is True for r in g),
            "calf_ids": ";".join(r["id"] for r in g),
            "calf_sexes": ";".join(sorted({r["sex"] for r in g if r["sex"] is not None})) or None,
            "conception_method": ";".join(meth) or None,
            **_role(g, cow, brd),
        })

    # parity order already in lactation_id; interval to the NEXT calving and season shift
    rows.sort(key=lambda r: (r["cow_id"], r["parity"]))
    for i, r in enumerate(rows):
        nxt = rows[i + 1] if i + 1 < len(rows) and rows[i + 1]["cow_id"] == r["cow_id"] else None
        prv = rows[i - 1] if i > 0 and rows[i - 1]["cow_id"] == r["cow_id"] else None
        r["calving_interval_days"] = (nxt["calving_date"] - r["calving_date"]).days if nxt else None
        r["prev_season"] = prv["season"] if prv else None
        r["flag_season_shift"] = (None if (r["prev_season"] is None or r["season"] is None)
                                  else r["prev_season"] != r["season"])

    t = pa.Table.from_pylist(rows, schema=SCHEMA)

    print(f"=== cow_lactations: {t.num_rows} calvings, {len(per_cow)} cows ===")
    print("season_status:", dict(Counter(sstat)))
    print("dam_reference:", sum(r["dam_reference"] for r in rows),
          "| dam id not in animals:", sum(not r["cow_found"] for r in rows),
          "| twins+ :", sum(r["n_calves"] > 1 for r in rows),
          "| with a Reference calf:", sum(r["n_calves_reference"] > 0 for r in rows))
    print("dam_role:", dict(Counter(r["dam_role"] for r in rows)),
          "| conflicts:", sum(r["flag_role_conflict"] for r in rows),
          "| breeding link on another cow:", sum(r["flag_breeding_link_other_cow"] for r in rows))
    print("recipient evidence:", dict(Counter(r["dam_role_source"] for r in rows if r["dam_role"] == "recipient")))

    ex.reset()
    ex.add("cow_lactations.parquet",
           "donor's ET-genetic calf (dam == genetic/real dam) - she did not carry it",
           n_records=donor, n_animals=donor,
           detail="conception_method == ET and dam_animal_id equals real/genetic dam; "
                  "the recipient that carried it is not linked to the calf",
           recoverable=False)
    ex.add("cow_lactations.parquet",
           "calf has a dam but no birth date - calving date unknown",
           n_records=no_date, n_animals=no_date,
           detail="recoverable only if the birth date is entered in CattleMax",
           recoverable=False)
    write_silver(t, cfg.silver, "cow_lactations")
    ex.write(cfg.silver)
    return t


def main() -> int:
    cfg = cm_config(sys.argv[1] if len(sys.argv) > 1 else None)   # pull folder or account id
    cm_announce(cfg)
    build(cfg)
    return 0


if __name__ == "__main__":
    sys.exit(main())
