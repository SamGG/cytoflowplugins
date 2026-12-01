# Editor of the transformation of each channel, with the bi-channel view
# (plugin flowbunch_transform_advanced).
#
# It only collects decisions: it never writes the flowBunch. When the user clicks
# Apply, the table of transformations, the grouping and the view go to script.Rmd
# through cytoflow_finish(). cytoflow_cfg(), cytoflow_protect_ui(),
# cytoflow_finish() and cytoflow_fail() come from cytoflowgui
# (rhelpers/shiny_session.R). The module is in R/mod_transform.R.

suppressPackageStartupMessages({
  library(shiny)
  library(cytoElements)
})

ui <- cytoflow_protect_ui(fluidPage(
  tags$div(
    style = "display:flex; justify-content:space-between; align-items:center;
             margin:8px 0;",
    h3("Transformation of the channels", style = "margin:0;"),
    tags$div(
      actionButton("cancel", "Cancel"),
      actionButton("apply", "Apply", class = "btn-primary")
    )
  ),
  mod_transform_ui("tr")
))

server <- function(input, output, session) {
  cfg <- cytoflow_cfg()
  fb <- tryCatch({
    fb <- fb_open(project_dir = cfg$flowbunch_dir, from = "rdata", check_fcs = FALSE)
    if (nrow(fb_tr_get_table(fb)) == 0)
      stop("No marker channel in the panel of this flowBunch.")
    fb
  }, error = function(e) cytoflow_fail(conditionMessage(e)))

  tr <- mod_transform_server(
    "tr", reactive(fb), n_cells = cfg$n_cells, seed = cfg$seed, auto_sample = TRUE
  )

  observeEvent(input$apply, cytoflow_finish(tr$result()))
  observeEvent(input$cancel, cytoflow_finish(status = "cancelled"))
}

shiny::shinyApp(ui, server)
