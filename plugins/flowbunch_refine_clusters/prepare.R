# Prepare stage of flowbunch_refine_clusters, run by cytoflowgui as
#   Rscript prepare.R <run_parameters.json>
# Writes the input folder of cluster_refine in <step>/refine: the transformed
# values of the markers, the clusterings and the dimension reductions.

cfg <- jsonlite::read_json(commandArgs(TRUE)[1], simplifyVector = TRUE)
source(file.path(cfg$helpers_dir, "helpers.R"), local = TRUE)
stopifnot(
  "flowbunch_dir must be a non-empty string" = is_text(cfg$flowbunch_dir),
  "step_dir must be given by cytoflowgui" = is_text(cfg$step_dir)
)

suppressPackageStartupMessages(library(cytoElements))
if (!"fb_refine_export" %in% getNamespaceExports("cytoElements")) {
  stop(
    "The installed cytoElements is too old for this plugin: install the ",
    "current version of the package."
  )
}

src_dir <- normalizePath(cfg$flowbunch_dir, winslash = "/", mustWork = TRUE)
log_msg("Opening the flowBunch in %s", src_dir)
fb <- fb_open(project_dir = src_dir, from = "rdata", check_fcs = FALSE)

out_dir <- file.path(cfg$step_dir, "refine")
unlink(out_dir, recursive = TRUE)
log_msg("Writing the cells for the browser")
meta <- fb_refine_export(fb, out_dir, title = fb@storage$basen)
log_msg(
  "%d cells, %d markers, %d clustering(s), %d dimension reduction(s)",
  meta$n_cells, length(meta$markers), length(meta$clusterings),
  length(meta$embeddings)
)
