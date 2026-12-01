# Shiny module: set up and view the transformation of each channel of a
# flowBunch. It draws cells (the Sample button), shows a channel as a bi-channel
# view (cytoElements::fb_bi_plot) and keeps the values of every channel. It
# never writes a flowBunch: the host app takes `result()` and gives it to
# cytoflow_finish().

.section_hd <- function(icon_name, label) {
  tags$p(
    style = "font-weight:700; font-size:0.88em; color:#4a6fa5;
             margin:0 0 6px 0; text-transform:uppercase; letter-spacing:.04em;",
    icon(icon_name), " ", label
  )
}

# a row: a label and a numeric input next to each other
.limit_row <- function(ns, id_min, id_max) {
  one <- function(id, label) {
    tags$div(
      style = "display:flex; gap:9px; align-items:baseline;",
      tags$div(style = "flex:1;", tags$label(class = "control-label", label)),
      tags$div(numericInput(ns(id), NULL, value = NA))
    )
  }
  fluidRow(column(6, one(id_min, "Min ")), column(6, one(id_max, "Max ")))
}

#' @param id the id of the module.
mod_transform_ui <- function(id) {
  ns <- NS(id)
  tagList(fluidRow(
    # ---- left panel
    column(
      width = 3,
      wellPanel(
        style = "min-height:720px; overflow-y:auto;",
        h4(icon("sliders"), " Transformation", style = "margin-top:0; color:#2c3e50;"),
        hr(),

        .section_hd("tags", "Channels"),
        tags$div(
          style = "display:flex; gap:9px; align-items:baseline;",
          tags$div(style = "flex:1;", tags$label(class = "control-label", "X  ")),
          selectInput(ns("channel"), NULL, choices = character(0), width = "100%"),
          actionButton(ns("btn_prev"), icon("chevron-left"),
                       class = "btn btn-default btn-sm", style = "padding:4px 8px;"),
          actionButton(ns("btn_next"), icon("chevron-right"),
                       class = "btn btn-default btn-sm", style = "padding:4px 8px;")
        ),
        tags$div(
          style = "display:flex; gap:9px; align-items:baseline;",
          tags$div(style = "flex:1;", tags$label(class = "control-label", "Y  ")),
          selectInput(ns("chan_y"), NULL, choices = character(0), width = "100%")
        ),

        .section_hd("sliders", "Transformation"),
        selectInput(ns("method"), "Method", choices = c("asinh", "none"),
                    selected = "asinh"),
        conditionalPanel(
          condition = sprintf("input['%s'] === 'asinh'", ns("method")),
          fluidRow(
            column(6, numericInput(ns("cofactor"), "Cofactor", value = 150,
                                   min = 0.001, step = 1)),
            column(6, numericInput(ns("offset"), "Offset", value = 0, step = 10))
          )
        ),
        uiOutput(ns("values_error_ui")),
        actionButton(ns("btn_reset"), tagList(icon("rotate-left"), " Reset channel"),
                     class = "btn btn-default btn-sm"),

        .section_hd("down-left-and-up-right-to-center", "Limits"),
        tags$label(class = "control-label", "Floor and ceiling",
                   tags$small(class = "text-muted", " (empty = none)")),
        .limit_row(ns, "clip_min", "clip_max"),
        tags$label(class = "control-label", "Color limits",
                   tags$small(class = "text-muted", " (empty = auto)")),
        .limit_row(ns, "color_min", "color_max"),

        .section_hd("layer-group", "Grouping"),
        tags$div(
          style = "display:flex; gap:6px; align-items:baseline;",
          tags$div(style = "flex:1;",
                   selectInput(ns("group1"), NULL, choices = c("— none —" = ""),
                               width = "100%")),
          tags$div(actionButton(ns("btn_swap_group"), icon("arrow-right-arrow-left"),
                                class = "btn btn-default btn-sm",
                                style = "padding:4px 8px;")),
          tags$div(style = "flex:1;",
                   selectInput(ns("group2"), NULL, choices = c("— none —" = ""),
                               width = "100%")),
          tags$div(checkboxInput(ns("interaction"), "X", value = FALSE))
        ),
        .section_hd("filter", "Filtering"),
        selectInput(ns("filter_col"), NULL, choices = c("— none —" = ""),
                    width = "100%"),
        conditionalPanel(
          condition = sprintf("input['%s'] !== ''", ns("filter_col")),
          tags$label(class = "control-label", style = "margin-bottom:4px;",
                     "Keep values"),
          uiOutput(ns("filter_values_ui"))
        ),

        tags$div(
          style = "display:flex; gap:8px; align-items:center; margin-top:12px;",
          tags$div(style = "flex:1;",
                   checkboxInput(ns("auto_refresh"), "Auto-refresh", value = TRUE)),
          tags$div(actionButton(ns("btn_refresh"),
                                tagList(icon("arrows-rotate"), "Refresh"),
                                class = "btn btn-primary btn-sm"))
        ),

        .section_hd("database", "Sampling"),
        tags$div(
          style = "display:flex; gap:6px; align-items:baseline;",
          tags$div(style = "flex:1;",
                   numericInput(ns("n_cells"), NULL, value = 5000L, min = 500L,
                                step = 500L)),
          tags$div(style = "flex:1;",
                   actionButton(ns("btn_sample"), tagList(icon("shuffle"), " Sample"),
                                class = "btn btn-primary", width = "100%"))
        ),
        uiOutput(ns("sampling_status_ui")),
        hr(),

        tags$details(
          tags$summary(
            style = "cursor:pointer; font-weight:600; font-size:0.88em;
                     color:#4a6fa5; user-select:none; padding:2px 0 6px;
                     text-transform:uppercase; letter-spacing:.04em;",
            icon("palette"), " Graphical options"
          ),
          br(),
          tags$div(
            style = "display:flex; gap:6px; align-items:baseline;",
            tags$div(style = "flex:1;",
                     numericInput(ns("density_height"), "Density height (px)",
                                  value = 480, min = 200, max = 1200, step = 50)),
            tags$div(style = "flex:1;",
                     numericInput(ns("lane_height"), "Lane height (px)",
                                  value = 40, min = 30, max = 100, step = 10))
          ),
          tags$div(
            style = "display:flex; gap:6px; align-items:baseline;",
            tags$div(style = "flex:1;",
                     selectInput(ns("margin_x"), "Margin X", MARGINS, "nop")),
            tags$div(style = "flex:1;",
                     selectInput(ns("margin_y"), "Margin Y", MARGINS, "clip"))
          ),
          numericInput(ns("neg_rand"), "Spread under the floor (0 or negative, empty = none)",
                       value = NA, max = 0, step = 0.1),
          tags$div(
            style = "display:flex; gap:6px; align-items:baseline;",
            tags$div(style = "flex:1;",
                     selectInput(ns("pal_density"), "Density colors", PALETTES, "viridis")),
            tags$div(style = "flex:1;",
                     selectInput(ns("pal_intensity"), "Intensity colors", PALETTES, "magma"))
          ),
          checkboxInput(ns("color_by_x"), "Color the lanes by intensity", value = FALSE)
        )
      )
    ),
    # ---- right panel
    column(
      width = 9,
      uiOutput(ns("no_data_alert_ui")),
      uiOutput(ns("plot_header_ui")),
      plotOutput(ns("bi_plot"))
    )
  ))
}

