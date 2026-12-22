## ---------------------------------------------------------------
## Render report .qmd files into data/derived/ — SAFELY.
##
## Quarto's own --output-dir CLEANS the target directory before writing, which
## will delete everything else already in data/derived. This wrapper never does
## that: it renders each .qmd where it lives (Quarto writes the .html next to the
## source), then MOVES only that one .html into data/derived. Nothing else in the
## folder is touched.
##
##   Rscript R/render_reports.R                       # render all known reports
##   Rscript R/render_reports.R cow_lactations_report.qmd   # just one
## ---------------------------------------------------------------
source(file.path("R", "config.R"))
cfg <- cm_config()

DEFAULT_REPORTS <- c("cow_lactations_report.qmd", "lactation_review.qmd")
args    <- commandArgs(trailingOnly = TRUE)
reports <- if (length(args)) args else DEFAULT_REPORTS

## find the quarto executable (it is usually not on the R PATH)
quarto <- Sys.which("quarto")
if (!nzchar(quarto)) {
  for (p in c("C:/Program Files/Quarto/bin/quarto.exe",
              "C:/Program Files/RStudio/resources/app/bin/quarto/bin/quarto.exe"))
    if (file.exists(p)) { quarto <- p; break }
}
if (!nzchar(quarto)) stop("quarto not found; add it to PATH or edit R/render_reports.R")

dir.create(cfg$derived, showWarnings = FALSE, recursive = TRUE)

for (qmd in reports) {
  if (!file.exists(qmd)) { cat("SKIP (missing):", qmd, "\n"); next }
  cat("\n== rendering", qmd, "==\n")
  status <- system2(quarto, c("render", shQuote(qmd)))     # writes <name>.html next to source
  html   <- sub("\\.qmd$", ".html", qmd)
  if (status != 0 || !file.exists(html)) { cat("FAILED:", qmd, "\n"); next }
  dest <- file.path(cfg$derived, basename(html))
  if (file.exists(dest)) file.remove(dest)                 # replace only THIS report
  file.rename(html, dest)
  ## tidy the transient knit sidecar if Quarto left one
  knit <- sub("\\.qmd$", ".knit.md", qmd)
  if (file.exists(knit)) file.remove(knit)
  cat("-> ", dest, "\n", sep = "")
}
cat("\nAll requested reports are in", cfg$derived, "\n")
