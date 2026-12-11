Plugin folder layout: plugins/<id>/{plugin.toml, gui.py, script.Rmd, help.html}
Dev: set CYTOFLOW_PLUGINS_DIR to the absolute path of the 'plugins' folder.
How to write a plugin: cytoflowgui/docs/writing_a_plugin.md

Help website (GitHub Pages, folder `docs/`): https://samgg.github.io/cytoflowplugins/
After changing a `help.html` or a `plugin.toml`, run `python tools/make_docs.py` and commit `docs/`.
The front page `docs/index.md` is edited by hand.
