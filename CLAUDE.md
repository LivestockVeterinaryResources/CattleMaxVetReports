# CLAUDE.md — CattleMax Explorer

Orientation for any Claude session opening this repo. **Full spec: [PLAN.md](PLAN.md). Read it.**

## What this is
A tool for a beef **cow-calf veterinary practice** to turn CattleMax herd exports into (1) answers to
**plain-English questions** and (2) customized **reports (self-contained HTML)** that trend over time and
**alert on undesirable trends**. Must run on **clients' machines** (everything but the data ships in
the repo) and let clients build their own reports. Owner: LVR.

## Status
**Phase 1 built and reconciled.** A working R pipeline (`R/`) produces the silver layer and a
branded, self-contained HTML report. The denominator engine **reconciles exactly** to CattleMax's
own active count on the development herd. PLAN.md still locks Python as the eventual engine language;
the R scripts are the sandbox that pinned down the rules — see [R/README.md](R/README.md).

**Python port under way (2026-12-21).** The clean-restart foundation is ported to `cattlemax/`
(`python -m cattlemax.pipeline`): schema guard, typed `animals` mirror, approved `calving_seasons`,
`calves`, `heifers_sale_bulls`, `reference_animals`, `cow_lactations`, the exclusions ledger and
the season runner.
**Rule for retiring an R script:** its Python replacement must match it cell for cell on every
local herd, checked by `tools/parity_check.py`. One documented exception: readr strips a leading
`\r` from a field; Python keeps the source bytes (golden rule 5). The ported R builds are deleted;
`R/wrangle_animals.R`, `R/check_data.R` and the shared `common/config/exclusions.R` stay until the
old R scripts that use them are retired. `python -m cattlemax.check_install` checks every prerequisite.

## What exists
`R/run_pipeline.R` runs everything in order. `R/check_data.R` is both the first and the last step.

**Silver tables** (`data/silver-data/`, gitignored): `animals`, `cow_lactations` (one row per
lactation), `bulls`, `treatments`, `locations`, `phase_risk`, `disease_cases`, `calf_fates`,
`cow_scorecard`, `exclusions`.

**Guards** — `R/check_data.R` + `reference/columns.csv` + `reference/cattlemax_schema.json`.
Before the builds it asks whether the export changed shape; after them, whether every column
traces to the export or to an approved rule. Both configs are **schema and classification only —
no counts** — so they are portable to any herd.

**Setup (new herd)** — the `setup-herd` skill (`.claude/skills/setup-herd/`) is the first-run
process, in three phases: **install everything up front** (one ask), then data setup (schema check →
**detect & approve calving seasons** → build tables → reference/purchased split → exclusions
review), then reports. Each judgment step stops for the user. Season detection is
`cattlemax/birth_cohorts.py` (the rule) run by `cattlemax/calving_seasons.py` (the runner), which writes the approval
artifact (`calving_seasons_approval.{csv,png}` + meta + flags); `calving_seasons approve --by <name>`
records the sign-off. **No hard minimum** to count as a season — the method
is distribution-driven with no absolute count; cohorts under `review_min_n` (40, LVR's review
number) and future-dated births (`birth_date > pull_date`) are **surfaced for approval, never dropped
or corrected**.

**Seasons are stored once and approval is enforced (2026-12-21).** Pipeline step
`build_calving_seasons` writes the `calving_seasons` silver table (one row per season window of
dates, with the approval stamp). It **refuses to run** unless the seasons are APPROVED for this
pull and the seasons it recomputes are identical to those the user approved. `calves` and
`cow_lactations` read seasons from that table (`load_windows`); nothing else recomputes them.

**Public repo — method ships, answer never.** The approved season definition and every derived
graphic are proprietary and **gitignored** (`data/silver-data/`). Tracked files stay herd-agnostic:
no counts, no dates, no farm names. A real-herd file in a tracked path is a leak.

