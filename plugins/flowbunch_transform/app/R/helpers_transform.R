# Pure functions of the editor (no shiny): the state of the channels, the groups
# of cells and the data of the plot. Shiny loads this folder before app.R.

DEFAULT_COFACTOR <- 150     # shown for a channel that has no cofactor yet
MAX_POINTS <- 60000L        # cells drawn in one plot (thinned evenly above)

# One row per channel: what is set now (method, cofactor) and what it was when
# the flowBunch was opened (method0, cofactor0). `tab` comes from
# cytoElements::fb_tr_get_table().
tr_state_init <- function(tab) {
  cofactor <- tab$params
  cofactor[is.na(cofactor)] <- DEFAULT_COFACTOR
  data.frame(
    channel = tab$channel, antigen = tab$antigen,
    method = tab$method, cofactor = cofactor,
    method0 = tab$method, cofactor0 = cofactor,
    stringsAsFactors = FALSE
  )
}

# The name of a channel as shown: "antigen (channel)", the channel alone when
# it has no antigen
tr_label <- function(channel, antigen) {
  antigen <- as.character(antigen)
  ifelse(is.na(antigen) | !nzchar(antigen), channel,
         sprintf("%s (%s)", antigen, channel))
}

# The rows of the table of the channels
tr_table_data <- function(state, suggested) {
  data.frame(
    channel = state$channel, antigen = state$antigen, method = state$method,
    cofactor = state$cofactor,
    changed = ifelse(tr_changed(state), "changed", ""),
    suggested = unname(suggested[state$channel]), stringsAsFactors = FALSE
  )
}

# TRUE for the channels whose transformation differs from the one at the start
# (the cofactor of "none" does not count)
tr_changed <- function(state) {
  state$method != state$method0 |
    (state$method == "asinh" & state$cofactor != state$cofactor0)
}

# What the editor gives back (read by script.Rmd): the table for
# cytoElements::fb_tr_set_table() and the names of the channels that changed.
tr_state_result <- function(state) {
  list(
    transformations = data.frame(
      channel = state$channel, method = state$method, params = state$cofactor,
      stringsAsFactors = FALSE
    ),
    changed = state$channel[tr_changed(state)]
  )
}

# The pheno columns that can colour the cells: the file, and the columns that
# hold between 2 and `max_levels` values and are not one value per file.
tr_group_choices <- function(pheno, max_levels = 20) {
  choices <- c("All cells" = "", "File" = "file_no")
  skip <- c("file_no", "file_name", "sample_id", "TOT", "PAR", "DATE", "BTIM",
            "ETIM", "short_file_name")
  for (col in setdiff(colnames(pheno), skip)) {
    values <- pheno[[col]]
    if (is.list(values)) next
    n <- length(unique(values[!is.na(values)]))
    if (n >= 2 && n <= max_levels && n < nrow(pheno)) choices[col] <- col
  }
  choices
}

# The group of each cell, as text
tr_group_values <- function(cells, pheno, group) {
  if (is.null(group) || !nzchar(group)) return(rep("All cells", nrow(cells)))
  at <- match(cells$file_no, pheno$file_no)
  values <- if (group == "file_no") pheno$sample_id[at] else
    as.character(pheno[[group]][at])
  values[is.na(values)] <- "NA"
  values
}

# The values of a channel before ("Current") and after ("New") a change, for
# the plot. `now` and `new` are lists(method, cofactor).
tr_plot_data <- function(cells, groups, channel, now, new, max_points = MAX_POINTS) {
  x <- cells[[channel]]
  keep <- which(is.finite(x))
  if (length(keep) > max_points) {
    keep <- keep[round(seq(1, length(keep), length.out = max_points))]
  }
  x <- x[keep]
  g <- groups[keep]
  rbind(
    data.frame(
      value = cytoElements::tr_apply(x, now$method, now$cofactor),
      group = g, version = "Current", stringsAsFactors = FALSE
    ),
    data.frame(
      value = cytoElements::tr_apply(x, new$method, new$cofactor),
      group = g, version = "New", stringsAsFactors = FALSE
    )
  )
}

tr_plot <- function(df, title) {
  df$version <- factor(df$version, c("Current", "New"))
  many <- length(unique(df$group)) > 12
  ggplot2::ggplot(df, ggplot2::aes(x = value, colour = group)) +
    ggplot2::geom_density(linewidth = 0.6, na.rm = TRUE) +
    ggplot2::facet_wrap(~version, scales = "free") +
    ggplot2::labs(title = title, x = "transformed value", y = "density",
                  colour = NULL) +
    ggplot2::theme_minimal() +
    ggplot2::theme(
      legend.position = if (many) "none" else "bottom",
      plot.title = ggplot2::element_text(face = "bold")
    )
}
