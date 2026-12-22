---
name: setup-herd
description: First-run setup for CattleMax Explorer - installs everything, then sets up a NEW herd's data, then produces reports. Use when a new pull folder is dropped in data/, when the user says "set up this herd", "new farm/client", "onboard a herd", "install", or before building silver tables for a herd that has not been validated yet. Not for re-running an already-approved herd's pipeline.
---

# Set up a new herd

Three phases, always in this order: **install → data setup → reports.** The user
should never hit an install in the middle of data setup — every prerequisite is
checked and installed up front, in one go (LVR 2026-12-21). Each data step
**stops for the user** where judgment is required — the engine computes, the
user approves.

## Public-repo discipline (this repo is going public)

Everything this skill generates is derived from real calving dates and counts —
**proprietary client data**. Never commit any of it. All outputs go to a
**gitignored** directory (`data/silver-data/<pull>/` or `data/derived/`). The repo
ships the *method*; the *answer* stays on the client's machine. Before finishing,
confirm nothing herd-specific (counts, dates, farm names, the approval graphic)
has landed in a tracked path.

## Phase 1 — Install (once per machine)

1. **Check everything at once.** If `uv` is on the PATH, run
   `uv run python -m cattlemax.check_install`; otherwise uv itself is the first missing
   item. The install check covers uv, Python, every package (including matplotlib for
   the approval graphic), and whether an export folder is in `data/`. Reports
   are plain HTML written by Python, so nothing else is needed.
2. **One ask, then install it all.** Show the user the complete list of what is
   missing and the exact commands, in one message, and ask once to install all
   of it. Then run them in the order the install check prints (uv first — it installs
   Python and the packages: `uv sync --extra plot`). A new terminal may be
   needed for a freshly installed program to appear on the PATH.
3. **Re-run the install check until it says READY.** Do not start Phase 2 with anything
   missing — a data step that stops for an install is exactly what this phase
   exists to prevent.

## Phase 2 — Data setup (once per herd)

Work through these in order. Pause after each one that says **ASK** — do not
chain past the user's sign-off.

1. **Identify the herd — ASK if more than one.** Herds are found by folder
   name only: each CattleMax export is an unzipped folder
   `data/{accountid}_{name}_{YYYYMMDDHHMM}/`. The install check lists every pull it finds
   (and flags zips, which are not read). `data/` can hold many herds and many
   pulls per herd. If there is more than one herd, ask which one to set up.
   From here on pass the herd's **account id** (`<herd>` below) to every
   command - it selects that herd's newest pull. State account id, farm name,
   pull date, and how many pulls exist for this herd. Each pull gets its own
   gitignored table folder, `data/silver-data/<pull>/`, so herds never mix.

2. **Schema check.** `uv run python -m cattlemax.check_data <herd>`. It stops
   only when a file or column the pipeline reads is missing; **ASK** before
   continuing if it does. Other differences are listed, not fatal. Older exports can lack columns the spec expects; that is the
   user's decision, not a fix to make quietly.

3. **Detect calving seasons — ASK.** The heart of setup.

   ```
   uv run python -m cattlemax.calving_seasons <herd>
   ```

   It writes `calving_seasons_approval.csv` (+ `_approval_meta.csv`) and
   `calving_seasons_approval.png` to the gitignored out dir, with
   `approved = PENDING`. **Show the user the PNG
   and the table and ask them to approve the cut points — even if nothing is
   flagged.** The method is distribution-driven with no absolute thresholds, so
   it must be eyeballed on every new farm. Off-season blips are folded into the
   nearest season and marked `flag_offseason` — point those out. A genuinely
   ambiguous one-season-vs-two split is the user's call; ask, don't auto-decide.

   **Small seasons** (n < `review_min_n`, default 40 — LVR's review number, not
   a filter) are marked `flag_small` and listed for review. There is **no hard
   minimum**. Ask the user to accept each small cohort or merge it; never drop
   it on your own.

   **Future-dated births** (born after the pull) are held out of detection with
   status `future_dated` and listed in `calving_seasons_approval_flags.csv` (id, tag, the
   date). Surface them — they are export typos (e.g. a year keyed as 2062 for
   2026). **Never correct or impute** them, even when a plausible date sits in
   another column. Ancient dates are caught separately as `pre_horizon`.

   On approval, record it — only after the user says yes, with their name:

   ```
   uv run python -m cattlemax.calving_seasons approve <herd> --by <name>
   ```

   This is enforced, not a convention: the pipeline refuses to build any
   season-dependent table until the seasons are APPROVED for this pull **and**
   the seasons it recomputes are identical to the ones the user was shown.

4. **Build the tables.** `uv run python -m cattlemax.pipeline <herd>`
   → `animals`, `calving_seasons` (the approved seasons, stored once, with the
   approval stamp), `calves`, `heifers_sale_bulls`, `reference_animals`,
   `cow_lactations` and the exclusions ledger in `data/silver-data/<pull>/`. `calves`
   and `cow_lactations` read their seasons from the stored `calving_seasons`
   table — nothing recomputes them.

5. **Reference / purchased split — ASK.** Show how many rows are `Reference`
   (moved to `reference_animals`, not this herd) and how many are `purchased`
   (kept, but no cohort). Confirm the counts look right for this farm.

6. **Exclusions ledger review.** Show `data/silver-data/<pull>/exclusions.csv`:
   what fell out, why, how many, and whether a rule change could recover it. A
   report that drops records without naming them is not finished (rule 12).

## Phase 3 — Reports

```
uv run python -m cattlemax.report <herd>
```

Writes `reports/herd_inventory_<account>_<pull date>.html` (gitignored; one
self-contained file, emailable): head count by stage each month (nursing calves,
weaned calves, growing, bred heifers, cows, breeding bulls - see
`reference/stage_timeline.svg`), animals sold and died per month, each as a chart
with hover and a table, plus the definitions and a list of every animal left
out of the counts and why. Show the user the "left out" table and the
CattleMax Active reconciliation line - they are part of the answer.

The inventory report reads `herd_presence`, which does not depend on the
calving seasons. Season-based reports (not yet built) will need the approval.

## Golden rules that bite here

- **Never invent a value** (rule 13) and **report what is there, never assert**
  (rule 14). Describe counts and dates; do not call any value "wrong" or
  "impossible" — ask the user if a range matters.
- **One question, then stop** — don't batch ten assumptions for the user to
  unpick. (The Phase 1 install ask is the one deliberate batch: one yes for all
  software, so installs never interrupt the data steps.)
- Read export CSVs only through `cattlemax.io.read_export_csv` (rule 5).
