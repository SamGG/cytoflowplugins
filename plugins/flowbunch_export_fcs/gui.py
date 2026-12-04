"""GUI of the 'Export cells to FCS' tool."""
from __future__ import annotations

import re
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QFormLayout, QLabel, QLineEdit, QToolButton, QVBoxLayout, QWidget,
)

from cytoflowgui.api import ToolPlugin
from cytoflowgui.services import metatable
from cytoflowgui.widgets import ColumnCombo, ColumnListEdit, split_names

# the files of a flowBunch folder: <name>-flowBunch.rds, or the .RData of older versions
SNAPSHOT = re.compile(r"^(?P<name>.+)-(flowBunch\.rds|fcsBunch\.RData)$")
GROUPINGS = [
    ("One file with all the cells", "all"),
    ("One file per FCS file", "file"),
    ("One file per condition × batch", "condition_batch"),
    ("One file per batch", "batch"),
    ("One file per condition", "condition"),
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


def parse_columns(text: str, known=()) -> list[str] | None:
    """'batch, condition' -> ['batch', 'condition']; None when empty. See `widgets.split_names` for the
    separators; `known` are the columns of the table."""
    return split_names(text, known) or None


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
        # the columns of the pheno table are listed when the folder holds one flowBunch; a name can still be typed
        self.table = None
        self.columns_note = QLabel()
        self.columns_note.setStyleSheet("color: gray")
        self.counts_col = ColumnCombo(numeric_only=True, exclude=("PAR",))
        self.counts_col.setPlaceholderText("e.g. sampling_counts_100k (made by Design sampling counts)")
        self.counts_col.setToolTip("Column of the pheno table holding the number of cells to draw in each file")
        self.by = QComboBox()
        for label, key in GROUPINGS:
            self.by.addItem(label, key)

        self.advanced = Collapsible("Advanced")
        self.batch_col = ColumnCombo(allow_empty=True)
        self.batch_col.setText("batch")
        self.batch_col.setToolTip("Pheno column of the batch: used to group the files, and appended by default")
        self.cond_col = ColumnCombo(allow_empty=True)
        self.cond_col.setText("condition")
        self.cond_col.setToolTip("Pheno column of the condition: used to group the files, and appended by default")
        self.annotate = ColumnListEdit(exclude=RESERVED)         # file_no and cell_no are always appended
        self.annotate.setPlaceholderText("empty = no column appended")
        self.annotate.setToolTip(
            "Pheno columns appended to the cells as <column>_no channels holding an integer code. "
            "file_no and cell_no are always appended.")
        self.seed = QLineEdit()
        self.seed.setPlaceholderText("optional: empty = one is drawn and written in the report")
        self.transform = QCheckBox("Transform each channel of the flowBunch (default: only compensation is applied)")
        self.exclude_empty = QCheckBox("Exclude files with an empty value (NA) in the grouping column(s)")
        self.exclude_empty.setToolTip("Unchecked: those files are exported in a group named NA. "
                                      "To leave out chosen files, give them a count of 0.")
        af = self.advanced.form
        af.addRow("Condition column:", self.cond_col)
        af.addRow("Batch column:", self.batch_col)
        af.addRow("Empty values:", self.exclude_empty)
        af.addRow("Seed:", self.seed)
        af.addRow("Transformation:", self.transform)

        f = self.form
        f.addRow("flowBunch folder:", self.flowbunch_dir)
        f.addRow("", self.columns_note)
        f.addRow("Cell count column:", self.counts_col)
        f.addRow("Concatenation:", self.by)
        self.excluded_note = QLabel()            # the files that the concatenation leaves out
        self.excluded_note.setWordWrap(True)
        self.excluded_note.setStyleSheet("color: gray")
        f.addRow("", self.excluded_note)
        f.addRow("Columns appended:", self.annotate)
        f.addRow(self.advanced)

        self._auto_annotate = ""                 # what the form wrote in 'Columns appended'
        self._annotate_custom = False            # the user changed it: the form leaves it alone
        self._filling = False
        self.annotate.changed.connect(self._annotate_changed)
        self.flowbunch_dir.edit.textChanged.connect(lambda _: self._reload_columns())
        self.batch_col.editTextChanged.connect(lambda _: self._fill_annotate())
        self.cond_col.editTextChanged.connect(lambda _: self._fill_annotate())
        self.by.currentIndexChanged.connect(lambda _: self._update_excluded())
        self.exclude_empty.toggled.connect(lambda _: self._update_excluded())
        for combo in (self.counts_col, self.batch_col, self.cond_col):
            combo.editTextChanged.connect(lambda _: self._update_excluded())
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
                    note = f"The columns cannot be listed ({e}): type the names of the columns."
        self.table = table
        for widget in (self.counts_col, self.batch_col, self.cond_col, self.annotate):
            widget.set_table(table)
        self.columns_note.setText(note)
        self.propose_column(self.batch_col, "batch", "batch")      # what was chosen before in this workspace
        self.propose_column(self.cond_col, "condition", "condition")
        self._fill_annotate()
        self._update_excluded()

    def _update_excluded(self) -> None:
        """Say how many files have an empty value in a column of the concatenation (from the xlsx), and what
        happens to them. The checkbox is only for the concatenations that use a column."""
        by, t = self.by.currentData(), self.table
        columns = []
        if by in ("condition", "condition_batch"):
            columns.append(self.cond_col.text())
        if by in ("batch", "condition_batch"):
            columns.append(self.batch_col.text())
        self.exclude_empty.setEnabled(bool(columns))
        note = ""
        if t is not None and columns and all(t.has_column(c) for c in columns):
            counts = self.counts_col.text()
            drawn = t.values(counts) if t.has_column(counts) else [1] * t.n_rows
            texts = [t.texts(c) for c in columns]
            n = sum(1 for i, v in enumerate(drawn)
                    if v not in (None, "", 0) and any(col[i] in ("", "NA") for col in texts))
            if n:
                fate = "left out" if self.exclude_empty.isChecked() else "exported in the NA group"
                note = (f"{n} file(s) with cells to draw have an empty value in {' or '.join(columns)}: "
                        f"they will be {fate}.")
        self.excluded_note.setText(note)

    def _fill_annotate(self) -> None:
        """Write in 'Columns appended' the condition and batch columns (those the table has, when there is one),
        until the user changes the field: their list, even empty, is then kept."""
        names = []
        for name in (self.cond_col.text(), self.batch_col.text()):
            if name and name not in names and (self.table is None or self.table.has_column(name)):
                names.append(name)
        self._auto_annotate = ", ".join(names)
        if not self._annotate_custom:
            self._filling = True
            self.annotate.setText(self._auto_annotate)
            self._filling = False

    def _annotate_changed(self) -> None:
        if not self._filling:                    # typed or ticked; writing the filled value back resumes filling
            self._annotate_custom = self.annotate.text() != self._auto_annotate

    def remember_choices(self) -> None:
        self.remember_column("batch", self.batch_col.text())
        self.remember_column("condition", self.cond_col.text())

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
        if by in ("batch", "condition_batch") and not self.batch_col.text().strip():
            return "This concatenation needs the batch column (Advanced)."
        if by in ("condition", "condition_batch") and not self.cond_col.text().strip():
            return "This concatenation needs the condition column (Advanced)."
        bad = [c for c in self.annotate.selected() if c in RESERVED]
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
            "annotate": self.annotate.selected(),          # what the field lists; empty: no column
            "seed": int(seed) if seed else None,
            "transform": self.transform.isChecked(),
            "exclude_empty": self.exclude_empty.isEnabled() and self.exclude_empty.isChecked(),
        }

    def apply_parameters(self, p: dict) -> list[str]:
        warns = []
        self._annotate_custom = False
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
        saved = p.get("annotate")
        if saved is None:                        # an older step that saved no list: filled as in a new form
            self._fill_annotate()
        else:
            self.annotate.set_selected(saved)
            self._annotate_custom = True         # the saved list is kept, whatever the columns chosen
        self.seed.setText("" if p.get("seed") is None else str(p["seed"]))
        self.transform.setChecked(bool(p.get("transform")))
        self.exclude_empty.setChecked(bool(p.get("exclude_empty")))
        if any((self.annotate.text() != self._auto_annotate, p.get("seed") is not None, p.get("transform"),
                p.get("exclude_empty"),
                p.get("batch_col", "batch") != "batch", p.get("cond_col", "condition") != "condition")):
            self.advanced.set_open(True)
        return warns
