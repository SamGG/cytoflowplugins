"""GUI of the 'Import analysis results' tool."""
from __future__ import annotations

import re
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QAbstractItemView, QComboBox, QHBoxLayout, QHeaderView, QLabel, QLineEdit, \
    QTableWidget, QTableWidgetItem, QWidget

from cytoflowgui.api import ToolPlugin
from cytoflowgui.services import fcs

# the files of a flowBunch folder: <name>-meta.json, or the .rds / .RData of older versions
SNAPSHOT = re.compile(r"^(?P<name>.+)-(meta\.json|flowBunch\.rds|fcsBunch\.RData)$")
ROLES = [("ignore", "ignore"), ("dimension reduction", "dr"), ("clustering", "cluster")]
KEYS = ("file_no", "cell_no")
# UMAP_1, tSNE-X, PC2: a stem that names a reduction, then the axis
DR_AXIS = re.compile(r"^(?P<stem>.*?(?:umap|t-?sne|phate|pacmap|trimap|pca|pc|dr|fit-?sne|force)\D*?)"
                     r"[ _.\-]*(?P<axis>[12xy])$", re.IGNORECASE)
CLUSTERING = re.compile(r"cluster|leiden|louvain|flowsom|phenograph|k-?means|hdbscan|population", re.IGNORECASE)
COLUMNS = ("Channel", "Role", "Name")


def flowbunch_names(folder: Path) -> list[str]:
    """Names of the flowBunches saved in a folder (temporary and Excel lock files are ignored)."""
    names = set()
    for f in folder.iterdir():
        m = SNAPSHOT.match(f.name)
        if m and f.is_file() and not f.name.startswith(("~$", ".")):
            names.add(m.group("name"))
    return sorted(names)


def exported_files(folder: Path) -> list[Path]:
    """The FCS files written by an export step: those of the fcs/ folder next to its flowBunch."""
    d = folder / "fcs"
    return sorted(f for f in d.glob("*") if f.is_file() and f.suffix.lower() == ".fcs") if d.is_dir() else []


def guess_roles(names: list[str]) -> dict[str, tuple[str, str]]:
    """{channel: (role, name)} proposed from the names of the new channels. Two channels that differ by
    their axis make a dimension reduction."""
    roles = {n: ("cluster" if CLUSTERING.search(n) else "ignore", n) for n in names}
    stems: dict[str, dict[str, str]] = {}
    for n in names:
        m = DR_AXIS.match(n)
        if m:
            axis = "1" if m["axis"].lower() in "1x" else "2"
            stems.setdefault(m["stem"].rstrip(" _.-"), {})[axis] = n
    for stem, axes in stems.items():
        if set(axes) == {"1", "2"}:
            for n in axes.values():
                roles[n] = ("dr", stem)
    return roles


