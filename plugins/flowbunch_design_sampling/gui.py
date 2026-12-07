"""GUI of the 'Design sampling counts' tool."""
from __future__ import annotations

import re
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QComboBox, QFormLayout, QLabel, QLineEdit, QSpinBox, QToolButton, QVBoxLayout, QWidget,
)

from cytoflowgui.api import ToolPlugin
from cytoflowgui.services import metatable
from cytoflowgui.widgets import ColumnCombo

# the files of a flowBunch folder: <name>-flowBunch.rds, or the .RData of older versions
SNAPSHOT = re.compile(r"^(?P<name>.+)-(flowBunch\.rds|fcsBunch\.RData)$")
SUFFIX = re.compile(r"^[A-Za-z0-9._-]+$")
INCOMPLETE = [("Warn and go on", "warn"), ("Stop", "stop"),
              ("Keep the conditions present in every batch", "common")]
MAX_CELLS = 2_000_000_000


def flowbunch_names(folder: Path) -> list[str]:
    """Names of the flowBunches saved in a folder (temporary and Excel lock files are ignored)."""
    names = set()
    for f in folder.iterdir():
        m = SNAPSHOT.match(f.name)
        if m and f.is_file() and not f.name.startswith(("~$", ".")):
            names.add(m.group("name"))
    return sorted(names)


def weights_hint(table, column: str, default: str) -> str:
    """Placeholder of a weights field: 'e.g. ctrl=1, treated=1' from the values found in the column."""
    try:
        values = [v for v, _ in table.distinct(column.strip())[:3]] if table is not None and column.strip() else []
    except metatable.MetaError:
        values = []
    return "optional: e.g. " + ", ".join(f"{v}=1" for v in values) + " (empty = equal)" if values else default


def parse_weights(text: str, what: str) -> dict[str, float] | None:
    """'C01=1, C02=2' -> {'C01': 1.0, 'C02': 2.0}; None when empty. ValueError with a message when wrong."""
    text = text.strip()
    if not text:
        return None
    out: dict[str, float] = {}
    for part in re.split(r"[,;\n]+", text):
        part = part.strip()
        if not part:
            continue
        label, sep, value = part.rpartition("=")
        label = label.strip()
        if not sep or not label:
            raise ValueError(f"{what} weights: '{part}' is not in the form label=number.")
        try:
            weight = float(value.strip())             # the comma separates the entries: write 0.5, not 0,5
        except ValueError:
            raise ValueError(f"{what} weights: '{value.strip()}' is not a number.") from None
        if weight < 0 or weight != weight or weight == float("inf"):
            raise ValueError(f"{what} weights must be numbers >= 0.")
        if label in out:
            raise ValueError(f"{what} weights: '{label}' is given twice.")
        out[label] = weight
    return out or None


def format_weights(weights: dict | None) -> str:
    return ", ".join(f"{k}={v:g}" for k, v in (weights or {}).items())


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


