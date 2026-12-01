# The state of the editor, without shiny: one row per marker channel with what is
# set now, and what it was when the flowBunch was opened (the same fields with a
# trailing 0). Shiny loads this folder before app.R.

DEFAULT_COFACTOR <- 150
# starting values of the display limits (transformed units) when the panel has
# no such column; a column with NA means "no limit"
DEFAULT_LIMITS <- c(x_min = -1, x_max = 6, c_min = 0, c_max = 5)
STATE_FIELDS <- c("method", "cofactor", "offset", names(DEFAULT_LIMITS))

# The state of a flowBunch (cytoElements::fb_tr_get_table plus the defaults)
tr_state_init <- function(fb) {
  tab <- cytoElements::fb_tr_get_table(fb, limits = TRUE)
  for (col in names(DEFAULT_LIMITS)) {
    if (!col %in% colnames(fb@panel)) tab[[col]] <- DEFAULT_LIMITS[[col]]
  }
  state <- data.frame(
    channel = tab$channel, antigen = tab$antigen, method = tab$method,
    cofactor = ifelse(is.na(tab$params), DEFAULT_COFACTOR, tab$params),
    offset = ifelse(is.na(tab$offset), 0, tab$offset),
    tab[, names(DEFAULT_LIMITS), drop = FALSE],
    stringsAsFactors = FALSE
  )
  base <- state[, STATE_FIELDS, drop = FALSE]
  colnames(base) <- paste0(STATE_FIELDS, "0")
  cbind(state, base)
}

# two values differ (NA is a value)
.differs <- function(a, b) {
  xor(is.na(a), is.na(b)) | (!is.na(a) & !is.na(b) & a != b)
}

# TRUE for the channels that differ from the start; the cofactor and the offset
# of "none" do not count
tr_changed <- function(state) {
  used <- state$method == "asinh" | state$method0 == "asinh"
  .differs(state$method, state$method0) |
    (used & (.differs(state$cofactor, state$cofactor0) |
               .differs(state$offset, state$offset0))) |
    .differs(state$x_min, state$x_min0) | .differs(state$x_max, state$x_max0) |
    .differs(state$c_min, state$c_min0) | .differs(state$c_max, state$c_max0)
}

# The table for cytoElements::fb_tr_set_table(): the main parameter and the
# offset only mean something for asinh
tr_state_table <- function(state) {
  asinh <- state$method == "asinh"
  data.frame(
    channel = state$channel, method = state$method,
    params = ifelse(asinh, state$cofactor, NA_real_),
    offset = ifelse(asinh, state$offset, NA_real_),
    state[, names(DEFAULT_LIMITS), drop = FALSE],
    stringsAsFactors = FALSE
  )
}

# Why the values of a channel cannot be used, or NULL
tr_check_values <- function(v) {
  if (identical(v$method, "asinh")) {
    if (!is.finite(v$cofactor) || v$cofactor <= 0)
      return("The cofactor must be a number above 0.")
    if (!is.finite(v$offset)) return("The offset must be a number.")
  }
  for (pair in list(c("x_min", "x_max"), c("c_min", "c_max"))) {
    lo <- v[[pair[1]]]
    hi <- v[[pair[2]]]
    if (is.finite(lo) && is.finite(hi) && lo >= hi)
      return(sprintf("%s must be below %s.", pair[1], pair[2]))
  }
  NULL
}

# What the editor gives back (read by script.Rmd). `grouping` and `plot` are
# the choices of the view, so that the report shows the same.
tr_state_result <- function(state, grouping, plot, sample, flowbunch) {
  list(
    transformations = tr_state_table(state),
    changed = state$channel[tr_changed(state)],
    grouping = grouping, plot = plot, sample = sample, flowbunch = flowbunch
  )
}

# Cells are loaded once for a flowBunch, a number of cells and a seed: the
# reload of a page does not read the files again.
.sample_cache <- new.env(parent = emptyenv())

load_sample <- function(fb, n_cells, seed) {
  key <- paste(fb@storage$basen, fb@storage$dirn, n_cells, seed, sep = "|")
  if (!is.null(.sample_cache[[key]])) return(.sample_cache[[key]])
  fb@options$do_transform <- FALSE        # compensated values, as they come
  sfb <- cytoElements::fb_load_cells(
    fb, sampling = "ceil", n_cells = as.integer(n_cells),
    seed = as.integer(seed), verbose = 0
  )
  if (is.null(sfb@exprs) || nrow(sfb@exprs) == 0) stop("No cell could be loaded.")
  .sample_cache[[key]] <- sfb
  sfb
}

# the viridis palettes offered
PALETTES <- c("viridis", "magma", "plasma", "inferno", "cividis", "mako", "rocket", "turbo")
MARGINS <- c("nop", "clip", "stack", "cliplo_stackhi")
