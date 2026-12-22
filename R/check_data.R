## ---------------------------------------------------------------
## THE ONE GUARD: the CattleMax export's columns must still be identical to the
## cached original schema.
##
## That is the whole job. It protects the one thing we cannot recompute - the
## shape of the source. If CattleMax adds, drops or renames a column, every
## downstream assumption is suspect, so we stop and look before building.
##
## The silver tables are NOT guarded here. They are still being designed; their
## columns are derived by code whose provenance is the code itself, and a
## classification gate over tables we are actively changing only gets in the way
## (LVR 2026-08-17).
##
##   Rscript R/check_data.R          compare the export to the cached schema
##   Rscript R/check_data.R accept   adopt the current export's schema as baseline
##
## run_pipeline.R sources this file rather than shelling out, so an explicit
## CHECK_MODE variable stands in for the command-line argument.
## ---------------------------------------------------------------
options(width = 210)
if (!exists("cfg")) {
  source(file.path("R", "config.R")); source(file.path("R", "common.R"))
  cfg <- cm_config()
}
cm_announce(cfg)

.a <- commandArgs(trailingOnly = TRUE)
MODE <- if (exists("CHECK_MODE")) {
  m <- CHECK_MODE; rm("CHECK_MODE", envir = globalenv()); m
} else if (any(.a == "accept")) {
  "accept"
} else {
  "check"
}
## the runner's two passes (schema/final) now do the same one check
if (MODE == "schema") MODE <- "check"

BASE <- file.path(cfg$root, "reference", "cattlemax_schema.json")
dir.create(dirname(BASE), showWarnings = FALSE, recursive = TRUE)

## ---- the export's columns, per file -------------------------------------
hdr <- function(f) tryCatch(names(readr::read_csv(f, n_max = 0,
         name_repair = "minimal", progress = FALSE, show_col_types = FALSE)),
       error = function(e) character(0))
files <- sort(list.files(cfg$pull_dir, pattern = "\\.csv$"))
now   <- setNames(lapply(file.path(cfg$pull_dir, files), hdr), files)

## ---- accept (or first run): cache this pull's schema as the baseline -----
if (MODE == "accept" || !file.exists(BASE)) {
  j <- jobj(jp("captured", jq(format(Sys.Date()))), jp("fromPull", jq(cfg$pull)),
       jp("files", jarr(vapply(names(now), function(f)
         jobj(jp("file", jq(f)), jp("cols", jarr(vapply(now[[f]], jq, character(1))))),
         character(1)))))
  cm_write_json(j, BASE, expect = list(files = length(now)))
  cat("schema baseline cached from this pull:", length(now), "files,",
      length(unlist(now)), "columns\n")
  if (MODE == "accept") quit(save = "no", status = 0)
}

## ---- compare the export to the cached original schema --------------------
B   <- jsonlite::fromJSON(BASE, simplifyVector = FALSE)
old <- setNames(lapply(B$files, function(x) unlist(x$cols)),
                vapply(B$files, function(x) x$file, character(1)))

gone_files <- setdiff(names(old), names(now))     # a cached file no longer present
new_files  <- setdiff(names(now), names(old))     # a file the cache never had
gone_cols  <- new_cols <- list()
for (f in intersect(names(old), names(now))) {
  g <- setdiff(old[[f]], now[[f]]); n <- setdiff(now[[f]], old[[f]])
  if (length(g)) gone_cols[[f]] <- g              # an original column has vanished
  if (length(n)) new_cols[[f]]  <- n              # a column the cache never had
}

cat(sprintf("SCHEMA vs baseline (%s): files -%d +%d | columns -%d +%d\n",
    B$captured, length(gone_files), length(new_files),
    length(unlist(gone_cols)), length(unlist(new_cols))))

## Additions do not break identity of the originals - report them, do not fail.
if (length(new_files)) cat("  new file(s):", paste(new_files, collapse = ", "), "\n")
for (f in names(new_cols)) cat("  new column(s) in", f, ":", paste(new_cols[[f]], collapse = ", "), "\n")

## A missing original file or column IS a change to the source shape - fail.
missing <- length(gone_files) > 0 || length(gone_cols) > 0
if (missing) {
  if (length(gone_files)) cat("  MISSING file(s):", paste(gone_files, collapse = ", "), "\n")
  for (f in names(gone_cols)) cat("  MISSING column(s) in", f, ":", paste(gone_cols[[f]], collapse = ", "), "\n")
  cat("\nFAIL: the export no longer matches the cached original schema.\n",
      "If this change is real and expected, adopt it with:  Rscript R/check_data.R accept\n", sep = "")
  if (MODE == "check") stop("check_data: export schema differs from the cached baseline")
} else if (length(new_files) || length(new_cols)) {
  cat("\nOK with additions: every original column is still present",
      "(run `accept` to fold the new columns into the baseline).\n")
} else {
  cat("\nPASS: the export's columns are identical to the cached original schema.\n")
}
