"""GUI of the 'Split cells into FCS files' tool."""
from __future__ import annotations

import re
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QAbstractItemView, QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFormLayout, QHBoxLayout, QLabel,
    QLineEdit, QListWidget, QListWidgetItem, QPushButton, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget,
)

from cytoflowgui.api import ToolPlugin
from cytoflowgui.services import fcs, metatable
from cytoflowgui.widgets import ColumnCombo, MarkerSelector

# the files of a flowBunch folder: <name>-flowBunch.rds, or the .RData of older versions
SNAPSHOT = re.compile(r"^(?P<name>.+)-(flowBunch\.rds|fcsBunch\.RData)$")
FCS_FILTER = "FCS files (*.fcs);;All files (*)"
MODES = [
    ("One file per FCS file", "file"),
    ("One file per cluster or group (all files together)", "cluster"),
    ("One file per FCS file and cluster or group", "file_cluster"),
]
NAME_BY = [("Name of the cluster", "name"), ("Number of the cluster", "id"), ("Number and name", "id_name")]
UNNAMED = "(unnamed)"            # the annotation of a clustering that has one only, without a name
DEFAULT_REMAINING = "other"


def flowbunch_names(folder: Path) -> list[str]:
    """Names of the flowBunches saved in a folder (temporary and Excel lock files are ignored)."""
    names = set()
    for f in folder.iterdir():
        m = SNAPSHOT.match(f.name)
        if m and f.is_file() and not f.name.startswith(("~$", ".")):
            names.add(m.group("name"))
    return sorted(names)


def safe_tag(text: str) -> str:
    """What the script makes of a name to put it in a file name (R: .safe_label), lowercase to compare."""
    return re.sub(r"[^A-Za-z0-9._-]+", "_", text)


def _read(meta: Path, sheet: str):
    try:
        return metatable.read_table(meta, sheet)
    except metatable.MetaError:
        return None


def _column(table, name: str) -> list[str] | None:
    real = table.find_column(name)
    return table.texts(real) if real else None


def read_clusterings(meta: Path) -> list[tuple[str, str]] | None:
    """[(channel, name)] of the clusterings of the sheet 'analysis' of <name>-meta.xlsx; None when the file or
    the sheet is not there (flowBunch saved by an older version)."""
    table = _read(meta, "analysis")
    if table is None:
        return None
    channel, name, kind = (_column(table, c) for c in ("fcs_colname", "name", "type"))
    if channel is None or kind is None:
        return None
    names = name or channel
    return [(c, n or c) for c, n, k in zip(channel, names, kind) if k.strip().lower() == "cluster" and c]


def read_dictionary(meta: Path) -> dict[str, dict[str, list[tuple[int, str]]]] | None:
    """{channel: {annotation: [(level, label)]}} of the sheet 'dictionary'. The annotation of a clustering that
    has one only, without a name, is ''. None when there is no such sheet."""
    table = _read(meta, "dictionary")
    if table is None:
        return None
    channel, level, label = (_column(table, c) for c in ("fcs_colname", "level", "label"))
    if channel is None or level is None or label is None:
        return None
    annotation = _column(table, "pheno_col") or [""] * len(channel)
    out: dict[str, dict[str, list[tuple[int, str]]]] = {}
    for c, a, lv, lb in zip(channel, annotation, level, label):
        if not c:
            continue
        try:
            code = int(float(lv))
        except ValueError:
            continue
        out.setdefault(c, {}).setdefault("" if a.strip().upper() == "NA" else a, []).append((code, lb))
    return out


