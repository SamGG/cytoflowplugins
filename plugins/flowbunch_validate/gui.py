"""GUI of the 'Validate flowBunch design' tool."""
from __future__ import annotations

import re
from pathlib import Path

from PySide6.QtWidgets import QCheckBox, QDoubleSpinBox, QSpinBox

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


class FlowBunchValidateTool(ToolPlugin):
    def build_ui(self):
        self.intro.setText(
            "Check the design written in the metadata of a flowBunch (batches, conditions, references),\n"
            "report what was changed in the metadata file, and write the validated flowBunch.")

        self.flowbunch_dir = self.input_picker("flowbunch_dir")          # a folder, see [[inputs]]
        self.flowbunch_dir.edit.setPlaceholderText("folder holding <name>-flowBunch.rds")
        self.meta_file = self.input_picker("meta_file", "Excel files (*.xlsx);;All files (*)")
        self.meta_file.edit.setPlaceholderText("optional: your edited copy of <name>-meta.xlsx")

        self.require_batch = QCheckBox("Every file has a batch")
        self.require_batch.setChecked(True)
        self.require_condition = QCheckBox("Every file has a condition")
        self.require_condition.setChecked(True)
        self.require_ref_file = QCheckBox("Every batch has a reference file")
        self.require_ref_batch = QCheckBox("One batch is marked as the reference batch")
        self.min_files = QSpinBox()
        self.min_files.setRange(0, 1000)
        self.min_files.setValue(2)
        self.min_files.setToolTip("Warn about the batches and conditions holding fewer files")
        self.count_ratio = QDoubleSpinBox()
        self.count_ratio.setRange(1.0, 1000.0)
        self.count_ratio.setDecimals(1)
        self.count_ratio.setValue(3.0)
        self.count_ratio.setToolTip("Warn when the mean number of cells per file differs by more than this "
                                    "factor between batches")

        f = self.form
        f.addRow("flowBunch folder:", self.flowbunch_dir)
        f.addRow("Edited metadata:", self.meta_file)
        f.addRow("Required (errors):", self.require_batch)
        f.addRow("", self.require_condition)
        f.addRow("", self.require_ref_file)
        f.addRow("", self.require_ref_batch)
        f.addRow("Min. files per group:", self.min_files)
        f.addRow("Max. cells ratio:", self.count_ratio)

    def validate(self) -> str | None:
        folder = self.flowbunch_dir.path()
        if not folder or not Path(folder).is_dir():
            return "Select the folder of a flowBunch."
        names = flowbunch_names(Path(folder))
        if not names:
            return "No flowBunch snapshot (<name>-flowBunch.rds) in this folder."
        if len(names) > 1:
            return f"Several flowBunches in this folder ({', '.join(names)}): select a folder with one."
        meta = self.meta_file.path()
        if meta:
            p = Path(meta)
            if not p.is_file():
                return "The edited metadata file does not exist."
            if p.suffix.lower() != ".xlsx":
                return "The edited metadata file must be an Excel file (.xlsx)."
        return None

    def collect_parameters(self) -> dict:
        meta = self.meta_file.path()
        return {
            "flowbunch_dir": str(Path(self.flowbunch_dir.path()).resolve()),
            "meta_file": str(Path(meta).resolve()) if meta else None,
            "require_batch": self.require_batch.isChecked(),
            "require_condition": self.require_condition.isChecked(),
            "require_ref_file": self.require_ref_file.isChecked(),
            "require_ref_batch": self.require_ref_batch.isChecked(),
            "min_files": self.min_files.value(),
            "count_ratio": self.count_ratio.value(),
        }

    def apply_parameters(self, p: dict) -> list[str]:
        warns = []
        folder = p.get("flowbunch_dir") or ""
        self.flowbunch_dir.edit.setText(folder)
        if folder and not Path(folder).is_dir():
            warns.append(f"flowBunch folder not found: {folder}")
        meta = p.get("meta_file") or ""
        self.meta_file.edit.setText(meta)
        if meta and not Path(meta).is_file():
            warns.append(f"Edited metadata file not found: {meta}")
        for box, key, default in ((self.require_batch, "require_batch", True),
                                  (self.require_condition, "require_condition", True),
                                  (self.require_ref_file, "require_ref_file", False),
                                  (self.require_ref_batch, "require_ref_batch", False)):
            box.setChecked(bool(p.get(key, default)))
        if p.get("min_files") is not None:
            self.min_files.setValue(int(p["min_files"]))
        if p.get("count_ratio") is not None:
            self.count_ratio.setValue(float(p["count_ratio"]))
        return warns
