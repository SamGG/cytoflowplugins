# Editor of the transformation of each channel (plugin flowbunch_transform).
#
# It only collects decisions: it never writes the flowBunch. When the user clicks
# Apply, the table of transformations goes to script.Rmd through
# cytoflow_finish(). cytoflow_cfg(), cytoflow_protect_ui(), cytoflow_finish() and
# cytoflow_fail() come from cytoflowgui (rhelpers/shiny_session.R).

suppressPackageStartupMessages(library(cytoElements))

.app <- new.env(parent = emptyenv())

# The cells are loaded once for the whole run (a reload of the page keeps them).
load_data <- function(cfg) {
  if (!is.null(.app$data)) return(.app$data)
  fb <- fb_open(project_dir = cfg$flowbunch_dir, from = "rdata", check_fcs = FALSE)
  tab <- fb_tr_get_table(fb)
  if (nrow(tab) == 0) stop("No marker channel in the panel of this flowBunch.")
  fb@options$do_transform <- FALSE        # compensated values, as they come
  fb <- fb_load_cells(
    fb, sampling = "ceil", n_cells = as.integer(cfg$n_cells),
    seed = as.integer(cfg$seed), verbose = 0
  )
  if (is.null(fb@exprs) || nrow(fb@exprs) == 0) stop("No cell could be loaded.")
  .app$data <- list(
    name = fb@storage$basen, cells = fb@exprs, pheno = fb@pheno, table = tab,
    suggested = fb_tr_suggest_cofactors(fb, tab$channel)
  )
  .app$data
}

ui <- cytoflow_protect_ui(shiny::fluidPage(
  shiny::fluidRow(
    shiny::column(8, shiny::titlePanel("Transformation of the channels")),
    shiny::column(
      4,
      shiny::div(
        style = "text-align: right; margin-top: 20px;",
        shiny::actionButton("cancel", "Cancel"),
        shiny::actionButton("apply", "Apply", class = "btn-primary")
      )
    )
  ),
  shiny::sidebarLayout(
    shiny::sidebarPanel(
      width = 3,
      shiny::selectInput("channel", "Channel", choices = NULL),
      shiny::radioButtons("method", "Transformation", c("asinh", "none"),
                          inline = TRUE),
      shiny::numericInput("cofactor", "Cofactor", DEFAULT_COFACTOR, min = 0.001),
      shiny::actionButton("suggest", "Suggest"),
      shiny::actionButton("reset", "Reset"),
      shiny::hr(),
      shiny::selectInput("group", "Colour by", choices = c("All cells" = "")),
      shiny::p(shiny::strong("Apply to all channels")),
      shiny::actionButton("suggest_all", "Suggest for all channels"),
      shiny::actionButton("reset_all", "Reset all channels")
    ),
    shiny::mainPanel(
      shiny::textOutput("info"),
      shiny::plotOutput("plot", height = "380px"),
      DT::DTOutput("table")
    )
  )
))