class ClusterPickDialog(QDialog):
    """Tick the clusters of a group. The clusters of the other groups cannot be ticked."""

    def __init__(self, levels: list[tuple[int, str]], chosen: list[int], taken: set[int], parent=None):
        super().__init__(parent)
        self.setWindowTitle("Clusters of the group")
        self.list = QListWidget()
        for level, label in levels:
            item = QListWidgetItem(f"{level}   {label}" if label != str(level) else str(level))
            item.setData(Qt.ItemDataRole.UserRole, level)
            if level in taken:
                item.setFlags(Qt.ItemFlag.NoItemFlags)
                item.setToolTip("In another group")
            else:
                item.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsUserCheckable)
                item.setCheckState(Qt.CheckState.Checked if level in chosen else Qt.CheckState.Unchecked)
            self.list.addItem(item)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        lay = QVBoxLayout(self)
        lay.addWidget(self.list)
        lay.addWidget(buttons)
        self.resize(320, 420)

    def chosen(self) -> list[int]:
        return [it.data(Qt.ItemDataRole.UserRole) for i in range(self.list.count())
                if (it := self.list.item(i)).checkState() == Qt.CheckState.Checked]


class FlowBunchSplitTool(ToolPlugin):
    def build_ui(self):
        self.intro.setText(
            "Split the cells of a flowBunch (or of one FCS file that holds a file number) into FCS files: one per\n"
            "file, one per cluster or group of clusters, or one per file and cluster. Clusters can be merged.")
        self._pheno = self._panel = None
        self._clusterings: list[tuple[str, str]] | None = None      # (channel, name); None: no sheet 'analysis'
        self._dictionary: dict | None = None                        # None: no sheet 'dictionary'
        self._fcs_channels: list[fcs.Channel] = []
        self._groups: list[dict] = []                               # {"suffix": str, "clusters": [int]}
        self._loading = False

        self.flowbunch_dir = self.input_picker("flowbunch_dir")          # a folder, see [[inputs]]
        self.flowbunch_dir.edit.setPlaceholderText("folder holding <name>-flowBunch.rds")
        self.folder_note = QLabel()
        self.folder_note.setStyleSheet("color: gray")
        self.folder_note.setWordWrap(True)
        self.fcs = self.input_picker("fcs_file", FCS_FILTER)
        self.fcs.edit.setPlaceholderText("optional: empty = the cells held by the flowBunch")

        self.file_ch = QComboBox()
        self.file_ch.setEditable(True)
        self.file_ch.setEditText("file_no")
        self.file_ch.setToolTip("Channel of the cells that holds the number of the file (file_no of pheno)")
        self.file_name = ColumnCombo(allow_empty=True)
        self.file_name.setPlaceholderText("empty = name of the FCS file")
        self.file_name.setToolTip("Column of the pheno table that names the files written")
        self.mode = QComboBox()
        for label, key in MODES:
            self.mode.addItem(label, key)

        self.cluster_ch = QComboBox()
        self.cluster_ch.setEditable(True)
        self.cluster_ch.setToolTip("Clustering channel: the cluster number of each cell")
        self.annotation = QComboBox()
        self.annotation.setEditable(True)
        self.annotation.setToolTip("Annotation that names the clusters, when the clustering has several")
        self.name_by = QComboBox()
        for label, key in NAME_BY:
            self.name_by.addItem(label, key)
        self.name_by.setToolTip("How a cluster alone is named in a file name (clusters of a group take its suffix)")
        self.cluster_note = QLabel()
        self.cluster_note.setStyleSheet("color: gray")
        self.cluster_note.setWordWrap(True)

        self.group_table = QTableWidget(0, 2)
        self.group_table.setHorizontalHeaderLabels(["Suffix", "Clusters"])
        self.group_table.horizontalHeader().setStretchLastSection(True)
        self.group_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.group_table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.group_table.setMinimumHeight(self.group_table.fontMetrics().height() * 5 + 40)
        self.add_btn, self.pick_btn, self.remove_btn = QPushButton("Add"), QPushButton("Clusters…"), QPushButton("Remove")
        self.pick_btn.setToolTip("Choose the clusters of the selected group")
        buttons = QVBoxLayout()
        for b in (self.add_btn, self.pick_btn, self.remove_btn):
            buttons.addWidget(b)
        buttons.addStretch(1)
        row = QHBoxLayout()
        row.setContentsMargins(0, 0, 0, 0)
        row.addWidget(self.group_table, 1)
        row.addLayout(buttons)
        self.groups_box = QWidget()
        self.groups_box.setLayout(row)
        self.write_rest = QCheckBox("Write the other clusters in one file, suffix:")
        self.write_rest.setChecked(True)
        self.rest_suffix = QLineEdit(DEFAULT_REMAINING)
        rest = QWidget()
        rl = QHBoxLayout(rest)
        rl.setContentsMargins(0, 0, 0, 0)
        rl.addWidget(self.write_rest)
        rl.addWidget(self.rest_suffix, 1)
        self.rest_row = rest

        self.markers = MarkerSelector()
        self.markers.setToolTip("Channels written. None selected = all the channels")
        self.keep_analysis = QCheckBox("Keep the channels of the analysis (dimension reductions, clusterings)")
        self.keep_analysis.setChecked(True)
        self.channels_note = QLabel()
        self.channels_note.setStyleSheet("color: gray")

        f = self.form
        f.addRow("flowBunch folder:", self.flowbunch_dir)
        f.addRow("", self.folder_note)
        f.addRow("Cells in one FCS file:", self.fcs)
        f.addRow("File channel:", self.file_ch)
        f.addRow("File name column:", self.file_name)
        f.addRow("Split:", self.mode)
        f.addRow("Clustering channel:", self.cluster_ch)
        f.addRow("Annotation:", self.annotation)
        f.addRow("Name of a cluster:", self.name_by)
        f.addRow("", self.cluster_note)
        self._add_top_row("Groups of clusters:", self.groups_box)
        f.addRow("", self.rest_row)
        self._add_top_row("Channels to keep:", self.markers)
        f.addRow("", self.keep_analysis)
        f.addRow("", self.channels_note)

        self.flowbunch_dir.edit.textChanged.connect(lambda _: self._reload())
        self.fcs.edit.textChanged.connect(lambda _: self._load_fcs())
        self.mode.currentIndexChanged.connect(lambda _: self._update_state())
        self.cluster_ch.editTextChanged.connect(self._cluster_changed)
        self.annotation.editTextChanged.connect(lambda _: self._annotation_changed())
        self.file_ch.editTextChanged.connect(lambda _: self._refresh_markers())
        self.write_rest.toggled.connect(lambda _: self._update_state())
        self.add_btn.clicked.connect(self._add_clicked)
        self.pick_btn.clicked.connect(self._pick_clicked)
        self.remove_btn.clicked.connect(self._remove_clicked)
        self.group_table.itemChanged.connect(self._suffix_edited)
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
            note = f"{meta.name} not found: type the names of the channels."
        else:
            self._pheno, self._panel = _read(meta, "pheno"), _read(meta, "panel")
            self._clusterings, self._dictionary = read_clusterings(meta), read_dictionary(meta)
            if self._clusterings is None:
                note = (f"{meta.name} has no sheet 'analysis' (saved by an older version): type the clustering "
                        "channel, the cluster names are then not listed.")
            elif not self._clusterings:
                note = "This flowBunch has no clustering: use cells in an FCS file, and type its clustering channel."
            else:
                note = f"{len(self._clusterings)} clustering(s) in {meta.name}."
        self.folder_note.setText(note)
        self.file_name.set_table(self._pheno)
        self._fill_clusterings()
        self._refresh_markers()
        self._update_state()

    def _load_fcs(self) -> None:
        path = self.fcs.path()
        self._fcs_channels = []
        if path and Path(path).is_file():
            try:
                self._fcs_channels = fcs.read_channels(path)
            except Exception as e:  # noqa: BLE001
                self.channels_note.setText(f"Cannot read the FCS header: {e}")
        self._fill_clusterings()
        self._refresh_markers()
        self._update_state()

    def _fill_clusterings(self) -> None:
        """The clusterings of the flowBunch, then the channels of the FCS file; the text is kept (typed names)."""
        current = self.cluster_ch.currentText().strip()
        self.cluster_ch.blockSignals(True)
        self.cluster_ch.clear()
        listed = set()
        for channel, name in self._clusterings or []:
            self.cluster_ch.addItem(channel)
            self.cluster_ch.setItemData(self.cluster_ch.count() - 1, name, Qt.ItemDataRole.ToolTipRole)
            listed.add(channel)
        for ch in self._fcs_channels:
            if ch.name not in listed:
                self.cluster_ch.addItem(ch.name)
        self.file_ch.blockSignals(True)
        file_current = self.file_ch.currentText().strip()
        self.file_ch.clear()
        for ch in self._fcs_channels:
            self.file_ch.addItem(ch.name)
        self.file_ch.setEditText(file_current or "file_no")
        self.file_ch.blockSignals(False)
        if not current and self._clusterings and len(self._clusterings) == 1:
            current = self._clusterings[0][0]
        self.cluster_ch.setEditText(current)
        self.cluster_ch.blockSignals(False)
        self._fill_annotations()

    # ---- annotations and clusters
    def _annotations(self) -> list[str]:
        """The annotations the dictionary has for the clustering channel ('' = one without name)."""
        return list((self._dictionary or {}).get(self.cluster_ch.currentText().strip(), {}))

    def _fill_annotations(self) -> None:
        annotations = self._annotations()
        current = self.annotation.currentText().strip()
        self.annotation.blockSignals(True)
        self.annotation.clear()
        for a in annotations:
            self.annotation.addItem(a or UNNAMED, a)
        if current in annotations or (current == UNNAMED and "" in annotations):
            self.annotation.setEditText(current)
        elif len(annotations) == 1:
            self.annotation.setEditText(annotations[0] or UNNAMED)
        else:
            self.annotation.setEditText("")
        self.annotation.lineEdit().setPlaceholderText("choose one" if len(annotations) > 1 else "")
        self.annotation.blockSignals(False)
        self._refresh_groups()
        self._update_state()

    def _annotation_text(self) -> str | None:
        text = self.annotation.currentText().strip()
        return None if not text or text == UNNAMED else text

    def _levels(self) -> list[tuple[int, str]]:
        """The clusters (code, name) of the clustering and annotation chosen, when the dictionary is known."""
        by_annotation = (self._dictionary or {}).get(self.cluster_ch.currentText().strip(), {})
        if not by_annotation:
            return []
        annotation = self._annotation_text()
        key = annotation if annotation in by_annotation else ("" if "" in by_annotation else None)
        if key is None:
            key = next(iter(by_annotation)) if len(by_annotation) == 1 else None
        return sorted(by_annotation[key]) if key is not None else []

    def _cluster_changed(self, _text: str) -> None:
        if not self._loading:
            self._groups = []                          # the codes of another clustering mean something else
        self._fill_annotations()
        self._refresh_markers()

    def _annotation_changed(self) -> None:
        self._refresh_groups()
        self._update_state()

    # ---- groups
    def set_groups(self, groups: list[dict]) -> None:
        self._groups = [{"suffix": g["suffix"], "clusters": [int(c) for c in g["clusters"]]} for g in groups]
        self._refresh_groups()
        self._update_state()

    def _label_of(self, code: int) -> str:
        return dict(self._levels()).get(code, "")

    def _refresh_groups(self) -> None:
        t = self.group_table
        t.blockSignals(True)
        t.setRowCount(len(self._groups))
        for i, g in enumerate(self._groups):
            t.setItem(i, 0, QTableWidgetItem(g["suffix"]))
            text = ", ".join(f"{c} {self._label_of(c)}".strip() for c in g["clusters"])
            item = QTableWidgetItem(text)
            item.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable)
            t.setItem(i, 1, item)
        t.blockSignals(False)

    def _suffix_edited(self, item: QTableWidgetItem) -> None:
        if item.column() == 0 and 0 <= item.row() < len(self._groups):
            self._groups[item.row()]["suffix"] = item.text().strip()

    def _taken(self, but: int) -> set[int]:
        return {c for i, g in enumerate(self._groups) if i != but for c in g["clusters"]}

    def _choose(self, row: int) -> None:
        levels = self._levels()
        if not levels:
            self._warn("Clusters", "The clusters are not listed: the flowBunch has no dictionary for this "
                                   "clustering. Save the flowBunch again with the current version.")
            return
        dlg = ClusterPickDialog(levels, self._groups[row]["clusters"], self._taken(row), self)
        if dlg.exec():
            self._groups[row]["clusters"] = dlg.chosen()
            self._refresh_groups()

    def _add_clicked(self) -> None:
        self._groups.append({"suffix": f"group{len(self._groups) + 1}", "clusters": []})
        self._refresh_groups()
        self.group_table.selectRow(len(self._groups) - 1)
        self._choose(len(self._groups) - 1)
        self._update_state()

    def _pick_clicked(self) -> None:
        row = self.group_table.currentRow()
        if 0 <= row < len(self._groups):
            self._choose(row)

    def _remove_clicked(self) -> None:
        row = self.group_table.currentRow()
        if 0 <= row < len(self._groups):
            del self._groups[row]
            self._refresh_groups()
            self._update_state()

    # ---- channels
    def _refresh_markers(self) -> None:
        """Channels offered: those of the FCS file when one is given, else the panel of the flowBunch."""
        file_ch, cluster_ch = self.file_ch.currentText().strip(), self.cluster_ch.currentText().strip()
        if self._fcs_channels:
            pairs = fcs.markers(self._fcs_channels, [file_ch, cluster_ch, "cell_no"])
        elif self._panel is not None and self._panel.find_column("fcs_colname"):
            channels = self._panel.texts(self._panel.find_column("fcs_colname"))
            antigen = (self._panel.texts(self._panel.find_column("antigen")) if self._panel.find_column("antigen")
                       else [""] * len(channels))
            pairs = [(a or c, c) for c, a in zip(channels, antigen) if c]
        else:
            pairs = []
        self.markers.set_markers(pairs)
        self.channels_note.setText(
            "file_no, cell_no and the clustering channel are always written; none selected = all channels.")

    def _update_state(self) -> None:
        by_cluster = self.mode.currentData() != "file"
        for w in (self.cluster_ch, self.annotation, self.groups_box, self.rest_row):
            w.setEnabled(by_cluster)
        self.annotation.setEnabled(by_cluster and (len(self._annotations()) != 1))
        grouped = by_cluster and bool(self._groups)
        self.name_by.setEnabled(by_cluster and not grouped)
        self.rest_suffix.setEnabled(by_cluster and self.write_rest.isChecked())
        self.rest_row.setEnabled(by_cluster and grouped)
        self.cluster_note.setText(self._cluster_note() if by_cluster else "")

    def _cluster_note(self) -> str:
        annotations, levels = self._annotations(), self._levels()
        if not self.cluster_ch.currentText().strip():
            return ""
        if self._dictionary is None:
            return "No dictionary in the flowBunch: the clusters are named by their number."
        if not annotations:
            return "This channel is not in the dictionary: the clusters are named by their number."
        if len(annotations) > 1 and self._annotation_text() is None:
            return f"{len(annotations)} annotations: choose the one that names the clusters."
        return f"{len(levels)} cluster(s)." if levels else ""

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
        if self.fcs.path() and not Path(self.fcs.path()).is_file():
            return "The FCS file does not exist."
        if not self.file_ch.currentText().strip():
            return "Enter the channel that holds the number of the file."
        if self.mode.currentData() == "file":
            return None
        cluster = self.cluster_ch.currentText().strip()
        if not cluster:
            return "Enter the clustering channel."
        if cluster == self.file_ch.currentText().strip():
            return "The file and clustering channels must differ."
        if len(self._annotations()) > 1 and self._annotation_text() is None:
            return "The clustering has several annotations: choose one."
        return self._validate_groups()

    def _validate_groups(self) -> str | None:
        levels = self._levels()
        if not self._groups:
            if self.name_by.currentData() == "name" and levels:
                tags: dict[str, list[str]] = {}
                for _, label in levels:
                    tags.setdefault(safe_tag(label).lower(), []).append(label)
                twice = [v[0] for v in tags.values() if len(v) > 1]
                if twice:
                    return (f"Clusters with the same name ({', '.join(twice)}): name them by number and name, "
                            "or merge them in a group.")
            return None
        seen: dict[str, str] = {}
        used: set[int] = set()
        for g in self._groups:
            suffix = g["suffix"].strip()
            if not suffix:
                return "Each group needs a suffix."
            if not g["clusters"]:
                return f"The group '{suffix}' has no cluster."
            if (key := safe_tag(suffix).lower()) in seen:
                return f"Two groups would give the same file name: '{seen[key]}' and '{suffix}'."
            seen[key] = suffix
            if used & set(g["clusters"]):
                return f"Cluster(s) in several groups: {', '.join(map(str, sorted(used & set(g['clusters']))))}."
            used |= set(g["clusters"])
        if self.write_rest.isChecked():
            rest = self.rest_suffix.text().strip()
            if not rest:
                return "Enter the suffix of the other clusters, or untick the box."
            if safe_tag(rest).lower() in seen:
                return f"A group already has the suffix '{seen[safe_tag(rest).lower()]}'."
        return None

    def collect_parameters(self) -> dict:
        by = self.mode.currentData()
        fcs_path = self.fcs.path()
        return {
            "flowbunch_dir": str(Path(self.flowbunch_dir.path()).resolve()),
            "fcs_file": str(Path(fcs_path).resolve()) if fcs_path else None,
            "file_channel": self.file_ch.currentText().strip(),
            "file_name_col": self.file_name.text() or None,
            "by": by,
            "cluster_channel": self.cluster_ch.currentText().strip() or None,
            "annotation": self._annotation_text(),
            "name_by": self.name_by.currentData(),
            "groups": ([{"suffix": g["suffix"].strip(), "clusters": list(g["clusters"])} for g in self._groups]
                       if by != "file" else []),
            "remaining": self.rest_suffix.text().strip() if self.write_rest.isChecked() else None,
            "fcs_colnames": [channel for _, channel in self.markers.selected_pairs()],   # empty = all
            "keep_analysis": self.keep_analysis.isChecked(),
        }

    def apply_parameters(self, p: dict) -> list[str]:
        warns = []
        self._loading = True
        try:
            folder = p.get("flowbunch_dir") or ""
            self.flowbunch_dir.edit.setText(folder)
            if folder and not Path(folder).is_dir():
                warns.append(f"flowBunch folder not found: {folder}")
            path = p.get("fcs_file") or ""
            self.fcs.edit.setText(path)
            if path and not Path(path).is_file():
                warns.append(f"FCS file not found: {path}")
            self.file_ch.setEditText(p.get("file_channel") or "file_no")
            self.file_name.setText(p.get("file_name_col") or "")
            index = self.mode.findData(p.get("by"))
            self.mode.setCurrentIndex(max(index, 0))
            self.cluster_ch.setEditText(p.get("cluster_channel") or "")
            self.annotation.setEditText(p.get("annotation") or "")
            index = self.name_by.findData(p.get("name_by"))
            self.name_by.setCurrentIndex(max(index, 0))
            self.set_groups(p.get("groups") or [])
            levels = {c for c, _ in self._levels()}
            if levels:
                gone = sorted({c for g in self._groups for c in g["clusters"]} - levels)
                if gone:
                    warns.append(f"Clusters not found in the dictionary: {', '.join(map(str, gone))}")
            remaining = p.get("remaining") if "remaining" in p else DEFAULT_REMAINING
            self.write_rest.setChecked(remaining is not None)
            self.rest_suffix.setText(remaining or DEFAULT_REMAINING)
            missing = self.markers.set_selected(p.get("fcs_colnames") or [])
            if missing:
                warns.append(f"Channels not found: {', '.join(missing)}")
            self.keep_analysis.setChecked(bool(p.get("keep_analysis", True)))
        finally:
            self._loading = False
        self._update_state()
        return warns
