"""GUI of the 'Extract cluster features' tool."""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QCheckBox, QComboBox, QFormLayout, QLabel, QSpinBox, QWidget

from cytoflowgui.api import ToolPlugin
from cytoflowgui.services.metatable import flowbunch_names, read_clusterings, read_dictionary, try_read_table
from cytoflowgui.widgets import ColumnCombo, MarkerSelector

LONG_FORMATS = [("CSV", "csv"), ("XLSX (at most 1,048,575 rows)", "xlsx")]
UNNAMED = "(unnamed)"            # the annotation of a clustering that has one only, without a name
DEFAULT_MIN_CELLS = 10


class FlowBunchExtractFeaturesTool(ToolPlugin):
    def build_ui(self):
        self.intro.setText(
            "For one clustering of a flowBunch that holds its cells: counts and frequencies of the clusters in\n"
            "each file, the MFI of the lineage markers of each cluster, and the MFI and quantiles of functional\n"
            "markers per cluster and file.")
        self._pheno = self._panel = None
        self._clusterings: list[tuple[str, str]] | None = None      # (channel, name); None: no sheet 'analysis'
        self._dictionary: dict | None = None                        # None: no sheet 'dictionary'

        self.flowbunch_dir = self.input_picker("flowbunch_dir")          # a folder, see [[inputs]]
        self.flowbunch_dir.edit.setPlaceholderText("folder holding <name>-flowBunch.rds, saved with its cells")
        self.folder_note = QLabel()
        self.folder_note.setStyleSheet("color: gray")
        self.folder_note.setWordWrap(True)
        self.file_name = ColumnCombo(allow_empty=True)
        self.file_name.setPlaceholderText("empty = name of the FCS file")
        self.file_name.setToolTip("Column of the pheno table that names the files in the tables")

        self.cluster_ch = QComboBox()
        self.cluster_ch.setEditable(True)
        self.cluster_ch.setToolTip("Clustering channel: the cluster number of each cell")
        self.annotation = QComboBox()
        self.annotation.setEditable(True)
        self.annotation.setToolTip("Annotation that names the clusters, when the clustering has several")
        self.cluster_note = QLabel()
        self.cluster_note.setStyleSheet("color: gray")
        self.cluster_note.setWordWrap(True)

        self.lineage = MarkerSelector()
        self.lineage.setToolTip("Markers that tell the clusters apart: MFI of each cluster (required)")
        self.functional = MarkerSelector()
        self.functional.setToolTip("Markers measured in each file: MFI and quantiles of each cluster in each "
                                   "file (optional)")
        self.min_cells = QSpinBox()
        self.min_cells.setRange(1, 1_000_000)
        self.min_cells.setValue(DEFAULT_MIN_CELLS)
        self.min_cells.setToolTip("Least number of cells of a cluster in a file to compute its MFI and "
                                  "quantiles; below, they are left empty")
        self.include_unassigned = QCheckBox("Keep the unassigned cells (cluster 0) in the counts and frequencies")
        self.include_unassigned.setChecked(True)
        self.long_format = QComboBox()
        for label, key in LONG_FORMATS:
            self.long_format.addItem(label, key)
        self.long_format.setToolTip("Format of the long table, one row per value")

        f = self.form
        f.addRow("flowBunch folder:", self.flowbunch_dir)
        f.addRow("", self.folder_note)
        f.addRow("File name column:", self.file_name)
        f.addRow("Clustering:", self.cluster_ch)
        f.addRow("Annotation:", self.annotation)
        f.addRow("", self.cluster_note)
        self._add_top_row("Lineage markers:", self.lineage)
        self._add_top_row("Functional markers (optional):", self.functional)
        f.addRow("Minimum cells:", self.min_cells)
        f.addRow("", self.include_unassigned)
        f.addRow("Long table:", self.long_format)

        self.flowbunch_dir.edit.textChanged.connect(lambda _: self._reload())
        self.cluster_ch.editTextChanged.connect(lambda _: self._fill_annotations())
        self.annotation.editTextChanged.connect(lambda _: self._update_state())
        self.functional.changed.connect(self._update_state)
        self._reload()

    def _add_top_row(self, text: str, widget: QWidget):
        """Form row whose label stays at the top of a tall widget."""
        row = self.form.rowCount()
        self.form.addRow(QLabel(text), widget)
        item = self.form.itemAt(row, QFormLayout.ItemRole.LabelRole)
        if item is not None:
            item.setAlignment(Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft)

    # ---- the flowBunch: sheets of <name>-meta.xlsx
    def _meta_path(self) -> Path | None:
        folder = self.flowbunch_dir.path()
        if not folder or not Path(folder).is_dir():
            return None
        names = flowbunch_names(Path(folder))
        return Path(folder) / f"{names[0]}-meta.xlsx" if len(names) == 1 else None

    def _reload(self) -> None:
        folder, meta = self.flowbunch_dir.path(), self._meta_path()
        self._pheno = self._panel = self._clusterings = self._dictionary = None
        note = ""
        if not folder or not Path(folder).is_dir():
            note = "Select the folder of a flowBunch."
        elif meta is None:
            note = "Select a folder with one flowBunch to list its columns, channels and clusterings."
        elif not meta.is_file():
            note = f"{meta.name} not found: type the clustering channel and the markers."
        else:
            self._pheno, self._panel = try_read_table(meta, "pheno"), try_read_table(meta, "panel")
            self._clusterings, self._dictionary = read_clusterings(meta), read_dictionary(meta)
            if not self._clusterings:
                note = "This flowBunch has no clustering."
            else:
                note = f"{len(self._clusterings)} clustering(s) in {meta.name}."
        self.folder_note.setText(note)
        self.file_name.set_table(self._pheno)
        self._fill_clusterings()
        self._refresh_markers()

    def _fill_clusterings(self) -> None:
        """The clusterings of the flowBunch; the text is kept (typed name, parameters of a Re-run)."""
        current = self.cluster_ch.currentText().strip()
        self.cluster_ch.blockSignals(True)
        self.cluster_ch.clear()
        for channel, name in self._clusterings or []:
            self.cluster_ch.addItem(channel)
            self.cluster_ch.setItemData(self.cluster_ch.count() - 1, name, Qt.ItemDataRole.ToolTipRole)
        if not current and self._clusterings and len(self._clusterings) == 1:
            current = self._clusterings[0][0]
        self.cluster_ch.setEditText(current)
        self.cluster_ch.blockSignals(False)
        self._fill_annotations()

    # ---- annotations
    def _annotation_list(self) -> list[str]:
        """The annotations the dictionary has for the clustering ('' = one without name)."""
        return list((self._dictionary or {}).get(self.cluster_ch.currentText().strip(), {}))

    def _fill_annotations(self) -> None:
        annotations = self._annotation_list()
        current = self.annotation.currentText().strip()
        self.annotation.blockSignals(True)
        self.annotation.clear()
        for a in annotations:
            self.annotation.addItem(a or UNNAMED, a)
        if len(annotations) == 1:
            self.annotation.setEditText(annotations[0] or UNNAMED)
        elif current in annotations or (current == UNNAMED and "" in annotations):
            self.annotation.setEditText(current)
        else:
            self.annotation.setEditText("")
        self.annotation.lineEdit().setPlaceholderText("choose one" if len(annotations) > 1 else "")
        self.annotation.blockSignals(False)
        self._update_state()

    def _annotation_text(self) -> str | None:
        text = self.annotation.currentText().strip()
        return None if not text or text == UNNAMED else text

    # ---- markers: the panel of the flowBunch
    def _refresh_markers(self) -> None:
        pairs: list[tuple[str, str]] = []
        if self._panel is not None and self._panel.find_column("fcs_colname"):
            channels = self._panel.texts(self._panel.find_column("fcs_colname"))
            antigen = (self._panel.texts(self._panel.find_column("antigen")) if self._panel.find_column("antigen")
                       else [""] * len(channels))
            pairs = [(a or c, c) for c, a in zip(channels, antigen) if c]
        for selector in (self.lineage, self.functional):
            selector.set_markers(pairs)

    def _update_state(self) -> None:
        annotations = self._annotation_list()
        self.annotation.setEnabled(len(annotations) != 1)
        self.min_cells.setEnabled(bool(self.functional.selected()))
        self.cluster_note.setText(self._cluster_note(annotations))

    def _cluster_note(self, annotations: list[str]) -> str:
        if not self.cluster_ch.currentText().strip():
            return ""
        if self._dictionary is None:
            return ""
        if len(annotations) > 1 and self._annotation_text() is None:
            return f"{len(annotations)} annotations: choose the one that names the clusters."
        return ""

    # ---- validation and parameters
    def validate(self) -> str | None:
        folder = self.flowbunch_dir.path()
        if not folder or not Path(folder).is_dir():
            return "Select the folder of a flowBunch."
        names = flowbunch_names(Path(folder))
        if not names:
            return "No flowBunch snapshot (<name>-flowBunch.rds) in this folder."
        if len(names) > 1:
            return f"Several flowBunches in this folder ({', '.join(names)}): select a folder with one."
        if not self.cluster_ch.currentText().strip():
            return "No clustering found: choose the clustering channel."
        if len(self._annotation_list()) > 1 and self._annotation_text() is None:
            return "The clustering has several annotations: choose one."
        if not self.lineage.selected():
            return "Select at least one lineage marker."
        return None

    def collect_parameters(self) -> dict:
        return {
            "flowbunch_dir": str(Path(self.flowbunch_dir.path()).resolve()),
            "file_name_col": self.file_name.text() or None,
            "cluster_channel": self.cluster_ch.currentText().strip() or None,
            "annotation": self._annotation_text(),
            "lineage": [channel for _, channel in self.lineage.selected_pairs()],
            "functional": [channel for _, channel in self.functional.selected_pairs()],
            "min_cells": self.min_cells.value(),
            "include_unassigned": self.include_unassigned.isChecked(),
            "long_format": self.long_format.currentData(),
        }

    def apply_parameters(self, p: dict) -> list[str]:
        warns = []
        folder = p.get("flowbunch_dir") or ""
        self.flowbunch_dir.edit.setText(folder)
        if folder and not Path(folder).is_dir():
            warns.append(f"flowBunch folder not found: {folder}")
        self.file_name.setText(p.get("file_name_col") or "")
        self.cluster_ch.setEditText(p.get("cluster_channel") or "")
        self.annotation.setEditText(p.get("annotation") or "")
        for key, selector, label in (("lineage", self.lineage, "Lineage"), ("functional", self.functional,
                                                                           "Functional")):
            missing = selector.set_selected(p.get(key) or [])
            if missing:
                warns.append(f"{label} markers not found: {', '.join(missing)}")
        try:
            self.min_cells.setValue(int(p.get("min_cells", DEFAULT_MIN_CELLS)))
        except (TypeError, ValueError):
            self.min_cells.setValue(DEFAULT_MIN_CELLS)
        self.include_unassigned.setChecked(bool(p.get("include_unassigned", True)))
        index = self.long_format.findData(p.get("long_format"))
        self.long_format.setCurrentIndex(max(index, 0))
        self._update_state()
        return warns