#' @param id the id of the module.
#' @param fb_in a reactive: the flowBunch (opened, not modified here).
#' @param n_cells,seed the cells drawn from each file, and the seed.
#' @param auto_sample draw the cells as soon as the flowBunch is there.
#' @return a list of reactives: `sampled` (the flowBunch with the cells, or
#'   NULL), `table` (the state of every channel), `changed` (logical per
#'   channel), `grouping`, `plot` (the choices of the view) and `result` (what
#'   the host gives to cytoflow_finish()).
mod_transform_server <- function(id, fb_in, n_cells = 5000L, seed = 1L,
                                 auto_sample = TRUE) {
  moduleServer(id, function(input, output, session) {
    ns <- session$ns
    tab <- reactiveVal(NULL)        # state of every channel (tr_state_init)
    sampled <- reactiveVal(NULL)    # the flowBunch with its cells
    chan1 <- reactiveVal(NULL)      # the channel being edited
    refresh <- reactiveVal(0L)      # the plot is drawn again when it changes
    values_error <- reactiveVal(NULL)
    # the controls and the columns of the state they edit
    ctrl <- c(method = "method", cofactor = "cofactor", offset = "offset",
              x_min = "clip_min", x_max = "clip_max",
              c_min = "color_min", c_max = "color_max")

    # =========================================================================
    # The flowBunch: channels, columns of pheno
    # =========================================================================
    observeEvent(fb_in(), {
      fb <- fb_in()
      req(fb)
      state <- tr_state_init(fb)
      if (nrow(state) == 0) stop("No marker channel in the panel of this flowBunch.")
      tab(state)
      chans <- state$channel
      updateSelectInput(session, "channel", choices = chans, selected = chans[1])
      updateSelectInput(session, "chan_y", choices = chans,
                        selected = chans[min(2L, length(chans))])
      cols <- colnames(fb@pheno)[!vapply(fb@pheno, is.list, NA)]
      choices <- c("— none —" = "", stats::setNames(cols, cols))
      for (id_ in c("group1", "group2", "filter_col"))
        updateSelectInput(session, id_, choices = choices, selected = "")
      updateNumericInput(session, "n_cells", value = as.integer(n_cells))
      if (isTRUE(auto_sample)) do_sample(as.integer(n_cells))
    })

    # =========================================================================
    # Sampling
    # =========================================================================
    do_sample <- function(n) {
      fb <- fb_in()
      if (is.null(fb)) return(invisible(NULL))
      if (is.na(n) || n < 500L) {
        showNotification("Enter at least 500 cells per file.", type = "warning")
        return(invisible(NULL))
      }
      sfb <- tryCatch(
        withProgress(message = "Loading cells...", load_sample(fb, n, seed)),
        error = function(e) {
          showNotification(conditionMessage(e), type = "error", duration = NULL)
          NULL
        }
      )
      if (is.null(sfb)) return(invisible(NULL))
      sampled(sfb)
      refresh(refresh() + 1L)
    }
    observeEvent(input$btn_sample, do_sample(as.integer(input$n_cells)))

    output$sampling_status_ui <- renderUI({
      sfb <- sampled()
      if (is.null(sfb)) {
        tags$p(class = "text-muted", style = "font-size:0.8em; margin:4px 0 0 0;",
               icon("circle-info"), " Not sampled yet.")
      } else {
        tags$p(style = "font-size:0.8em; color:#155724; margin:4px 0 0 0;",
               icon("circle-check"),
               sprintf(" %d cells from %d file(s).", nrow(sfb@exprs),
                       length(unique(sfb@exprs$file_no))))
      }
    })

    # =========================================================================
    # Channels and their values
    # =========================================================================
    row_of <- function(ch) match(ch, tab()$channel)

    # show the values of a channel in the controls
    show_channel <- function(ch) {
      s <- tab()[row_of(ch), ]
      for (id_ in ctrl) freezeReactiveValue(input, id_)   # one change, not several
      updateSelectInput(session, "method", selected = s$method)
      updateNumericInput(session, "cofactor", value = s$cofactor)
      updateNumericInput(session, "offset", value = s$offset)
      updateNumericInput(session, "clip_min", value = s$x_min)
      updateNumericInput(session, "clip_max", value = s$x_max)
      updateNumericInput(session, "color_min", value = s$c_min)
      updateNumericInput(session, "color_max", value = s$c_max)
      values_error(NULL)
    }

    observeEvent(input$channel, {
      ch <- input$channel
      req(nzchar(ch), !is.null(tab()), ch %in% tab()$channel)
      chan1(ch)
      show_channel(ch)
    })

    # the controls write the values of the channel being edited
    observeEvent(c(input$method, input$cofactor, input$offset, input$clip_min,
                   input$clip_max, input$color_min, input$color_max), {
      ch <- chan1()
      req(ch, !is.null(tab()), input$method)
      v <- list(
        method = input$method, cofactor = as.numeric(input$cofactor),
        offset = as.numeric(input$offset), x_min = as.numeric(input$clip_min),
        x_max = as.numeric(input$clip_max), c_min = as.numeric(input$color_min),
        c_max = as.numeric(input$color_max)
      )
      if (is.na(v$offset)) v$offset <- 0                  # an empty offset is 0
      why <- tr_check_values(v)
      values_error(why)
      if (!is.null(why)) return()                         # not written
      i <- row_of(ch)
      s <- tab()
      if (any(vapply(names(v), function(n) .differs(v[[n]], s[[n]][i]), NA))) {
        s[i, names(v)] <- v
        tab(s)
      }
    }, ignoreInit = TRUE)

    output$values_error_ui <- renderUI({
      why <- values_error()
      if (is.null(why)) return(NULL)
      tags$p(style = "color:#c62828; font-size:0.85em;", icon("triangle-exclamation"), " ", why)
    })

    observeEvent(input$btn_reset, {
      ch <- chan1()
      req(ch)
      s <- tab()
      i <- row_of(ch)
      for (f in STATE_FIELDS) s[i, f] <- s[i, paste0(f, "0")]
      tab(s)
      show_channel(ch)
    })

    navigate <- function(d) {
      chans <- tab()$channel
      req(length(chans) > 0)
      cur <- match(input$channel, chans)
      req(cur)
      updateSelectInput(session, "channel",
                        selected = chans[max(1L, min(length(chans), cur + d))])
    }
    observeEvent(input$btn_prev, navigate(-1L))
    observeEvent(input$btn_next, navigate(1L))

    # =========================================================================
    # Grouping and filtering
    # =========================================================================
    observeEvent(input$btn_swap_group, {
      g1 <- input$group1
      g2 <- input$group2
      req(nzchar(g1) || nzchar(g2))
      freezeReactiveValue(input, "group1")
      freezeReactiveValue(input, "group2")
      updateSelectInput(session, "group1", selected = g2)
      updateSelectInput(session, "group2", selected = g1)
    })

    output$filter_values_ui <- renderUI({
      fb <- fb_in()
      col <- input$filter_col
      req(fb, nzchar(col), col %in% colnames(fb@pheno))
      vals <- sort(unique(as.character(fb@pheno[[col]])))
      selectInput(ns("filter_values"), NULL, choices = vals, selected = vals,
                  multiple = TRUE)
    })

    grouping <- reactive({
      list(
        group1 = input$group1 %||% "", group2 = input$group2 %||% "",
        interaction = isTRUE(input$interaction),
        filter_col = input$filter_col %||% "",
        filter_values = as.character(input$filter_values)
      )
    })

    # the files kept, with their group. The pheno of the sampled flowBunch has the
    # file numbers (fixed when cells are loaded); before that, the opened one.
    filtered_pheno <- reactive({
      fb <- if (is.null(sampled())) fb_in() else sampled()
      req(fb)
      g <- grouping()
      cytoElements::fb_filter_pheno(
        fb, g$group1, g$group2, g$filter_col, g$filter_values, g$interaction)
    })

    # =========================================================================
    # The view
    # =========================================================================
    view_options <- reactive({
      list(
        chan_y = input$chan_y %||% "",
        margin_x = input$margin_x %||% "nop", margin_y = input$margin_y %||% "clip",
        neg_rand = if (is.null(input$neg_rand)) NA_real_ else as.numeric(input$neg_rand),
        pal_density = input$pal_density %||% "viridis",
        pal_intensity = input$pal_intensity %||% "magma",
        color_by_x = isTRUE(input$color_by_x)
      )
    })

    # the cells of the two channels, transformed as they are set now
    plot_inputs <- reactive({
      sfb <- sampled()
      req(sfb)
      x <- chan1()
      y <- input$chan_y
      req(x, y, nzchar(y), x != y, tab())
      ph <- filtered_pheno()
      req(nrow(ph) > 0)
      s <- tab()
      now <- tr_state_table(s[match(c(x, y), s$channel), ])
      sfb <- cytoElements::fb_tr_set_table(sfb, now)       # the current values
      cells3 <- cytoElements::fb_bi_cells(sfb, ph, x, y, seed = seed)
      list(cells3 = cells3[, c(x, y, "rand", "combo")], panel = sfb@panel)
    })

    # edits redraw the view after a pause, if asked; Refresh draws at once
    edits <- debounce(reactive(list(
      tab(), chan1(), input$chan_y, grouping(), view_options()
    )), millis = 500)
    observeEvent(edits(), {
      if (isTRUE(input$auto_refresh)) refresh(refresh() + 1L)
    }, ignoreInit = TRUE)
    observeEvent(input$btn_refresh, refresh(refresh() + 1L), ignoreInit = TRUE)

    output$no_data_alert_ui <- renderUI({
      if (is.null(sampled())) {
        return(tags$div(
          class = "alert alert-warning", style = "display:flex; gap:10px; align-items:center;",
          icon("triangle-exclamation"),
          tags$span(tags$strong("No cells sampled. "),
                    "Use Sampling on the left to draw cells from the FCS files.")))
      }
      ph <- tryCatch(filtered_pheno(), error = function(e) NULL)
      if (!is.null(ph) && nrow(ph) == 0) {
        return(tags$div(
          class = "alert alert-danger", style = "display:flex; gap:10px; align-items:center;",
          icon("circle-xmark"),
          tags$span(tags$strong("No file retained by the filter. "),
                    "Select at least one value to keep.")))
      }
      NULL
    })

    output$plot_header_ui <- renderUI({
      req(sampled(), chan1(), tab())
      s <- tab()[row_of(chan1()), ]
      parts <- c(
        paste0("transform: ", s$method),
        if (identical(s$method, "asinh")) paste0(
          "cofactor: ", format(s$cofactor), if (s$offset != 0) paste0("  offset: ", format(s$offset))),
        if (!is.na(s$x_min) || !is.na(s$x_max)) paste0(
          "limits: [", ifelse(is.na(s$x_min), "−∞", s$x_min), ", ",
          ifelse(is.na(s$x_max), "+∞", s$x_max), "]")
      )
      tagList(
        tags$h5(style = "margin-top:0; margin-bottom:4px; color:#2c3e50; font-weight:700;",
                icon("chart-line"), " ", chan1(),
                tags$span(style = "margin-left:12px; font-size:0.8em; font-weight:400; color:#888;",
                          paste(parts, collapse = "  ·  "))),
        tags$p(style = "font-size:0.82em; color:#999; margin-bottom:8px;",
               "Y axis: ", tags$strong(input$chan_y %||% "—"))
      )
    })

    output$bi_plot <- renderPlot({
      refresh()                                   # the only dependency: see `edits`
      isolate({
        pin <- plot_inputs()
        o <- view_options()
        tryCatch(
          cytoElements::fb_bi_plot(
            pin$cells3, pin$panel, margin_process = c(o$margin_x, o$margin_y),
            neg_rand = o$neg_rand, opt_dens_colormap = o$pal_density,
            opt_inty_colormap = o$pal_intensity, color_by_x = o$color_by_x),
          error = function(e) {
            plot.new()
            title(main = paste("Plot error:", conditionMessage(e)), col.main = "red")
          })
      })
    }, height = function() {
      refresh()
      isolate({
        n_lanes <- tryCatch(nlevels(filtered_pheno()$combo), error = function(e) 1L)
        as.integer(as.numeric(input$density_height %||% 480) +
                     max(1L, n_lanes) * as.numeric(input$lane_height %||% 40))
      })
    })

    # =========================================================================
    # What the host uses
    # =========================================================================
    list(
      sampled = sampled,
      table = reactive(tab()),
      changed = reactive(tr_changed(tab())),
      grouping = grouping,
      plot = view_options,
      result = reactive({
        fb <- fb_in()
        tr_state_result(
          tab(), grouping(), view_options(),
          sample = list(n_cells = as.integer(input$n_cells %||% n_cells), seed = as.integer(seed)),
          flowbunch = fb@storage$basen)
      })
    )
  })
}

# `a` unless it is NULL, empty or NA
`%||%` <- function(a, b) if (is.null(a) || length(a) == 0 || is.na(a[[1]])) b else a
