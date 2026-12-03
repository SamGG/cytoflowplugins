"""GUI of the 'Check flowBunch design' tool."""
from __future__ import annotations

import re
from pathlib import Path

from PySide6.QtWidgets import QCheckBox, QDoubleSpinBox, QLabel, QSpinBox

from cytoflowgui.api import ToolPlugin
from cytoflowgui.services import metatable
from cytoflowgui.widgets import ColumnCombo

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


class FlowBunchCheckDesignTool(ToolPlugin):
    def build_ui(self):
        self.intro.setText(
            "Check the design written in the metadata of a flowBunch (batches, conditions, references)\n"
            "as it is saved, and report the balance of the groups. Nothing is written.")

        self.flowbunch_dir = self.input_picker("flowbunch_dir")          # a folder, see [[inputs]]
        self.flowbunch_dir.edit.setPlaceholderText("folder holding <name>-flowBunch.rds")

        # the columns of the pheno table are listed when the folder holds one flowBunch; a name can be typed
        self.table = None
        self.columns_note = QLabel()
        self.columns_note.setStyleSheet("color: gray")
        self.count_col = ColumnCombo(numeric_only=True, exclude=("PAR",))     # PAR: parameters of the FCS file
        self.count_col.setText("TOT")
        self.count_col.setToolTip("Column of the pheno table holding the number of cells of each file")
        self.batch_col = ColumnCombo()
        self.batch_col.setText("batch")
        self.batch_col.setToolTip("Column of the pheno table holding the batch of each file")
        self.condition_col = ColumnCombo()
        self.condition_col.setText("condition")
        self.condition_col.setToolTip("Column of the pheno table holding the condition of each file")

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
        self.group_ratio = QDoubleSpinBox()
        self.group_ratio.setRange(1.0, 1000.0)
        self.group_ratio.setDecimals(1)
        self.group_ratio.setValue(3.0)
        self.group_ratio.setToolTip("Warn when the number of files of the conditions differs by more than this "
                                    "factor, in a batch or overall")
        self.min_group = QSpinBox()
        self.min_group.setRange(0, 1000)
        self.min_group.setValue(2)
        self.min_group.setToolTip("Warn when the files of a condition in a batch (a group) are fewer than this")
        self.count_ratio = QDoubleSpinBox()
        self.count_ratio.setRange(1.0, 1000.0)
        self.count_ratio.setDecimals(1)
        self.count_ratio.setValue(3.0)
        self.count_ratio.setToolTip("Warn when the mean number of cells per file differs by more than this "
                                    "factor between batches, or the number of cells of the conditions does")

        f = self.form
        f.addRow("flowBunch folder:", self.flowbunch_dir)
        f.addRow("", self.columns_note)
        f.addRow("Cell count column:", self.count_col)
        f.addRow("Condition column:", self.condition_col)
        f.addRow("Batch column:", self.batch_col)
        f.addRow("Required (errors):", self.require_condition)
        f.addRow("", self.require_batch)
        f.addRow("", self.require_ref_file)
        f.addRow("", self.require_ref_batch)
        f.addRow("Min. files per batch / condition:", self.min_files)
        f.addRow("Min. files per group (batch × condition):", self.min_group)
        f.addRow("Max. files ratio between conditions:", self.group_ratio)
        f.addRow("Max. cells ratio:", self.count_ratio)

        self.flowbunch_dir.edit.textChanged.connect(lambda _: self._reload_columns())
        self._reload_columns()

    def remember_choices(self) -> None:
        for role, combo in (("batch", self.batch_col), ("condition", self.condition_col),
                            ("count", self.count_col)):
            self.remember_column(role, combo.text())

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
        for combo in (self.batch_col, self.condition_col, self.count_col):
            combo.set_table(table)
        self.columns_note.setText(note)
        for role, combo, default in (("batch", self.batch_col, "batch"), ("condition", self.condition_col, "condition"),
                                     ("count", self.count_col, "TOT")):
            self.propose_column(combo, role, default)             # what was chosen before in this workspace

    # ---- the tool
    def validate(self) -> str | None:
        folder = self.flowbunch_dir.path()
        if not folder or not Path(folder).is_dir():
            return "Select the folder of a flowBunch."
        names = flowbunch_names(Path(folder))
        if not names:
            return "No flowBunch snapshot (<name>-flowBunch.rds) in this folder."
        if len(names) > 1:
            return f"Several flowBunches in this folder ({', '.join(names)}): select a folder with one."
        for combo, what in ((self.batch_col, "the batch"), (self.condition_col, "the condition"),
                            (self.count_col, "the number of cells")):
            if not combo.text():
                return f"Give the column holding {what} of each file."
        return None

    def collect_parameters(self) -> dict:
        return {
            "flowbunch_dir": str(Path(self.flowbunch_dir.path()).resolve()),
            "batch_col": self.batch_col.text(),
            "condition_col": self.condition_col.text(),
            "count_col": self.count_col.text(),
            "require_batch": self.require_batch.isChecked(),
            "require_condition": self.require_condition.isChecked(),
            "require_ref_file": self.require_ref_file.isChecked(),
            "require_ref_batch": self.require_ref_batch.isChecked(),
            "min_files": self.min_files.value(),
            "group_ratio": self.group_ratio.value(),
            "min_group": self.min_group.value(),
            "count_ratio": self.count_ratio.value(),
        }

    def apply_parameters(self, p: dict) -> list[str]:
        warns = []
        folder = p.get("flowbunch_dir") or ""
        self.flowbunch_dir.edit.setText(folder)
        if folder and not Path(folder).is_dir():
            warns.append(f"flowBunch folder not found: {folder}")
        self.batch_col.setText(p.get("batch_col") or "batch")
        self.condition_col.setText(p.get("condition_col") or "condition")
        self.count_col.setText(p.get("count_col") or "TOT")
        for box, key, default in ((self.require_batch, "require_batch", True),
                                  (self.require_condition, "require_condition", True),
                                  (self.require_ref_file, "require_ref_file", False),
                                  (self.require_ref_batch, "require_ref_batch", False)):
            box.setChecked(bool(p.get(key, default)))
        if p.get("min_files") is not None:
            self.min_files.setValue(int(p["min_files"]))
        if p.get("group_ratio") is not None:
            self.group_ratio.setValue(float(p["group_ratio"]))
        if p.get("min_group") is not None:
            self.min_group.setValue(int(p["min_group"]))
        if p.get("count_ratio") is not None:
            self.count_ratio.setValue(float(p["count_ratio"]))
        return warns