class FlowBunchSamplingTool(ToolPlugin):
    def build_ui(self):
        self.intro.setText(
            "Decide how many cells to draw from each file of a flowBunch, split across its batches and\n"
            "conditions, and write the counts to a new column of the pheno table.")

        self.flowbunch_dir = self.input_picker("flowbunch_dir")          # a folder, see [[inputs]]
        self.flowbunch_dir.edit.setPlaceholderText("folder holding <name>-flowBunch.rds")
        self.total_cells = QSpinBox()
        self.total_cells.setRange(1, MAX_CELLS)
        self.total_cells.setValue(100_000)
        self.total_cells.setGroupSeparatorShown(True)
        self.total_cells.setToolTip("Total number of cells to draw from all the files")
        self.suffix = QLineEdit()
        self.suffix.setPlaceholderText("e.g. 100k: the column is sampling_counts_<name>")
        # the columns of the pheno table of the flowBunch are listed; a name can still be typed
        self.table = None
        self.columns_note = QLabel()
        self.columns_note.setStyleSheet("color: gray")
        self.count_col = ColumnCombo(numeric_only=True)
        self.count_col.setText("TOT")
        self.count_col.setToolTip("Column of the pheno table holding the number of cells of each file")
        self.cond_col = ColumnCombo(allow_empty=True)
        self.cond_col.setText("condition")
        self.cond_col.setToolTip("Empty: no condition level")
        self.batch_col = ColumnCombo(allow_empty=True)
        self.batch_col.setText("batch")
        self.batch_col.setToolTip("Empty: no batch level")

        self.advanced = Collapsible("Advanced")
        self.file_weight_col = ColumnCombo(numeric_only=True, allow_empty=True)
        self.file_weight_col.setPlaceholderText("optional: numeric column, >= 0")
        self.cond_weights = QLineEdit()
        self.batch_weights = QLineEdit()
        self.seed = QLineEdit()
        self.seed.setPlaceholderText("optional: empty = one is drawn and written in the report")
        self.incomplete = QComboBox()
        for label, key in INCOMPLETE:
            self.incomplete.addItem(label, key)
        self.incomplete.setToolTip("What to do when some batch x condition combinations have no file")
        af = self.advanced.form
        af.addRow("File weight column:", self.file_weight_col)
        af.addRow("Condition weights:", self.cond_weights)
        af.addRow("Batch weights:", self.batch_weights)
        af.addRow("Incomplete design:", self.incomplete)
        af.addRow("Seed:", self.seed)

        f = self.form
        f.addRow("flowBunch folder:", self.flowbunch_dir)
        f.addRow("", self.columns_note)
        self.result_col = QLabel()
        self.result_col.setStyleSheet("color: gray")
        self.result_col.setTextInteractionFlags(Qt.TextSelectableByMouse)
        f.addRow("Name of the design:", self.suffix)
        f.addRow("Resulting column:", self.result_col)
        f.addRow("Total cells:", self.total_cells)
        f.addRow("Cell count column:", self.count_col)
        f.addRow("Condition column:", self.cond_col)
        f.addRow("Batch column:", self.batch_col)
        f.addRow(self.advanced)

        self.flowbunch_dir.edit.textChanged.connect(lambda _: self._reload_columns())
        self.suffix.textChanged.connect(lambda _: self._update_result_col())
        self._update_result_col()
        self.cond_col.editTextChanged.connect(lambda _: self._update_hints())
        self.batch_col.editTextChanged.connect(lambda _: self._update_hints())
        self._reload_columns()

    # ---- the columns of the pheno table
    def _reload_columns(self) -> None:
        """List the columns of the pheno sheet of <name>-meta.xlsx in the flowBunch folder (when it is there)."""
        folder, table, note = self.flowbunch_dir.path(), None, ""
        if folder and Path(folder).is_dir():
            names = flowbunch_names(Path(folder))
            meta = Path(folder) / f"{names[0]}-meta.xlsx" if len(names) == 1 else None
            if meta is None:
                note = "Select a folder with one flowBunch to list the columns of its pheno table."
            elif not meta.is_file():
                note = f"{meta.name} not found: type the names of the columns."
            else:
                try:
                    table = metatable.read_table(meta, "pheno")
                    note = f"Columns of the pheno table of {meta.name} ({table.n_rows} files)."
                except metatable.MetaError as e:
                    note = f"The columns cannot be listed ({e}): type their names."
        self.table = table
        for combo in (self.count_col, self.cond_col, self.batch_col, self.file_weight_col):
            combo.set_table(table)
        self.columns_note.setText(note)
        for role, combo, default in (("count", self.count_col, "TOT"), ("condition", self.cond_col, "condition"),
                                     ("batch", self.batch_col, "batch")):
            self.propose_column(combo, role, default)             # what was chosen before in this workspace
        self._update_hints()

    def remember_choices(self) -> None:
        for role, combo in (("count", self.count_col), ("condition", self.cond_col), ("batch", self.batch_col)):
            self.remember_column(role, combo.text())

    def _update_result_col(self) -> None:
        """The column written to the pheno table: sampling_counts_<name of the design>."""
        name = self.suffix.text().strip()
        self.result_col.setText(f"sampling_counts_{name}" if name else "sampling_counts_<name of the design>")

    def _update_hints(self) -> None:
        """The values of the condition and batch columns, as an example of the weights."""
        self.cond_weights.setPlaceholderText(weights_hint(
            self.table, self.cond_col.text(), "optional: ctrl=1, treated=2 (empty = equal)"))
        self.batch_weights.setPlaceholderText(weights_hint(
            self.table, self.batch_col.text(), "optional: b1=1, b2=2 (empty = equal)"))

    def validate(self) -> str | None:
        folder = self.flowbunch_dir.path()
        if not folder or not Path(folder).is_dir():
            return "Select the folder of a flowBunch."
        names = flowbunch_names(Path(folder))
        if not names:
            return "No flowBunch snapshot (<name>-flowBunch.rds) in this folder."
        if len(names) > 1:
            return f"Several flowBunches in this folder ({', '.join(names)}): select a folder with one."
        suffix = self.suffix.text().strip()
        if not suffix:
            return "Enter a name for the design: it ends the name of the new column."
        if not SUFFIX.match(suffix):
            return "The name of the design can hold letters, digits, '.', '_' and '-' only."
        if not self.count_col.text().strip():
            return "Enter the column holding the number of cells of each file."
        for what, edit in (("Condition", self.cond_weights), ("Batch", self.batch_weights)):
            try:
                parse_weights(edit.text(), what)
            except ValueError as e:
                return str(e)
        if self.cond_weights.text().strip() and not self.cond_col.text().strip():
            return "Condition weights need a condition column."
        if self.batch_weights.text().strip() and not self.batch_col.text().strip():
            return "Batch weights need a batch column."
        seed = self.seed.text().strip()
        if seed and not re.fullmatch(r"\d{1,9}", seed):
            return "The seed must be a whole number (up to 9 digits), or empty."
        return None

    def collect_parameters(self) -> dict:
        seed = self.seed.text().strip()
        return {
            "flowbunch_dir": str(Path(self.flowbunch_dir.path()).resolve()),
            "total_cells": self.total_cells.value(),
            "suffix": self.suffix.text().strip(),
            "count_col": self.count_col.text().strip(),
            "cond_col": self.cond_col.text().strip() or None,
            "batch_col": self.batch_col.text().strip() or None,
            "file_weight_col": self.file_weight_col.text().strip() or None,
            "cond_weights": parse_weights(self.cond_weights.text(), "Condition"),
            "batch_weights": parse_weights(self.batch_weights.text(), "Batch"),
            "incomplete": self.incomplete.currentData(),
            "seed": int(seed) if seed else None,
        }

    def apply_parameters(self, p: dict) -> list[str]:
        warns = []
        folder = p.get("flowbunch_dir") or ""
        self.flowbunch_dir.edit.setText(folder)
        if folder and not Path(folder).is_dir():
            warns.append(f"flowBunch folder not found: {folder}")
        if p.get("total_cells") is not None:
            self.total_cells.setValue(int(p["total_cells"]))
        self.suffix.setText(p.get("suffix") or "")
        self.count_col.setText(p.get("count_col") or "TOT")
        # a level that was turned off stays off: a missing key keeps the default
        self.cond_col.setText(p["cond_col"] or "" if "cond_col" in p else "condition")
        self.batch_col.setText(p["batch_col"] or "" if "batch_col" in p else "batch")
        self.file_weight_col.setText(p.get("file_weight_col") or "")
        self.cond_weights.setText(format_weights(p.get("cond_weights")))
        self.batch_weights.setText(format_weights(p.get("batch_weights")))
        index = self.incomplete.findData(p.get("incomplete"))
        self.incomplete.setCurrentIndex(index if index >= 0 else 0)
        self.seed.setText("" if p.get("seed") is None else str(p["seed"]))
        if any((p.get("file_weight_col"), p.get("cond_weights"), p.get("batch_weights"), p.get("seed") is not None,
                p.get("incomplete") not in (None, "warn"))):
            self.advanced.set_open(True)
        return warns
