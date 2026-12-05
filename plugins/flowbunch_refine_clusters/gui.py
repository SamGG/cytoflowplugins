"""GUI of the 'Refine clusters' tool: the flowBunch and the name of the new clustering. The browsing is done in
the window of cluster_refine, opened by the step."""
from __future__ import annotations

import re
from pathlib import Path

from PySide6.QtWidgets import QLineEdit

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


class FlowBunchRefineClustersTool(ToolPlugin):
    def build_ui(self):
        self.intro.setText(
            "Browse the clusters of a flowBunch that holds its cells, for instance the result of an import of\n"
            "analysis results. A window of linked views opens; click Apply there, and this step saves the\n"
            "clustering as a new one in a copy of the flowBunch.")
        self.run_btn.setText("Open the browser")

        self.flowbunch_dir = self.input_picker("flowbunch_dir")          # a folder, see [[inputs]]
        self.flowbunch_dir.edit.setPlaceholderText("folder holding <name>-flowBunch.rds, with its cells")
        self.clustering_name = QLineEdit()
        self.clustering_name.setPlaceholderText("default: <clustering> refined")
        self.clustering_name.setToolTip("Name of the new clustering. A name already used gets a number.")

        f = self.form
        f.addRow("flowBunch folder:", self.flowbunch_dir)
        f.addRow("New clustering:", self.clustering_name)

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
            "clustering_name": self.clustering_name.text().strip(),
        }

    def apply_parameters(self, p: dict) -> list[str]:
        warns = []
        folder = p.get("flowbunch_dir") or ""
        self.flowbunch_dir.edit.setText(folder)
        if folder and not Path(folder).is_dir():
            warns.append(f"flowBunch folder not found: {folder}")
        self.clustering_name.setText(p.get("clustering_name") or "")
        return warns
