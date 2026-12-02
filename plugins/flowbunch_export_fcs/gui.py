"""GUI of the 'Export cells to FCS' tool."""
from __future__ import annotations

import re
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QFormLayout, QLineEdit, QToolButton, QVBoxLayout, QWidget,
)

from cytoflowgui.api import ToolPlugin

# the files of a flowBunch folder: <name>-flowBunch.rds, or the .RData of older versions
SNAPSHOT = re.compile(r"^(?P<name>.+)-(flowBunch\.rds|fcsBunch\.RData)$")
GROUPINGS = [
    ("One file with all the cells", "all"),
    ("One file per batch", "batch"),
    ("One file per condition", "condition"),
    ("One file per FCS file", "file"),
]
RESERVED = ("file_no", "cell_no")


def flowbunch_names(folder: Path) -> list[str]:
    """Names of the flowBunches saved in a folder (temporary and Excel lock files are ignored)."""
    names = set()
    for f in folder.iterdir():
        m = SNAPSHOT.match(f.name)
        if m and f.is_file() and not f.name.startswith(("~$", ".")):
            names.add(m.group("name"))
    return sorted(names)


def parse_columns(text: str) -> list[str] | None:
    """'batch, condition' -> ['batch', 'condition']; None when empty."""
    cols: list[str] = []
    for part in re.split(r"[,;\n]+", text):
        part = part.strip()
        if part and part not in cols:
            cols.append(part)
    return cols or None


class Collapsible(QWidget):
    """A section that is folded until the user opens it."""

    def __init__(self, title: str, parent=None):
        super().__init__(parent)
        self.toggle = QToolButton()
        self.toggle.setText(title)
        self.toggle.setCheckable(True)
        self.toggle.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.toggle.setStyleSheet("QToolButton { border: none; font-weight: bold; }")
        self.body = QWidget()
        self.form = QFormLayout(self.body)
        self.form.setContentsMargins(16, 0, 0, 0)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(self.toggle)
        lay.addWidget(self.body)
        self.toggle.toggled.connect(self.set_open)
        self.set_open(False)

    def set_open(self, opened: bool) -> None:
        self.toggle.blockSignals(True)
        self.toggle.setChecked(opened)
        self.toggle.blockSignals(False)
        self.toggle.setArrowType(Qt.ArrowType.DownArrow if opened else Qt.ArrowType.RightArrow)
        self.body.setVisible(opened)


class FlowBunchExportFcsTool(ToolPlugin):
    def build_ui(self):
        self.intro.setText(
            "Draw the planned number of cells from each file of a flowBunch, compensate each file with its own\n"
            "matrix, and concatenate the cells to FCS file(s), with the batch, condition... as integer channels.")

        self.flowbunch_dir = self.input_picker("flowbunch_dir")          # a folder, see [[inputs]]
        self.flowbunch_dir.edit.setPlaceholderText("folder holding <name>-flowBunch.rds")
        self.counts_col = QLineEdit()
        self.counts_col.setPlaceholderText("e.g. sampling_counts_100k (made by Design sampling counts)")
        self.counts_col.setToolTip("Column of the pheno table holding the number of cells to draw in each file")
        self.by = QComboBox()
        for label, key in GROUPINGS:
            self.by.addItem(label, key)

        self.advanced = Collapsible("Advanced")
        self.batch_col = QLineEdit("batch")
        self.batch_col.setToolTip("Pheno column of the batch: used to group the files, and appended by default")
        self.cond_col = QLineEdit("condition")
        self.cond_col.setToolTip("Pheno column of the condition: used to group the files, and appended by default")
        self.annotate = QLineEdit()
        self.annotate.setPlaceholderText("optional: batch, condition (empty = the batch and condition columns)")
        self.annotate.setToolTip(
            "Pheno columns appended to the cells as <column>_no channels holding an integer code. "
            "file_no and cell_no are always appended.")
        self.seed = QLineEdit()
        self.seed.setPlaceholderText("optional: empty = one is drawn and written in the report")
        self.transform = QCheckBox("Transform each channel of the flowBunch (default: only compensation is applied)")
        af = self.advanced.form
        af.addRow("Batch column:", self.batch_col)
        af.addRow("Condition column:", self.cond_col)
        af.addRow("Columns appended:", self.annotate)
        af.addRow("Seed:", self.seed)
        af.addRow("Transformation:", self.transform)

        f = self.form
        f.addRow("flowBunch folder:", self.flowbunch_dir)
        f.addRow("Cell count column:", self.counts_col)
        f.addRow("Concatenation:", self.by)
        f.addRow(self.advanced)

    def validate(self) -> str | None:
        folder = self.flowbunch_dir.path()
        if not folder or not Path(folder).is_dir():
            return "Select the folder of a flowBunch."
        names = flowbunch_names(Path(folder))
        if not names:
            return "No flowBunch snapshot (<name>-flowBunch.rds) in this folder."
        if len(names) > 1:
            return f"Several flowBunches in this folder ({', '.join(names)}): select a folder with one."
        if not self.counts_col.text().strip():
            return "Enter the column holding the number of cells to draw in each file."
        by = self.by.currentData()
        if by == "batch" and not self.batch_col.text().strip():
            return "One file per batch needs the batch column (Advanced)."
        if by == "condition" and not self.cond_col.text().strip():
            return "One file per condition needs the condition column (Advanced)."
        bad = [c for c in (parse_columns(self.annotate.text()) or []) if c in RESERVED]
        if bad:
            return f"{', '.join(bad)} is always appended: remove it from the columns appended."
        seed = self.seed.text().strip()
        if seed and not re.fullmatch(r"\d{1,9}", seed):
            return "The seed must be a whole number (up to 9 digits), or empty."
        return None

    def collect_parameters(self) -> dict:
        seed = self.seed.text().strip()
        return {
            "flowbunch_dir": str(Path(self.flowbunch_dir.path()).resolve()),
            "counts_col": self.counts_col.text().strip(),
            "by": self.by.currentData(),
            "batch_col": self.batch_col.text().strip() or None,
            "cond_col": self.cond_col.text().strip() or None,
            "annotate": parse_columns(self.annotate.text()),
            "seed": int(seed) if seed else None,
            "transform": self.transform.isChecked(),
        }

    def apply_parameters(self, p: dict) -> list[str]:
        warns = []
        folder = p.get("flowbunch_dir") or ""
        self.flowbunch_dir.edit.setText(folder)
        if folder and not Path(folder).is_dir():
            warns.append(f"flowBunch folder not found: {folder}")
        self.counts_col.setText(p.get("counts_col") or "")
        index = self.by.findData(p.get("by"))
        self.by.setCurrentIndex(max(index, 0))
        # a level that was turned off stays off: a missing key keeps the default
        self.batch_col.setText(p["batch_col"] or "" if "batch_col" in p else "batch")
        self.cond_col.setText(p["cond_col"] or "" if "cond_col" in p else "condition")
        self.annotate.setText(", ".join(p.get("annotate") or []))
        self.seed.setText("" if p.get("seed") is None else str(p["seed"]))
        self.transform.setChecked(bool(p.get("transform")))
        if any((p.get("annotate"), p.get("seed") is not None, p.get("transform"),
                p.get("batch_col", "batch") != "batch", p.get("cond_col", "condition") != "condition")):
            self.advanced.set_open(True)
        return warns