**Python reports (2026-12-21)** — `python -m cattlemax.report` renders the first standard
report, `herd_inventory` (head count by stage per month; sold and died per month; chart with hover +
table for each), from `herd_presence` (recorded entry/exit dates only; unplaceable animals listed,
never estimated; a bought animal with no purchase date enters at its first recorded breeding
or calving, whichever is first - LVR 2026-12-22) via `cattlemax/metrics/inventory.py` (definitions live there, once). Template:
`reports/templates/herd_inventory.html`. Plain HTML, not Quarto: no extra install for users.

**Treatment clean-up (2026-12-22)** — the `clean-treatments` skill. Every recorded diagnosis and
medication spelling maps to a clean name + group in a list the user approves: the shared **master**
list (`reference/treatment_lists/`, names and groups only, privacy-checked against local herd names)
or a **herd** list (`data/treatment_lists/<account>/`, gitignored). `cattlemax/treatment_lists.py`
(review / approve / check / pattern); `cattlemax/build_treatments.py` → `treatments` (one row per
record, stage on the treatment date), which refuses unless the lists are approved and unchanged.

**Reports (R, legacy)** — `R/export_*.R` → JSON, inlined into `reports/templates/*.html` by
`R/render_disease_report.R` (generic: template, output, json). Self-contained, emailable.
`data_flow.html` (how the export becomes the silver tables) and `source_map.html` (all 59 export
files, 47 confirmed joins, what we do and don't read) are both **generated from the data** — the
layout code names no table, so a new table appears automatically.

## Diagrams
Generate the layout from the data; never hand-position boxes. Radial for hub-and-spoke, columns for
build order. Optimise edges (barycentre ordering, then a hill climb on total length; place outer-ring
nodes at their parent's angle). Render at natural size in a scrolling frame with zoom — a shared
stylesheet's `svg{width:100%}` beats a width *attribute* and silently kills zoom. Arrows in the
accent colour, never the box palette. Offer a 3× PNG export.

## Animal stages (locked; LVR 2026-12-22 — replaces the earlier phases and age/sex classes)
**When anyone asks about animal phases or stages, show `reference/stage_timeline.svg`** — the
approved picture of the model. One model for every head count. Cut points: **birth, weaning,
1 year of age, 1st breeding, 1st calving** (heifers). Stages: **Nursing calf** (birth→weaning; to
1 year when no weaning date is recorded — never filled in) · **Weaned calf** (weaning→1 year) ·
**Growing** (1 year→1st breeding; steers stay until they leave) · **Bred heifer** (1st breeding→1st
calving) · **Cow** (1st calving on — "cows are not cows until they calve") · **Breeding bull** (1st use
as a sire on) · **Stage unknown** (purchased, no birth date, before any breeding/calving). A breeding,
calving or sire use before 1 year moves the animal straight to that stage; sale/death ends any
stage. Built in `cattlemax/build_animal_phases.py` → `animal_phases` (one row per animal per stage,
half-open, true `phase_start` + `in_herd_start`); counted by `cattlemax/metrics/phases.py`, which also
tags any event with stage and day of stage. The report refuses to render unless stage totals equal
the `herd_presence` head count on every date.
Donor/Recipient is an orthogonal **role**, not a phase.

## Locked decisions
- **Python core** (polars/pandas + DuckDB). One metric defined once, in Python — **single source of
  truth**, non-negotiable. (Briefly R, flipped to Python 2026-08-13 for a single runtime across both
  front doors; see PLAN.md decision-history note.)
- **Reports**: self-contained HTML written by Python, calling the engine directly (was Quarto; changed
  2026-12-22 so users install nothing beyond Python - revisit if PDF output is needed). **Plain-English querying**:
  a **native Python MCP server** calling the same Python functions — no cross-language seam.
- **Denominator substrate**: a validated herd-state store (DuckDB/parquet) — the "who was present, in
  which group, on which date" layer, built once, read by the metric functions.
- Distribution via **`uv`**; client drops their CattleMax pull into `data/`. Most clients receive a
  rendered HTML and install nothing; self-render adds Python (via `uv`); querying adds Claude Desktop.

## Golden rules
1. **Never commit client data.** `data/` is gitignored. Confirm before any `git add -A`.
2. **The engine does the arithmetic; the LLM never counts or divides.** It picks the question and
   writes the sentence around a validated number.
3. **Gates refuse and list valid options** rather than returning a plausible-wrong answer.
4. **Stamp every answer** with pull + its date + metric definition + code version.
5. **Read CSVs with a real quoted parser, every column as character.** Free-text fields contain
   commas and newlines. `cm_read` uses **readr** (LVR: "use tidyverse when possible, it is
   safest") with `cols(.default = col_character())` — nothing type-guessed — and treats **only `""`
   as missing, never the text `"NA"`** (a sale ticket's invoice is literally `NA`; reading it as
   missing deleted a real value). Convert dates and numbers deliberately, downstream, where the
   conversion can be checked. Type inference would have destroyed 38 identifier values in
   `animals.csv` alone (`reg_num` = "COMM"/"pending", `electronic_id` with spaces).
   **Python: never call `pd.read_csv` on export data directly — use
   `cattlemax.io.read_export_csv`.** pandas' defaults break this rule in five ways, each checked
   against readr on 2026-12-21:
   - `keep_default_na=True` turns the text `"NA"` (and `"N/A"`, `"null"`, `"nan"`…) into
     missing → turn it off; only an empty field is missing.
   - dtype inference turns IDs into numbers → read everything as text (`dtype=object`).
   - **readr trims spaces/tabs around every field, quoted or not, and a spaces-only field
     becomes missing; pandas keeps them.** Every herd tested has such fields (32–486 per
     `animals.csv`), so the reader strips them explicitly.
   - duplicate column names get renamed (`a`, `a.1`) → read the header as data.
   - a UTF-8 byte-order mark sticks to the first column name → `encoding="utf-8-sig"`.
   Number parsing too: Python's `float()` accepts `"1_000"`; R's `as.numeric` does not. Use
   `cattlemax.io.to_number`, never bare `float()`.
6. **Exclude `status == "Reference"`** from presence — it's ~71% of rows and the biggest filter.
7. **`dam_animal_id` is the female who CARRIED the calf.** `real_dam_animal_id` is the genetic/registry
   dam and for ET calves names the **donor** — using it credits donors with their recipients'
   calvings and makes a recipient herd look barren. See PLAN.md §6.
8. **Never use `updated_at` as a departure date** — it's a bulk record-edit stamp.
9. **Respect the record horizon.** CattleMax recording starts only a few years back. Filter on
   **`rate_ready`** for any rate and **`interval_ready`** for any interval/age average, and show
   right-censored seasons as incomplete rather than plotting them as a collapse. The old
   `analysis_ready` column is **gone** — it required `calved == TRUE`, so any rate filtered on it
   returned 100% by construction. A gate is not a denominator: after passing it you still choose
   **exposed** or **retained** (PLAN.md §6).
10. **Charts greyscale; brand colour only for the few genuinely interesting things.**
11. **Veterinary scope only — animals and health.** No sale prices, no revenue, no cost, no
    margin, no marketing analysis. Economics is not this practice's arena and is out of scope
    (LVR, 2026-08-14). Sale *weight* and *reason for sale* are in scope — they are a growth
    measurement and a health/culling reason. Sale *price* is not.
12. **NEVER silently discard anything.** If a record falls out of a table or a report, it is
    recorded in the **exclusions ledger** (`R/exclusions.R` → `data/silver-data/exclusions.parquet`)
    with what it was, why it went, how many, and whether a rule change could recover it. A report
    that excludes records without naming them is not finished. This is LVR's standing rule
    (2026-08-14) and it outranks tidiness.
13. **NEVER invent a value.** Do not estimate, assume or impute anything unless LVR has been shown
    that specific scenario and has approved it **by name**. Missing stays missing: NA plus a reason
    column, never a plugged number. A fabricated value is worse than a gap — it is indistinguishable
    from a real one downstream and silently becomes a denominator, and this is a veterinary decision
    tool where a made-up date can become a cull call. LVR's standing rule (2026-08-15): *"you are
    not allowed to make things up like this. We don't ever make up data unless we have discussed it
    and I specifically approved it."*
    - Prefer **restructuring over imputing**. If a missing weaning date means the Calf phase never
      ends, the fix is a better phase-end rule, not a manufactured weaning date.
    - Enforced by `R/check_data.R`, which classifies every silver column as **sourced / derived /
      invented** against `reference/columns.csv` and **fails the build** on anything unclassified or
      unapproved. It was written because a hand-audit missed things twice: a keyword scan missed
      `first_calving-283d`, and a provenance-column scan missed `inactivated_date` — a column with
      no CattleMax equivalent at all, which Claude fabricated and named like a fact.
14. **REPORT WHAT IS THERE. Never assert what you do not know.** Rule 13 governs values in the
    pipeline; this one governs *statements and parameters*. LVR, 2026-08-15: *"I only want to know
    what is there, do not invent things, or make assumptions or set made up parameters."* This is
    basic data science and it should not need policing.
    - **State counts and values, never judgments.** "38 calves, 20 of them in one week of August
      2016" — not "biologically impossible." You do not know cattle. LVR does.
    - **You cannot call a value out of range without knowing the range.** If a range matters,
      ask for it. Do not derive one from the data and then test the data against it.
    - **Words that are the tell:** *impossible, wrong, bogus, suspicious, junk, should, obviously,
      clearly, sanity-check*. Each one means outside knowledge has been imported and dressed up as
      a finding. When one appears, replace it with a question.
    - **Separate observation from interpretation, out loud.** If a reading is a guess, label it a
      guess and ask before anything is built on it.
    - **Verify provenance before describing anything as odd.** LVR asked *"are you sure we didn't
      do it, is it really in the original csv?"* — the answer was in the raw bytes, and checking
      should not have needed prompting.
    - **No made-up parameters.** Every threshold, window and constant is LVR's, by name, or it does
      not exist. `R/config.R` currently ships `gestation_days = 283`, `twin_window_days = 7`,
      `wean_fallback_days = 205`, `wean_assume_age_mo = 8` — all marked *NOT YET VALIDATED*. A
      constant nobody approved is an invention with a config file around it.
    - **One question, then stop.** Not fifteen. Ask before building, not after — a batched plan
      bakes in ten assumptions LVR then has to unpick, which costs her more than the pause did.

## The core problem (Phase 1)
Reconstruct **"count present cattle in any group on any date"** from `animals` (presence intervals) +
`movements` (group-membership intervals) + class-as-of-date. Validate against CattleMax's own active
count. Everything else stands on this. Details + open definitional questions in [PLAN.md](PLAN.md) §6/§8.

## Data
Native CattleMax export = one folder per pull (`{accountid}_{name}_{timestamp}`) of ~55 CSVs, dropped
**unzipped** in `data/` (gitignored). **Any number of herds and pulls** live side by side; herds are
found by folder name alone (`cattlemax/config.py`). Commands take a herd's **account id** (→ its
newest pull) or a pull folder name; with more than one herd and none named they refuse and list
them. Each pull's tables, season approval and ledger go in `data/silver-data/<pull>/` (2026-12-22),
so herds never overwrite each other. Keep every pull for cross-snapshot trends. See
[data/README.md](data/README.md).

## Sibling repos (context, not dependencies)
- `C:\GIT\CattleMaxReports` — prior dirty R reports + a `Data Pulls/` archive. Mine for domain
  definitions; don't treat as gold.
- `C:\GIT\mySYNCH_Explorer\llm-query-poc` — architecture/discipline exemplar (Python MCP, gates,
  provenance, mutation tests). Different domain, **same language** — the closest template.
