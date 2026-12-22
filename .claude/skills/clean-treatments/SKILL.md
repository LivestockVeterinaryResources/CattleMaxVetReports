---
name: clean-treatments
description: Cleans up a herd's CattleMax diagnoses and medications - maps every recorded spelling to a clean name and a group (disease group / product class), gets the user's approval, and builds the treatments table that disease reports read. Use when the user wants to clean up, group, standardise or review diagnoses, treatments or medications, before any disease or treatment report, or when build_treatments refuses because the lists are not approved. Run setup-herd first (the herd's tables must exist).
---

# Clean up diagnoses and treatments

CattleMax `diagnosis` and `medication` are free text. One disease arrives under
many spellings ("PINK EYE", "PInkeye", "Pink Eye"); many "diagnoses" are not
diseases ("AI Set-Up", "Fall Vaccines", "5"); some medication entries list
several products. This skill maps **every spelling** to a **clean name** and a
**group**, and the user approves it. The engine applies the approved lists; it
never guesses a new spelling.

Plain words, one step at a time, **one question at a time**. The user may be a
producer, staff or a vet.

## The two lists - the user chooses, per herd

- **Master list** - `reference/treatment_lists/{diagnoses,medications}.csv`,
  shared in the (public) repository: names and groups only, no counts, no
  dates, no farm names. Every herd that uses it benefits from earlier approvals.
  A herd on the master list also reads its own herd list first, which is where
  any spelling that must stay private goes.
- **Herd list** - `data/treatment_lists/<account>/`, this computer only
  (gitignored). Starts empty, or as a copy of the master (`--start-from-master`).

Columns: `raw_value, clean_name, group, status, approved_by, approved_date, note,
report_flag`. `status` is `suggested` (drafted - **not** approved) or `approved`.
Matching ignores case and runs of spaces only.

Conventions LVR set (2026-12-22):
- **Other** (both lists): not known - the clean name is the spelling **as
  entered**, and reports show it that way.
- **Unclear entry** (diagnoses): bare numbers and the like. Their meaning is
  farm-specific; define it in that herd's own list if the user knows it.
- **report_flag**: text every report shows where that spelling appears (e.g.
  "Iodine 7%": 7% is not appropriate for navels; a gentle iodine is needed).
- A note starting **ASK THE USER** (e.g. "Type A"): before approving, run
  `uv run python -m cattlemax.treatment_lists pattern <herd> --medication "<spelling>"`
  (or `--diagnosis`) and show the user which animals got it, at what stage and
  in which months; let them say what it is. Their answer is about **their**
  herd: write it into that herd's own list (it overrides the master), not the
  master. Until they define it, it is reported as entered.
- **Context rule**: "Navel" given with a navel-care product is navel care (not
  disease); with anything else it stays navel infection
  (`CONTEXT_RULES` in `cattlemax/build_treatments.py`). Products such as
  Tri-Shield or oxytocin are read with the diagnosis on the same record.

**Privacy.** A spelling containing a word from a local herd's name never goes
in the master list. Names come from the folders in `data/`, `config/herds.csv`,
and `data/treatment_lists/private_words.txt` (one name per line, gitignored).
**A herd whose export is not in `data/` is protected only if it is in
`private_words.txt`** - add it before reviewing. `check` refuses a master list
that holds one.

## Steps

1. **Choose the list - ASK** (first time for a herd only; the choice is saved in
   `data/treatment_lists/<account>/settings.csv`). Explain both options in two
   lines and ask which.

2. **Review.**
   ```
   uv run python -m cattlemax.treatment_lists review <herd> --list master|herd
   ```
   Writes `treatment_lists_review_{diagnoses,medications}.csv` to
   `data/silver-data/<pull>/` (every spelling in this pull, its count, its clean
   name and group, and its state: approved / suggested / unassigned). New
   spellings are added to the chosen list with no group.

3. **Fill in unassigned spellings.** Draft a clean name and group for each and
   write them into the list file with `status = suggested` and a `note` where
   you are unsure. Use the groups already in the list; a new group is the
   user's call. Never put a herd's name, a person's name or a count in the
   master list. Run `uv run python -m cattlemax.treatment_lists check` after
   editing a master list.

4. **Show the user the groups - ASK.** Group by group, with the record counts
   from the review file, the `suggested` rows first, and every row with a
   `note`. Make the changes they ask for. Describe what is recorded; do not call
   a spelling wrong (golden rule 14). Where a spelling is ambiguous (a number, a
   protocol name, "Sick") say so and let them choose the group.

5. **Approve - only after the user says yes, with their name.**
   ```
   uv run python -m cattlemax.treatment_lists approve <herd> --by <name>
   ```
   Marks every row this herd uses as approved and stamps a fingerprint. It
   refuses while any spelling is unassigned.

6. **Build the table.**
   ```
   uv run python -m cattlemax.build_treatments <herd>
   ```
   `treatments.parquet` in `data/silver-data/<pull>/`: one row per treatment
   record, raw values kept, clean diagnosis / disease group, clean product /
   product class, and the animal's **stage on the treatment date**. Nothing is
   dropped; a row with no stage carries the reason. It refuses if the lists
   changed after approval - review and approve again.

7. **Commit only the master lists** (if they changed), and only with the user's
   OK. Before committing, run `check` and confirm no herd file, count or farm
   name is in a tracked path.

## Rules that bite here

- A group is a **user decision**. Suggestions are labelled `suggested` until
  the user approves them by name.
- Groups describe what was **recorded**. A treatment record is not a disease
  case; how records become cases is decided in the report, with the user.
- Read export CSVs only through `cattlemax.io.read_export_csv` (golden rule 5).
