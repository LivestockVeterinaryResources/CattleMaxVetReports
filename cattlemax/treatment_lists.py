"""Diagnosis and medication clean-up lists: the deterministic step behind the
clean-treatments skill.

CattleMax's `diagnosis` and `medication` are free text. The same disease or
product arrives under many spellings ("PINK EYE" / "PInkeye" / "Pink Eye"),
and many "diagnoses" are not diseases at all ("AI Set-Up", "Fall Vaccines").
A LIST maps every recorded spelling to a clean name and a group:

  diagnoses.csv    raw_value -> clean_name (the diagnosis)  -> group (disease group)
  medications.csv  raw_value -> clean_name (the product)    -> group (product class)

Columns: raw_value, clean_name, group, status, approved_by, approved_date, note.
status is "suggested" (drafted, NOT approved) or "approved". A row with no
clean_name or group is unassigned. Matching ignores case and runs of spaces
("PINK  EYE" = "Pink Eye"); nothing else is fuzzy - a new spelling is shown as
unassigned, never guessed.

TWO KINDS OF LIST (LVR 2026-12-22 - the user chooses, per herd):
  master  reference/treatment_lists/      shared in the repository. Names and
                                          groups only - no counts, no dates.
  herd    data/treatment_lists/<account>/  this computer only (gitignored).
A herd set to "master" also reads its herd list first, so a value that must
not go public, or a herd-specific call, can live there. A herd set to "herd"
reads only its herd list.

PRIVACY. The repository is public. A spelling that contains a word from any
local herd's name (folder names in data/, config/herds.csv, and the names
listed in data/treatment_lists/private_words.txt - one per line, gitignored)
is never written to the master list; it goes to the herd list, and `check`
refuses a master list that holds one. A herd whose export is not in data/ is
protected only if its name is in private_words.txt.

APPROVAL is enforced, as for calving seasons: build_treatments refuses to run
until this pull's lists are APPROVED and the mapping it would use is exactly
the one that was approved (a fingerprint in the meta file).

    python -m cattlemax.treatment_lists review  <herd> [--list master|herd] [--start-from-master]
    python -m cattlemax.treatment_lists approve <herd> --by <name>
    python -m cattlemax.treatment_lists check   [<herd>]
    python -m cattlemax.treatment_lists pattern <herd> --medication "<spelling>"   (or --diagnosis)

report_flag: optional text a report shows wherever that spelling appears
(e.g. a product to raise with the producer). A note starting "ASK THE USER"
marks a spelling only the herd's own user can explain: show them `pattern`
(which animals, at what stage, in which months) before approving it.

Outputs (gitignored, in data/silver-data/<pull>/): treatment_lists_review_
diagnoses.csv and _medications.csv (every spelling in this pull, its count and
what it maps to), treatment_lists_meta.csv (list choice, PENDING/APPROVED,
fingerprint).
"""
from __future__ import annotations

import argparse
import csv
import datetime as dt
import hashlib
import re
import sys
from collections import Counter
from pathlib import Path

from .config import Config, PullRequired, cm_config, cm_herd, cm_pulls
from .io import read_export_csv

KINDS = {"diagnoses": "diagnosis", "medications": "medication"}   # list -> treatments.csv column
GROUP_WORD = {"diagnoses": "disease group", "medications": "product class"}
COLUMNS = ["raw_value", "clean_name", "group", "status", "approved_by", "approved_date", "note",
           "report_flag"]
OPTIONAL = {"report_flag"}      # text a report shows wherever this spelling appears (LVR 2026-12-22)
ASK_PREFIX = "ASK THE USER"     # a note starting with this: show `pattern` to the herd's user before approving
CHOICES = ("master", "herd")
# words in herd names that identify nobody - everything else in a herd name is private
GENERIC = {"farm", "farms", "inc", "llc", "ltd", "co", "company", "ranch", "ranches", "cattle",
           "the", "and", "of", "land", "livestock"}