server <- function(input, output, session) {
  cfg <- cytoflow_cfg()
  data <- tryCatch(
    shiny::withProgress(message = "Loading cells...", load_data(cfg)),
    error = function(e) cytoflow_fail(conditionMessage(e))
  )
  state <- shiny::reactiveVal(tr_state_init(data$table))
  labels <- stats::setNames(
    data$table$channel, tr_label(data$table$channel, data$table$antigen)
  )
  shiny::updateSelectInput(session, "channel", choices = labels)
  shiny::updateSelectInput(session, "group", choices = tr_group_choices(data$pheno))

  row <- shiny::reactive({
    shiny::req(input$channel)
    which(state()$channel == input$channel)
  })
  # change the channel being edited
  set_row <- function(method = NULL, cofactor = NULL) {
    s <- state()
    i <- row()
    if (!is.null(method)) s$method[i] <- method
    if (!is.null(cofactor)) s$cofactor[i] <- cofactor
    state(s)
  }
  # show the values of the channel in the controls
  show_row <- function() {
    s <- state()[row(), ]
    shiny::updateRadioButtons(session, "method", selected = s$method)
    shiny::updateNumericInput(session, "cofactor", value = s$cofactor)
  }

  # the table is drawn once, then only its content changes: the order, the page
  # and the filter chosen by the user are kept
  table_proxy <- DT::dataTableProxy("table")

  shiny::observeEvent(input$channel, {
    show_row()
    DT::selectRows(table_proxy, row())
  })
  shiny::observeEvent(input$method, set_row(method = input$method), ignoreInit = TRUE)
  shiny::observeEvent(input$cofactor, {
    v <- input$cofactor
    if (!is.numeric(v) || !is.finite(v) || v <= 0) return()
    set_row(cofactor = v)
  }, ignoreInit = TRUE)

  shiny::observeEvent(input$suggest, {
    v <- data$suggested[[input$channel]]
    if (is.na(v)) {
      shiny::showNotification("Not enough negative values to suggest a cofactor.",
                              type = "warning")
    } else {
      set_row(method = "asinh", cofactor = v)
      show_row()
    }
  })
  shiny::observeEvent(input$suggest_all, {
    s <- state()
    v <- unname(data$suggested[s$channel])
    ok <- !is.na(v)
    s$method[ok] <- "asinh"
    s$cofactor[ok] <- v[ok]
    state(s)
    show_row()
    shiny::showNotification(sprintf("%d of %d channels suggested.", sum(ok), length(ok)))
  })
  shiny::observeEvent(input$reset, {
    s <- state()
    i <- row()
    s$method[i] <- s$method0[i]
    s$cofactor[i] <- s$cofactor0[i]
    state(s)
    show_row()
  })
  shiny::observeEvent(input$reset_all, {
    s <- state()
    s$method <- s$method0
    s$cofactor <- s$cofactor0
    state(s)
    show_row()
  })
  # a click on a row of the table selects the channel
  shiny::observeEvent(input$table_rows_selected, {
    i <- input$table_rows_selected
    if (length(i) == 1 && !identical(state()$channel[i], input$channel)) {
      shiny::updateSelectInput(session, "channel", selected = state()$channel[i])
    }
  })

  groups <- shiny::reactive(tr_group_values(data$cells, data$pheno, input$group))
  plot_data <- shiny::reactive({
    s <- state()[row(), ]
    tr_plot_data(
      data$cells, groups(), s$channel,
      now = list(method = s$method0, cofactor = s$cofactor0),
      new = list(method = s$method, cofactor = s$cofactor)
    )
  })
  output$plot <- shiny::renderPlot(
    tr_plot(plot_data(), names(labels)[labels == input$channel])
  )
  output$info <- shiny::renderText(sprintf(
    "%s: %s cells from %d file(s); %d channel(s) changed.", data$name,
    format(nrow(data$cells), big.mark = ","), nrow(data$pheno),
    sum(tr_changed(state()))
  ))
  output$table <- DT::renderDT({
    # drawn once, whatever the channel list holds yet: nothing here may stop
    # the drawing (a req() would leave the table empty for good)
    shown <- tr_table_data(shiny::isolate(state()), data$suggested)
    chosen <- match(shiny::isolate(input$channel), shown$channel)
    if (length(chosen) != 1 || is.na(chosen)) chosen <- 1L    # the first channel
    tab <- DT::datatable(
      shown, rownames = FALSE,
      selection = list(mode = "single", selected = chosen),
      options = list(pageLength = 15, dom = "tip")
    )
    DT::formatRound(tab, c("cofactor", "suggested"), digits = 0)
  })
  shiny::observeEvent(state(), {
    DT::replaceData(
      table_proxy, tr_table_data(state(), data$suggested), rownames = FALSE,
      resetPaging = FALSE, clearSelection = "none"
    )
  }, ignoreInit = TRUE)

  shiny::observeEvent(input$apply, {
    cytoflow_finish(c(
      tr_state_result(state()),
      list(flowbunch = data$name,
           sample = list(n_cells = cfg$n_cells, seed = cfg$seed))
    ))
  })
  shiny::observeEvent(input$cancel, cytoflow_finish(status = "cancelled"))
}

shiny::shinyApp(ui, server)
