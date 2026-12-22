"""herd_presence + animals + breedings.csv -> animal_phases.parquet : ONE ROW PER
ANIMAL PER STAGE, so "how many animals are in each stage on date d" and "what
day of its stage was the animal on when this event happened" are both one
lookup. One model for every head count (LVR 2026-12-22: "lets simplify").

Cut points (LVR 2026-12-22): birth, weaning, 1 year of age, 1st breeding
(and, for heifers, 1st calving - "cows are not cows until they calve").

  nursing        birth -> weaning_date, or -> 1 year if no weaning date is
                 recorded (end_source "1_year_no_weaning_date": no weaning
                 date is ever invented; the stage simply ends at the 1-year cut)
  weaned         weaning_date -> 1 year
  growing        1 year -> 1st breeding; a steer stays here until it leaves
  bred_heifer    1st breeding as a female (breedings.animal_id) -> 1st calving
  cow            1st calving (earliest birth_date of a calf whose
                 dam_animal_id is this animal) -> exit
  breeding_bull  1st use as a sire (breedings.bull_animal_id) -> exit
  unknown        purchased with no birth date, before any breeding or calving

Breeding events override age: an animal bred (or calving, or siring) before
1 year goes straight to that stage. A weaning date on or after the 1-year
birthday does not create a weaned stage. Sale or death ends whatever stage
the animal is in.

Intervals are half-open: in a stage on day d when in_herd_start <= d <
phase_end (phase_end empty = still in it) - the same rule as herd_presence,
whose exit_date is the first day the animal is gone. phase_start is the TRUE
start (can precede a purchase); in_herd_start is when the animal was here in
that stage. Day of stage = date - phase_start, meaningful when start_recorded.

An animal that entered and left on the same day keeps one zero-length row
(its stage at exit, never counted as present). Unplaceable animals
(herd_presence.placed = false) get no rows; they are already in the ledger.

    python -m cattlemax.build_animal_phases
"""
from __future__ import annotations

import datetime as dt
import sys
from collections import Counter

import pyarrow as pa

from . import exclusions as ex
from .config import Config, cm_announce, cm_config
from .io import read_export_csv, read_silver, to_date, write_silver

# export files/columns this step reads - check_data refuses a pull that lacks them
READS = {"breedings.csv": ["id", "animal_id", "bull_animal_id", "breeding_date"]}

STAGE_OF_EVENT = {"first_breeding": "bred_heifer", "first_calving": "cow",
                  "first_sire_use": "breeding_bull"}
RECORDED_STARTS = {"birth_date", "weaning_date", "1_year", *STAGE_OF_EVENT}

SCHEMA = pa.schema([
    ("animal_id", pa.string()), ("phase_seq", pa.int32()), ("phase", pa.string()),
    ("phase_start", pa.date32()), ("start_source", pa.string()), ("start_recorded", pa.bool_()),
    ("in_herd_start", pa.date32()),
    ("phase_end", pa.date32()), ("end_source", pa.string()),
    ("weaning_recorded", pa.bool_()),
    ("sex", pa.string()), ("birth_date", pa.date32()), ("purchased", pa.bool_()),
])


def _add_years(d: dt.date, n: int) -> dt.date:
    try:
        return d.replace(year=d.year + n)
    except ValueError:                        # 29 Feb -> 28 Feb
        return d.replace(year=d.year + n, day=28)


def _first(ev: dict, key: str, d: dt.date | None) -> None:
    if d is not None and (key not in ev or d < ev[key]):
        ev[key] = d


def repro_points(ev: dict) -> list[tuple]:
    """[(date, source)] breeding-stage starts, in order. A first breeding on or
    after the first calving adds no bred-heifer stage."""
    pts = sorted((d, k) for k, d in ev.items() if k in STAGE_OF_EVENT)
    fc = ev.get("first_calving")
    return [(d, k) for d, k in pts if not (k == "first_breeding" and fc is not None and d >= fc)]


def timeline(birth, wean, ev: dict) -> list[list]:
    """-> [[stage, start, start_source, end, end_source]] from birth, open-ended,
    before exit and herd-stay clipping. Pure rule; no I/O."""
    pre = []
    if birth is not None:
        yr1 = _add_years(birth, 1)
        if wean is not None and birth <= wean < yr1:
            pre = [["nursing", birth, "birth_date", wean, "weaning_date"],
                   ["weaned", wean, "weaning_date", yr1, "1_year"]]
        else:
            pre = [["nursing", birth, "birth_date", yr1, "1_year_no_weaning_date" if wean is None
                    or wean < birth else "1_year"]]
        pre.append(["growing", yr1, "1_year", None, "open"])
    pts = repro_points(ev)
    if pts:
        r0 = pts[0][0]
        pre = [s for s in pre if s[1] < r0]
        if pre and (pre[-1][3] is None or pre[-1][3] > r0):
            pre[-1][3], pre[-1][4] = r0, pts[0][1]
        post = []
        for i, (d, k) in enumerate(pts):
            nd, nk = pts[i + 1] if i + 1 < len(pts) else (None, "open")
            post.append([STAGE_OF_EVENT[k], d, k, nd, nk])
        return pre + post
    return pre