class FlowBunchImportAnalysisTool(ToolPlugin):
    def build_ui(self):
        self.intro.setText(
            "Import the dimension reductions and clusterings that another software added to exported cells.\n"
            "The cells are matched by file_no and cell_no with those of the export step.")

        self.export_dir = self.input_picker("export_dir")
        self.export_dir.edit.setPlaceholderText("data folder of an Export cells to FCS step")
        self.analyzed = self.input_picker("analyzed_file", "FCS files (*.fcs)")
        self.analyzed.edit.setPlaceholderText("FCS file returned by the other software")
        self.labels_file = self.input_picker("labels_file", "Tables (*.csv *.tsv *.txt *.xlsx)")
        self.labels_file.edit.setPlaceholderText("optional: columns pheno_col, fcs_colname, level, label")
        self.labels_dir = self.input_picker("labels_dir")
        self.labels_dir.edit.setPlaceholderText("optional: folder of <channel>.csv files (value, label)")

        self.file_no = QComboBox()
        self.cell_no = QComboBox()
        for combo in (self.file_no, self.cell_no):
            combo.setEditable(False)
        self.channels_note = QLabel()
        self.channels_note.setWordWrap(True)
        self.channels_note.setStyleSheet("color: gray")
        self.table = QTableWidget(0, len(COLUMNS))
        self.table.setHorizontalHeaderLabels(COLUMNS)
        self.table.verticalHeader().setVisible(False)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.table.setMinimumHeight(220)
        self.table.setToolTip("The channels that the export did not write. A dimension reduction is two channels "
                              "with the same name.")

        # the only plot of cells: one dimension reduction coloured by one clustering
        self.show_dr = QComboBox()
        self.show_cluster = QComboBox()
        display = QWidget()
        row = QHBoxLayout(display)
        row.setContentsMargins(0, 0, 0, 0)
        for text, combo in (("dimension reduction", self.show_dr), ("clustering", self.show_cluster)):
            row.addWidget(QLabel(text))
            row.addWidget(combo, 1)
        display.setToolTip("The dimension reduction plotted in the report, and the clustering that colours it.")

        keys = QWidget()
        row = QHBoxLayout(keys)
        row.setContentsMargins(0, 0, 0, 0)
        for text, combo in (("file_no", self.file_no), ("cell_no", self.cell_no)):
            row.addWidget(QLabel(text))
            row.addWidget(combo, 1)
        keys.setToolTip("The channels of the analyzed file that hold file_no and cell_no.")
        self.heatmap_note = QLabel()
        self.heatmap_note.setStyleSheet("color: gray")
        self.preferences_changed()

        f = self.form
        f.addRow("Export folder:", self.export_dir)
        f.addRow("Analyzed FCS file:", self.analyzed)
        f.addRow("Matching keys:", keys)
        f.addRow("New channels:", self.table)
        f.addRow("", self.channels_note)
        f.addRow("Select display:", display)
        f.addRow("", self.heatmap_note)
        f.addRow("Cluster labels file:", self.labels_file)
        f.addRow("or Astrolabe folder:", self.labels_dir)

        self._channels: list[str] = []          # of the analyzed file
        self._sent: list[str] = []              # of the export
        self._note = ""                         # what went wrong when reading the headers
        self.export_dir.edit.textChanged.connect(lambda _: self._reload_channels())
        self.analyzed.edit.textChanged.connect(lambda _: self._reload_channels())
        self.file_no.currentTextChanged.connect(lambda _: self._fill_table())
        self.cell_no.currentTextChanged.connect(lambda _: self._fill_table())
        self._reload_channels()

    def preferences_changed(self) -> None:
        self.heatmap_note.setText(
            f"MFI heatmap: {self.preference('mfi_color_scale')}, {self.preference('mfi_color_scaling')} "
            "(set in ? > Preferences > Graphs)")

    # ---- the channels
    def _reload_channels(self) -> None:
        """Read the headers of the analyzed file and of the first exported file."""
        note = ""
        self._channels, self._sent = [], []
        folder, path = self.export_dir.path(), self.analyzed.path()
        try:
            if folder and Path(folder).is_dir():
                files = exported_files(Path(folder))
                if files:
                    self._sent = [c.name for c in fcs.read_channels(str(files[0]))]
                else:
                    note = "No exported FCS file in the fcs/ folder of the export folder."
            if path and Path(path).is_file():
                self._channels = [c.name for c in fcs.read_channels(path)]
        except Exception as e:  # noqa: BLE001 - a broken header is a note, the script says more
            note = f"The channels cannot be read: {e}"
        for combo, key in ((self.file_no, KEYS[0]), (self.cell_no, KEYS[1])):
            chosen = combo.currentText()
            combo.blockSignals(True)
            combo.clear()
            combo.addItems(self._channels)
            wanted = chosen if chosen in self._channels else key
            combo.setCurrentIndex(self._channels.index(wanted) if wanted in self._channels else -1)
            combo.blockSignals(False)
        self._note = note
        self._fill_table()

    def new_channels(self) -> list[str]:
        """The channels of the analyzed file that the export did not write (and that are not keys)."""
        if not self._sent:
            return []
        known = set(self._sent) | {self.file_no.currentText(), self.cell_no.currentText()}
        return [c for c in self._channels if c not in known]

    def _fill_table(self) -> None:
        kept = self.roles()
        names = self.new_channels()
        guessed = guess_roles(names)
        self.table.setRowCount(len(names))
        for row, channel in enumerate(names):
            role, name = kept.get(channel, guessed[channel])
            item = QTableWidgetItem(channel)
            item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsEditable)
            self.table.setItem(row, 0, item)
            combo = QComboBox()
            for text, value in ROLES:
                combo.addItem(text, value)
            combo.setCurrentIndex(combo.findData(role))
            edit = QLineEdit(name)
            self.table.setCellWidget(row, 1, combo)
            self.table.setCellWidget(row, 2, edit)
            combo.currentIndexChanged.connect(lambda _: self._fill_display())
            edit.textChanged.connect(lambda _: self._fill_display())
        self._fill_display()
        note = self._note
        if not note and self._channels and not (self.file_no.currentText() and self.cell_no.currentText()):
            note = "Choose the channels that hold file_no and cell_no."
        elif not note and self._sent and self._channels and not names:
            note = "The analyzed file has no channel that the export did not write."
        elif not note and not names:
            note = "The channels are listed once the export folder and the analyzed file are given."
        self.channels_note.setText(note)

    def _fill_display(self) -> None:
        """The choices of the display follow the table. An item is told by its (first) channel, so that the
        choice stays when it is renamed."""
        dr, clusters = self.analysis()
        for combo, items in ((self.show_dr, [(d["name"], d["x"]) for d in dr]),
                             (self.show_cluster, [(c["name"], c["channel"]) for c in clusters])):
            chosen = combo.currentData()
            combo.clear()
            for name, channel in items:
                combo.addItem(name, channel)
            combo.setCurrentIndex(max(combo.findData(chosen), 0) if items else -1)
            combo.setEnabled(bool(items))

    def roles(self) -> dict[str, tuple[str, str]]:
        """{channel: (role, name)} as shown in the table."""
        return {self.table.item(r, 0).text(): (self.table.cellWidget(r, 1).currentData(),
                                               self.table.cellWidget(r, 2).text().strip())
                for r in range(self.table.rowCount())}

    def set_role(self, channel: str, role: str, name: str) -> bool:
        for r in range(self.table.rowCount()):
            if self.table.item(r, 0).text() == channel:
                combo = self.table.cellWidget(r, 1)
                combo.setCurrentIndex(combo.findData(role))
                self.table.cellWidget(r, 2).setText(name)
                return True
        return False

    def analysis(self) -> tuple[list[dict], list[dict]]:
        """(dimension reductions [{name, x, y}], clusterings [{name, channel}]), in the order of the file."""
        reductions: dict[str, list[str]] = {}
        clusters = []
        for channel, (role, name) in self.roles().items():
            if role == "dr":
                reductions.setdefault(name, []).append(channel)
            elif role == "cluster":
                clusters.append({"name": name, "channel": channel})
        dr = [{"name": n, "x": c[0], "y": c[1] if len(c) > 1 else ""} for n, c in reductions.items()]
        return dr, clusters

    # ---- the tool
    def validate(self) -> str | None:
        folder = self.export_dir.path()
        if not folder or not Path(folder).is_dir():
            return "Select the data folder of an export step."
        names = flowbunch_names(Path(folder))
        if len(names) != 1:
            return "The export folder must hold one flowBunch (<name>-meta.json)."
        if not exported_files(Path(folder)):
            return "No exported FCS file in the fcs/ folder of the export folder."
        path = self.analyzed.path()
        if not path or not Path(path).is_file():
            return "Select the FCS file returned by the other software."
        if not self.file_no.currentText() or not self.cell_no.currentText():
            return "Choose the channels that hold file_no and cell_no."
        if self.file_no.currentText() == self.cell_no.currentText():
            return "file_no and cell_no need two different channels."
        wanted = {c: v for c, v in self.roles().items() if v[0] != "ignore"}
        if not wanted:
            return "Give at least one new channel the role of dimension reduction or clustering."
        unnamed = [c for c, (_, name) in wanted.items() if not name]
        if unnamed:
            return f"Give a name to: {', '.join(unnamed)}."
        members: dict[str, list[str]] = {}
        for role, name in wanted.values():
            members.setdefault(name, []).append(role)
        for name, roles in members.items():
            if "dr" in roles and roles != ["dr", "dr"]:
                return f"The dimension reduction '{name}' needs exactly two channels with this name."
            if "dr" not in roles and len(roles) > 1:
                return f"Two clusterings have the name '{name}'."
        labels, labels_dir = self.labels_file.path(), self.labels_dir.path()
        if labels and labels_dir:
            return "Give a labels file or an Astrolabe folder, not both."
        if labels and not Path(labels).is_file():
            return "The cluster labels file is not found."
        if labels_dir and not Path(labels_dir).is_dir():
            return "The Astrolabe folder is not found."
        return None

    def collect_parameters(self) -> dict:
        def resolved(picker):
            return str(Path(picker.path()).resolve()) if picker.path() else ""

        dr, clusters = self.analysis()
        return {
            "export_dir": resolved(self.export_dir),
            "analyzed_file": resolved(self.analyzed),
            "labels_file": resolved(self.labels_file),
            "labels_dir": resolved(self.labels_dir),
            "file_no_channel": self.file_no.currentText(),
            "cell_no_channel": self.cell_no.currentText(),
            "dr": dr,
            "clusters": clusters,
            "display_dr": self.show_dr.currentText(),
            "display_cluster": self.show_cluster.currentText(),
            # preferences, not restored by Re-run: the current ones are used
            "mfi_color_scale": self.preference("mfi_color_scale"),
            "mfi_color_scaling": self.preference("mfi_color_scaling"),
        }

    def apply_parameters(self, p: dict) -> list[str]:
        warns = []
        for picker, key, what, exists in (
                (self.export_dir, "export_dir", "Export folder", Path.is_dir),
                (self.analyzed, "analyzed_file", "Analyzed FCS file", Path.is_file),
                (self.labels_file, "labels_file", "Cluster labels file", Path.is_file),
                (self.labels_dir, "labels_dir", "Astrolabe folder", Path.is_dir)):
            value = p.get(key) or ""
            picker.edit.setText(value)
            if value and not exists(Path(value)):
                warns.append(f"{what} not found: {value}")
        for combo, key in ((self.file_no, "file_no_channel"), (self.cell_no, "cell_no_channel")):
            value = p.get(key)
            if value and combo.findText(value) >= 0:
                combo.setCurrentIndex(combo.findText(value))
            elif value and self._channels:
                warns.append(f"Channel not in the analyzed file: {value}")
        if "dr" in p or "clusters" in p:
            for channel in self.new_channels():
                self.set_role(channel, "ignore", channel)
            wanted = [(c, "dr", d.get("name", "")) for d in p.get("dr") or [] for c in (d.get("x"), d.get("y"))]
            wanted += [(d.get("channel"), "cluster", d.get("name", "")) for d in p.get("clusters") or []]
            for channel, role, name in wanted:
                if not self.set_role(channel, role, name):
                    warns.append(f"Channel not among the new channels: {channel}")
        for combo, key in ((self.show_dr, "display_dr"), (self.show_cluster, "display_cluster")):
            index = combo.findText(p.get(key) or "")
            if index >= 0:
                combo.setCurrentIndex(index)
        return warns