class ListsNotApproved(Exception):
    pass


def norm(v: str) -> str:
    return " ".join(v.split()).lower()


# ---------------------------------------------------------------- locations
def master_dir(cfg: Config) -> Path:
    return cfg.root / "reference" / "treatment_lists"


def herd_dir(cfg: Config) -> Path:
    return cfg.root / "data" / "treatment_lists" / cfg.account


def settings_file(cfg: Config) -> Path:
    return herd_dir(cfg) / "settings.csv"


def meta_file(cfg: Config) -> Path:
    return cfg.silver / "treatment_lists_meta.csv"


# ---------------------------------------------------------------- list I/O
def read_list(path: Path) -> list[dict]:
    if not path.is_file():
        return []
    names, cols = read_export_csv(path)
    missing = [c for c in COLUMNS if c not in cols and c not in OPTIONAL]
    if missing:
        raise ValueError(f"{path}: missing column(s) {missing}")
    n = len(cols["raw_value"])
    return [{c: ((cols[c][i] if c in cols else None) or "") for c in COLUMNS} for i in range(n)]


def write_list(path: Path, rows: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    rows = sorted(rows, key=lambda r: (r["group"] == "", r["group"].lower(),
                                       r["clean_name"].lower(), norm(r["raw_value"])))
    with open(path, "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=COLUMNS)
        w.writeheader()
        w.writerows(rows)


def index(rows: list[dict], path: Path) -> dict:
    ix = {}
    for r in rows:
        k = norm(r["raw_value"])
        if not k:
            raise ValueError(f"{path}: a row has an empty raw_value")
        if k in ix:
            raise ValueError(f"{path}: '{r['raw_value']}' is listed twice (case and spaces are ignored)")
        ix[k] = r
    return ix


# ---------------------------------------------------------------- privacy
def private_words_file(cfg: Config) -> Path:
    """Extra names to keep out of the master list - one per line, this computer only.
    Herds whose exports are NOT in data/ are only protected if they are listed here."""
    return cfg.root / "data" / "treatment_lists" / "private_words.txt"


def private_words(cfg: Config) -> set[str]:
    words: set[str] = set()
    names = []
    for p in cm_pulls(cfg.root):
        m = re.match(r"^[0-9]+_(.+)_[0-9]{12}$", p)
        names.append(m.group(1) if m else p)
        names.append(cm_herd(p, cfg.root)["display_name"])
    hf = cfg.root / "config" / "herds.csv"
    if hf.is_file():                          # read as cm_herd reads it
        with open(hf, newline="", encoding="utf-8-sig") as fh:
            names += [r.get("display_name") or "" for r in csv.DictReader(fh)]
    pf = private_words_file(cfg)
    if pf.is_file():
        names += [ln.strip() for ln in pf.read_text(encoding="utf-8").splitlines()
                  if ln.strip() and not ln.lstrip().startswith("#")]
    for n in names:
        for w in re.split(r"[^a-z0-9]+", n.lower()):
            if len(w) >= 3 and w not in GENERIC and not w.isdigit():
                words.add(w)
    return words


def is_private(value: str, words: set[str]) -> bool:
    return any(w in words for w in re.split(r"[^a-z0-9]+", value.lower()))


# ---------------------------------------------------------------- choice
def read_choice(cfg: Config) -> str | None:
    f = settings_file(cfg)
    if not f.is_file():
        return None
    _, s = read_export_csv(f)
    v = (s.get("list") or [None])[0]
    return v if v in CHOICES else None


def write_choice(cfg: Config, choice: str) -> None:
    f = settings_file(cfg)
    f.parent.mkdir(parents=True, exist_ok=True)
    with open(f, "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["list", "set_on"])
        w.writerow([choice, dt.date.today().isoformat()])


# ---------------------------------------------------------------- lookup
def load(cfg: Config, kind: str, choice: str) -> tuple[dict, dict]:
    """(herd index, master index) for one kind; master is empty in herd mode."""
    hp, mp = herd_dir(cfg) / f"{kind}.csv", master_dir(cfg) / f"{kind}.csv"
    h = index(read_list(hp), hp)
    m = index(read_list(mp), mp) if choice == "master" else {}
    return h, m


def lookup(k: str, h: dict, m: dict) -> tuple[dict | None, str]:
    if k in h:
        return h[k], "herd"
    if k in m:
        return m[k], "master"
    return None, ""


def seen_values(cfg: Config, kind: str) -> Counter:
    """Every spelling recorded in this pull, exactly as recorded, with its count."""
    _, t = read_export_csv(cfg.pull_dir / "treatments.csv")
    return Counter(v for v in t[KINDS[kind]] if v is not None)


def mapping(cfg: Config, choice: str) -> dict:
    """{kind: {key: (clean_name, group, status, source, report_flag)}} for the keys seen in this pull."""
    out = {}
    for kind in KINDS:
        h, m = load(cfg, kind, choice)
        out[kind] = {}
        for v in seen_values(cfg, kind):
            r, src = lookup(norm(v), h, m)
            out[kind][norm(v)] = ((r["clean_name"], r["group"], r["status"], src, r["report_flag"])
                                  if r else ("", "", "", "", ""))
    return out


def fingerprint(choice: str, mp: dict) -> str:
    h = hashlib.sha256(choice.encode())
    for kind in sorted(mp):
        for k in sorted(mp[kind]):
            h.update(("\x1f".join((kind, k, *mp[kind][k]))).encode())
    return h.hexdigest()[:16]


# ---------------------------------------------------------------- commands
def review(cfg: Config, choice: str | None, start_from_master: bool = False) -> dict:
    stored = read_choice(cfg)
    if choice is None:
        choice = stored
    if choice is None:
        raise PullRequired("No list chosen for this herd yet. Re-run with --list master "
                           "(the shared list in the repository) or --list herd (this computer only).")
    if choice != stored:
        write_choice(cfg, choice)
    words = private_words(cfg)
    summary = {}
    for kind in KINDS:
        hp, mp = herd_dir(cfg) / f"{kind}.csv", master_dir(cfg) / f"{kind}.csv"
        hrows, mrows = read_list(hp), read_list(mp)
        if choice == "herd" and not hp.is_file() and start_from_master:
            hrows = [dict(r, status="suggested", approved_by="", approved_date="",
                          note=(r["note"] + " (copied from the master list)").strip()) for r in mrows]
        h, m = index(hrows, hp), index(mrows, mp) if choice == "master" else {}
        seen = seen_values(cfg, kind)

        # every spelling gets a row to fill in: private ones (and every one, in herd mode) in the herd list
        added_h, added_m = [], []
        for v in sorted(seen, key=lambda v: -seen[v]):
            k = norm(v)
            if lookup(k, h, m)[0] is not None:
                continue
            row = {c: "" for c in COLUMNS}
            row["raw_value"] = " ".join(v.split())
            if choice == "herd" or is_private(v, words):
                if choice == "master":
                    row["note"] = "kept out of the master list: contains a herd's name"
                h[k] = row
                added_h.append(row)
            else:
                m[k] = row
                added_m.append(row)
        if added_h or (choice == "herd" and not hp.is_file()):
            write_list(hp, list(h.values()))
        if added_m:
            write_list(mp, list(m.values()))

        rows = []
        for v, n in seen.most_common():
            r, src = lookup(norm(v), h, m)
            state = ("unassigned" if not (r["clean_name"] and r["group"]) else r["status"] or "suggested")
            rows.append({"raw_value": v, "n_records": n, "clean_name": r["clean_name"],
                         "group": r["group"], "state": state, "list": src})
        out = cfg.silver / f"treatment_lists_review_{kind}.csv"
        with open(out, "w", newline="", encoding="utf-8") as fh:
            w = csv.DictWriter(fh, fieldnames=list(rows[0]) if rows else ["raw_value"])
            w.writeheader()
            w.writerows(rows)
        summary[kind] = {"spellings": len(rows), "records": sum(seen.values()),
                         "states": Counter(r["state"] for r in rows),
                         "added_master": len(added_m), "added_herd": len(added_h), "file": out}

    with open(meta_file(cfg), "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["pull", "list", "approved", "approved_by", "approved_on", "fingerprint"])
        w.writerow([cfg.pull, choice, "PENDING", "", "", ""])

    print(f"list in use: {choice}" + (" (the shared master list, with this herd's own list read first)"
                                      if choice == "master" else " (this computer only)"))
    for kind, s in summary.items():
        st = s["states"]
        print(f"\n{kind}: {s['spellings']} spellings on {s['records']} treatment records - "
              f"approved {st['approved']}, suggested {st['suggested']}, unassigned {st['unassigned']}")
        if s["added_master"] or s["added_herd"]:
            print(f"  new spellings added to fill in: master list {s['added_master']}, "
                  f"herd list {s['added_herd']}")
        print("  review:", s["file"])
    print("\napproval : PENDING - fill in every unassigned spelling, show the user the groups, then")
    print(f"           python -m cattlemax.treatment_lists approve {cfg.pull} --by <name>")
    return summary


def approve(cfg: Config, by: str) -> None:
    mf = meta_file(cfg)
    if not mf.is_file():
        raise FileNotFoundError(f"{mf} - run `review` first")
    _, meta = read_export_csv(mf)
    choice = meta["list"][0]
    words = private_words(cfg)
    gaps = []
    today = dt.date.today().isoformat()
    for kind in KINDS:
        hp, mp = herd_dir(cfg) / f"{kind}.csv", master_dir(cfg) / f"{kind}.csv"
        hrows, mrows = read_list(hp), read_list(mp)
        h, m = index(hrows, hp), index(mrows, mp) if choice == "master" else {}
        touched = {"herd": False, "master": False}
        for v in seen_values(cfg, kind):
            r, src = lookup(norm(v), h, m)
            if r is None or not (r["clean_name"] and r["group"]):
                gaps.append(f"{kind}: {v!r}")
                continue
            if src == "master" and is_private(v, words):
                raise ValueError(f"master list holds a private spelling: {v!r} - move it to the herd list")
            if r["status"] != "approved":
                r.update(status="approved", approved_by=by, approved_date=today)
                touched[src] = True
        if gaps:
            continue
        if touched["herd"]:
            write_list(hp, hrows)
        if touched["master"]:
            write_list(mp, mrows)
    if gaps:
        raise ListsNotApproved(f"{len(gaps)} spelling(s) have no clean name or group yet:\n  "
                               + "\n  ".join(gaps[:40]) + ("\n  ..." if len(gaps) > 40 else ""))
    fp = fingerprint(choice, mapping(cfg, choice))
    with open(mf, "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["pull", "list", "approved", "approved_by", "approved_on", "fingerprint"])
        w.writerow([cfg.pull, choice, "APPROVED", by, today, fp])
    print(f"treatment lists APPROVED by {by} for pull {cfg.pull} ({choice} list, fingerprint {fp})")


def require_approved(cfg: Config) -> dict:
    """The approved mapping for this pull, or refuse (golden rule 3)."""
    mf = meta_file(cfg)
    if not mf.is_file():
        raise ListsNotApproved("treatment lists not reviewed for this pull - run "
                               f"`python -m cattlemax.treatment_lists review {cfg.pull}`")
    _, meta = read_export_csv(mf)
    if meta["approved"][0] != "APPROVED":
        raise ListsNotApproved("treatment lists are PENDING for this pull - approve them first")
    choice = meta["list"][0]
    mp = mapping(cfg, choice)
    if fingerprint(choice, mp) != meta["fingerprint"][0]:
        raise ListsNotApproved("the lists changed after they were approved - review and approve again")
    return mp


def pattern(cfg: Config, kind: str, value: str) -> None:
    """Who got this spelling and when: records by stage and sex, and by month -
    what the herd's user needs to see to say what an unclear entry means."""
    from .io import read_silver, to_date
    from .metrics.phases import LABELS, tag_events
    _, t = read_export_csv(cfg.pull_dir / "treatments.csv")
    col, k = KINDS[kind], norm(value)
    ev = [{"animal_id": t["animal_id"][i], "date": to_date(t["treatment_date"][i])}
          for i in range(len(t["id"])) if t[col][i] and norm(t[col][i]) == k]
    if not ev:
        print(f"no treatment record in this pull has {col} '{value}'")
        return
    sex = {r["id"]: r["sex"] for r in read_silver(cfg.silver, "animals").to_pylist()}
    tagged = tag_events(read_silver(cfg.silver, "animal_phases").to_pylist(),
                        [e for e in ev if e["date"] is not None])
    print(f"{col} '{value}': {len(ev)} records on {len({e['animal_id'] for e in ev})} animals")
    st = Counter((LABELS.get(e["phase"], "no stage on that date"), sex.get(e["animal_id"]) or "no sex recorded")
                 for e in tagged)
    print("\nby stage and sex on the treatment date:")
    for (s, x), n in st.most_common():
        print(f"  {n:6}  {s} - {x}")
    print(f"  {len(ev) - len(tagged):6}  no treatment date" if len(ev) > len(tagged) else "", end="")
    mo = Counter(e["date"].strftime("%Y-%m") for e in tagged)
    print("\nby month:")
    for m in sorted(mo):
        print(f"  {m}  {mo[m]:6}")


def check(cfg: Config) -> int:
    """Validate both master lists: columns, duplicates, statuses, no private spelling."""
    words, bad = private_words(cfg), 0
    for kind in KINDS:
        p = master_dir(cfg) / f"{kind}.csv"
        rows = read_list(p)
        index(rows, p)
        for r in rows:
            if r["status"] not in ("", "suggested", "approved"):
                print(f"{p.name}: unknown status {r['status']!r} on {r['raw_value']!r}"); bad += 1
            if is_private(r["raw_value"], words) or is_private(r["clean_name"], words) \
                    or is_private(r["note"], words):
                print(f"{p.name}: PRIVATE - contains a herd's name: {r['raw_value']!r}"); bad += 1
        st = Counter(r["status"] or "unassigned" for r in rows)
        print(f"{p.name}: {len(rows)} spellings - {dict(st)}")
    print("PASS" if not bad else f"FAIL: {bad} problem(s)")
    return 0 if not bad else 1


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(prog="python -m cattlemax.treatment_lists")
    ap.add_argument("command", choices=["review", "approve", "check", "pattern"])
    ap.add_argument("pull", nargs="?", help="pull folder or account id")
    ap.add_argument("--medication", help="pattern: a medication spelling")
    ap.add_argument("--diagnosis", help="pattern: a diagnosis spelling")
    ap.add_argument("--list", choices=CHOICES, help="master (shared, in the repository) or herd (this computer only)")
    ap.add_argument("--start-from-master", action="store_true",
                    help="with --list herd: start a new herd list as a copy of the master list")
    ap.add_argument("--by", help="who approved (approve)")
    a = ap.parse_args(argv)
    try:
        cfg = cm_config(a.pull)
        if a.command == "review":
            review(cfg, a.list, a.start_from_master)
        elif a.command == "approve":
            if not a.by:
                ap.error("approve needs --by <name>")
            approve(cfg, a.by)
        elif a.command == "pattern":
            if bool(a.medication) == bool(a.diagnosis):
                ap.error("pattern needs exactly one of --medication or --diagnosis")
            pattern(cfg, "medications" if a.medication else "diagnoses", a.medication or a.diagnosis)
        else:
            return check(cfg)
    except (PullRequired, ListsNotApproved, ValueError) as e:
        print("STOP:", e, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
