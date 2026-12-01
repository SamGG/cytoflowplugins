"""GUI of the 'Adjust transformations (advanced)' tool: what the editor needs. The editing is done in a
Shiny app (app/), in the web browser."""
from __future__ import annotations

import re
from pathlib import Path

from PySide6.QtWidgets import QSpinBox

from cytoflowgui.api import ToolPlugin

# the files of a flowBunch folder: <name>-flowBunch.rds, or the .RData of older versions
SNAPSHOT = re.compile(r"^(?P<name>.+)-(flowBunch\.rds|fcsBunch\.RData)$")


def flowbunch_names(folder: Path) -> list[str]:
    """Names of the flowBunches saved in a folder (temporary and Excel lock files are ignored)."""
    names = set()
    for f in folder.iterdir():
        m = SNAPSHOT.match(f.name)
        if m and f.is_file() and not f.name.startswith(("~$", ".")):
            names.add(m.group("name"))
    return sorted(names)


class FlowBunchTransformAdvancedTool(ToolPlugin):
    def build_ui(self):
        self.intro.setText(
            "Adjust the transformation of each channel (cofactor, offset, floor and ceiling) while looking at the\n"
            "cells by group. The editor opens in your web browser; click Apply there, and this step writes the\n"
            "flowBunch with the new transformations, and a report.")
        self.run_btn.setText("Open the editor")

        self.flowbunch_dir = self.input_picker("flowbunch_dir")          # a folder, see [[inputs]]
        self.flowbunch_dir.edit.setPlaceholderText("folder holding <name>-flowBunch.rds")
        self.n_cells = QSpinBox()
        self.n_cells.setRange(500, 200_000)       # fb_load_cells needs at least 500
        self.n_cells.setSingleStep(500)
        self.n_cells.setValue(5000)
        self.n_cells.setToolTip("Cells drawn from each file for the views: more cells give a smoother view "
                                "and a slower editor. It can be changed in the editor.")
        self.seed = QSpinBox()
        self.seed.setRange(0, 999_999_999)
        self.seed.setValue(1)
        self.seed.setToolTip("The same seed draws the same cells")

        f = self.form
        f.addRow("flowBunch folder:", self.flowbunch_dir)
        f.addRow("Cells per file:", self.n_cells)
        f.addRow("Seed:", self.seed)

    def validate(self) -> str | None:
        folder = self.flowbunch_dir.path()
        if not folder or not Path(folder).is_dir():
            return "Select the folder of a flowBunch."
        names = flowbunch_names(Path(folder))
        if not names:
            return "No flowBunch snapshot (<name>-flowBunch.rds) in this folder."
        if len(names) > 1:
            return f"Several flowBunches in this folder ({', '.join(names)}): select a folder with one."
        return None

    def collect_parameters(self) -> dict:
        return {
            "flowbunch_dir": str(Path(self.flowbunch_dir.path()).resolve()),
            "n_cells": self.n_cells.value(),
            "seed": self.seed.value(),
        }

    def apply_parameters(self, p: dict) -> list[str]:
        warns = []
        folder = p.get("flowbunch_dir") or ""
        self.flowbunch_dir.edit.setText(folder)
        if folder and not Path(folder).is_dir():
            warns.append(f"flowBunch folder not found: {folder}")
        self.n_cells.setValue(int(p.get("n_cells") or 5000))
        self.seed.setValue(int(p.get("seed") if p.get("seed") is not None else 1))
        return warns