def build(cfg: Config) -> pa.Table:
    pres = read_silver(cfg.silver, "herd_presence").to_pylist()
    a = {r["id"]: r for r in read_silver(cfg.silver, "animals").to_pylist()}
    _, b = read_export_csv(cfg.pull_dir / "breedings.csv")
    events: dict[str, dict] = {}
    for i in range(len(b["id"])):
        d = to_date(b["breeding_date"][i])
        if b["animal_id"][i]:
            _first(events.setdefault(b["animal_id"][i], {}), "first_breeding", d)
        if b["bull_animal_id"][i]:
            _first(events.setdefault(b["bull_animal_id"][i], {}), "first_sire_use", d)
    for r in a.values():                       # every calf record, Reference calves included
        if r["dam_animal_id"]:
            _first(events.setdefault(r["dam_animal_id"], {}), "first_calving", r["birth_date"])

    rows, notes = [], Counter()
    for p in pres:
        if not p["placed"]:
            continue
        aid, birth, entry, exit_d, exit_src = (p["animal_id"], p["birth_date"], p["entry_date"],
                                               p["exit_date"], p["exit_type"])
        raw = events.get(aid, {})
        ev = {k: d for k, d in raw.items() if birth is None or d >= birth}
        if len(ev) < len(raw):
            notes["breeding/calving event dated before birth (ignored)"] += 1
        wean = a[aid]["weaning_date"]
        segs = timeline(birth, wean, ev)
        if birth is None:                      # purchased, no birth date
            notes["purchased, no birth date"] += 1
            if not segs or segs[0][1] > entry:
                segs = [["unknown", entry, "purchase_date", segs[0][1] if segs else None,
                         segs[0][2] if segs else "open"]] + segs
        # sale/death ends whatever stage the animal is in
        if exit_d is not None:
            segs = [s for s in segs if s[1] < exit_d] or segs[:1]
            last = segs[-1]
            if last[3] is None or last[3] > exit_d:
                last[3], last[4] = exit_d, exit_src
        kept = []
        for ph, s, ssrc, en, esrc in segs:
            hs = max(s, entry)
            if en is not None and en <= hs:    # no day in the herd in this stage
                continue
            kept.append((ph, s, ssrc, hs, en, esrc))
        if not kept:                           # entered and left the same day: keep its exit stage
            notes["no day in the herd (entry_date == exit_date, or exit before entry)"] += 1
            # stage in effect on the entry day
            cur = next((sg for sg in reversed(segs) if sg[1] <= entry), segs[0] if segs else None)
            if cur is None:
                continue
            kept = [(cur[0], cur[1], cur[2], entry, exit_d if exit_d is not None else entry, exit_src)]
        for k, (ph, s, ssrc, hs, en, esrc) in enumerate(kept, 1):
            rows.append({"animal_id": aid, "phase_seq": k, "phase": ph, "phase_start": s,
                         "start_source": ssrc, "start_recorded": ssrc in RECORDED_STARTS,
                         "in_herd_start": hs, "phase_end": en, "end_source": esrc,
                         "weaning_recorded": wean is not None,
                         "sex": p["sex"], "birth_date": birth, "purchased": p["purchased"]})
    t = pa.Table.from_pylist(rows, schema=SCHEMA)

    print("stage rows:", t.num_rows, "for", len({r["animal_id"] for r in rows}), "animals")
    print("by stage:", dict(Counter(r["phase"] for r in rows)))
    print("nursing ends:", dict(Counter(r["end_source"] for r in rows if r["phase"] == "nursing")))
    for k2, v in notes.items():
        print(f"  note - {k2}: {v}")
    ex.reset()
    k0 = "no day in the herd (entry_date == exit_date, or exit before entry)"
    if notes[k0]:
        ex.add("animal_phases.parquet", k0, notes[k0], notes[k0],
               "kept as one zero-length row (stage at exit); never counted as present; "
               "counted in sold/died per month", False)
    ex.write(cfg.silver)
    write_silver(t, cfg.silver, "animal_phases")
    return t


def main() -> int:
    cfg = cm_config(sys.argv[1] if len(sys.argv) > 1 else None)   # pull folder or account id
    cm_announce(cfg)
    build(cfg)
    return 0


if __name__ == "__main__":
    sys.exit(main())
