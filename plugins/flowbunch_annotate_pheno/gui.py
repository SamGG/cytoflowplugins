"""GUI of the 'Annotate flowBunch pheno (files)' tool.

The form edits a draft of <name>-meta.xlsx (a copy kept in the workspace, never a step): it adds a column to
the pheno sheet from the file names, with a preview, or removes columns. The step then applies the draft to the
flowBunch and writes a new one. Nothing is changed in the original."""
from __future__ import annotations

import re
from pathlib import Path

from PySide6.QtCore import QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QGroupBox, QHBoxLayout, QHeaderView, QInputDialog, QLabel, QLineEdit, QMessageBox, QPushButton,
    QSpinBox, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget,
)

from cytoflowgui.api import DraftError, Drafts, ToolPlugin
from cytoflowgui.services import metatable
from cytoflowgui.widgets import ColumnSelector

# the files of a flowBunch folder: <name>-flowBunch.rds, or the .RData of older versions
SNAPSHOT = re.compile(r"^(?P<name>.+)-(flowBunch\.rds|fcsBunch\.RData)$")
NO_DRAFT = "(none)"
# The rules of cytoElements::fb_meta_restore(), applied by the script.
# Never removed, and not listed among the columns to remove: what identifies the files and their events.
KEPT = ("file_name", "sample_id", "file_no", "TOT", "acq_datetime", "acq_date")
# Never replaced: those above, and the other columns that come from the FCS files (these can be removed).
PROTECTED = KEPT + ("PAR", "DATE", "BTIM", "ETIM")
PREVIEW_ROWS = 200


def flowbunch_names(folder: Path) -> list[str]:
    """Names of the flowBunches saved in a folder (temporary and Excel lock files are ignored)."""
    names = set()
    for f in folder.iterdir():
        m = SNAPSHOT.match(f.name)
        if m and f.is_file() and not f.name.startswith(("~$", ".")):
            names.add(m.group("name"))
    return sorted(names)


def excel_lock(path: Path) -> Path:
    """The lock file Excel leaves next to a workbook that is open."""
    return path.with_name("~$" + path.name)


# ---------------------------------------------------------------- the pattern (no widget)
def strip_folders(text: str) -> str:
    """The last part of a path written with / or \\."""
    return re.split(r"[\\/]", text)[-1]



def check_pattern(pattern: str, group: int) -> str | None:
    """A message when the pattern or the group number cannot be used, else None."""
    if not pattern:
        return "Enter a pattern."
    try:
        rx = re.compile(pattern)
    except re.error as e:
        return f"Not a valid pattern: {e}"
    if group > rx.groups:
        return f"The pattern has {rx.groups} group(s): the group {group} does not exist."
    return None


def extract_values(texts: list[str], pattern: str, group: int = 0, basename: bool = True,
                   prefix: str = "", suffix: str = "") -> list[str | None]:
    """The part of each text found by the pattern: the whole match (group 0) or a group between parentheses,
    between `prefix` and `suffix`. None when the pattern is not found, or when the group did not take part in
    the match: nothing is added to those. With `basename`, the folders of a path are ignored. Raises re.error
    and IndexError (see `check_pattern`)."""
    rx = re.compile(pattern)
    out: list[str | None] = []
    for t in texts:
        m = rx.search(strip_folders(t) if basename else t)
        found = m.group(group) if m else None
        out.append(None if found is None else prefix + found + suffix)
    return out


def check_name(name: str, table, overwrite: bool) -> str | None:
    """A message when `name` cannot be the new column, else None."""
    if not name:
        return "Enter the name of the new column."
    if name.lower() in {p.lower() for p in PROTECTED}:
        return f"'{name}' is needed by the flowBunch and cannot be replaced."
    if table is not None and table.find_column(name) and not overwrite:
        return f"The draft already has a column '{table.find_column(name)}': tick Replace to overwrite it."
    return None


class FlowBunchAnnotatePhenoTool(ToolPlugin):
    def build_ui(self):
        self.intro.setText(
            "Add a column to the metadata of a flowBunch from the file names, or remove columns, in a draft of the\n"
            "metadata. Then run: the step applies the draft and writes a new flowBunch.")

        self.flowbunch_dir = self.input_picker("flowbunch_dir")          # a folder, see [[inputs]]
        self.flowbunch_dir.edit.setPlaceholderText("folder holding <name>-flowBunch.rds")
        self.meta_file = self.input_picker("meta_file", "Excel files (*.xlsx);;All files (*)")
        self.meta_file.edit.setPlaceholderText("a draft (above), or your own edited copy of <name>-meta.xlsx")
        self.table = None                                                 # the pheno sheet of the draft
        self._values: list[str | None] | None = None                      # what the preview would add

        f = self.form
        f.addRow("flowBunch folder:", self.flowbunch_dir)
        f.addRow("Draft:", self._build_draft_row())
        f.addRow("Metadata file:", self.meta_file)
        f.addRow(self._build_add_box())
        f.addRow(self._build_remove_box())

        self._auto_label = ""                    # the step label proposed from the draft name
        self.flowbunch_dir.edit.textChanged.connect(lambda _: self._refresh_drafts())
        self.meta_file.edit.textChanged.connect(lambda _: self._sync_draft_choice())
        self._refresh_drafts()

    # ---- add a column from the file names
    def _build_add_box(self) -> QGroupBox:
        box = QGroupBox("Add a column")
        self.source_combo = QComboBox()
        self.source_combo.setToolTip("The column the pattern is applied to")
        self.basename = QCheckBox("Ignore the folders")
        self.basename.setChecked(True)
        self.basename.setToolTip("Apply the pattern to the name of the file, without its folders")
        self.pattern = QLineEdit()
        self.pattern.setPlaceholderText(r"e.g. batch\d+   or   (B\d+)_")
        self.pattern.setToolTip("A regular expression (Python syntax). The first place where it is found is used.")
        self.prefix = QLineEdit()
        self.prefix.setPlaceholderText("e.g. B")
        self.prefix.setToolTip("Text put before what the pattern found (nothing is added where it found nothing)")
        self.suffix = QLineEdit()
        self.suffix.setPlaceholderText("e.g. _run")
        self.suffix.setToolTip("Text put after what the pattern found (nothing is added where it found nothing)")
        self.group = QSpinBox()
        self.group.setRange(0, 20)
        self.group.setToolTip("0: the whole match. 1, 2...: the part between the first, second... parentheses.")
        self.new_name = QLineEdit("batch")
        self.replace = QCheckBox("Replace")
        self.replace.setToolTip("Replace the values if the draft already has a column of this name")
        self.preview = QTableWidget(0, 2)
        self.preview.setHorizontalHeaderLabels(["Text", "Value"])
        self.preview.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)   # same width
        self.preview.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.preview.setMinimumHeight(self.preview.fontMetrics().height() * 7 + 30)
        self.match_note = QLabel()
        self.add_btn = QPushButton("Add to the draft")
        self.add_btn.setToolTip("Write the column into the draft. Restart the draft to go back to the original.")

        grid = QVBoxLayout(box)
        for text, *widgets in (("Apply to:", self.source_combo, self.basename),
                               ("Pattern:", self.pattern, QLabel("Group:"), self.group),
                               ("Prefix:", self.prefix, QLabel("Suffix:"), self.suffix),
                               ("New column:", self.new_name, self.replace)):
            row = QHBoxLayout()
            label = QLabel(text)
            label.setMinimumWidth(80)
            row.addWidget(label)
            for w in widgets:
                row.addWidget(w, 1 if w in (self.pattern, self.new_name, self.source_combo, self.prefix, self.suffix) else 0)
            grid.addLayout(row)
        grid.addWidget(self.preview)
        bottom = QHBoxLayout()
        bottom.addWidget(self.match_note, 1)
        bottom.addWidget(self.add_btn)
        grid.addLayout(bottom)

        for w in (self.pattern, self.new_name, self.prefix, self.suffix):
            w.textChanged.connect(lambda _: self._refresh_preview())
        for w in (self.group,):
            w.valueChanged.connect(lambda _: self._refresh_preview())
        for w in (self.basename, self.replace):
            w.toggled.connect(lambda _: self._refresh_preview())
        self.source_combo.currentIndexChanged.connect(lambda _: self._refresh_preview())
        self.add_btn.clicked.connect(self.add_column)
        return box

    # ---- remove columns
    def _build_remove_box(self) -> QGroupBox:
        box = QGroupBox("Remove columns")
        self.columns = ColumnSelector(multi=True, protected=KEPT, rows=5)
        self.remove_btn = QPushButton("Remove")
        self.remove_btn.setToolTip("Remove the selected columns from the draft. "
                                   "The columns the flowBunch needs (file_name, sample_id, file_no, TOT, acquisition date) are not listed.")
        self.remove_btn.setFixedWidth(self.add_btn.sizeHint().width())      # as small as "Add to the draft"
        self.columns.add_button(self.remove_btn)                    # on the line that counts the selected columns
        lay = QVBoxLayout(box)
        lay.addWidget(self.columns)
        self.columns.changed.connect(self._update_buttons)
        self.remove_btn.clicked.connect(self.remove_columns)
        return box

    # ---- the table of the draft
    def _meta_path(self) -> Path | None:
        text = self.meta_file.path()
        return Path(text) if text else None

    def _reload_table(self) -> None:
        """Read the pheno sheet of the metadata file again: after a change of the file or an edit."""
        path, error = self._meta_path(), ""
        self.table = None
        if path is not None and path.suffix.lower() == ".xlsx":
            try:
                self.table = metatable.read_table(path, "pheno")
            except metatable.MetaError as e:
                error = str(e)
        current = self.source_combo.currentText()
        self.source_combo.blockSignals(True)
        self.source_combo.clear()
        if self.table is not None:
            self.source_combo.addItems(self.table.columns)
            wanted = current if current in self.table.columns else "file_name"
            self.source_combo.setCurrentText(wanted)
        self.source_combo.blockSignals(False)
        self.columns.set_table(self.table)
        self.match_note.setText(error)
        self._refresh_preview()

    def _refresh_preview(self) -> None:
        self.preview.setRowCount(0)
        self._values = None
        problem = self._problem()
        if self.table is None or not self.source_combo.currentText():
            self.match_note.setText(self.match_note.text() if self.table is None and self.match_note.text()
                                    else "Select a draft or a metadata file.")
            return self._update_buttons()
        texts = self.table.texts(self.source_combo.currentText())
        if self.basename.isChecked():                       # the folders are not shown, nor searched
            texts = [strip_folders(t) for t in texts]
        pattern_problem = check_pattern(self.pattern.text(), self.group.value())
        # the texts are listed even without a usable pattern; the values stay empty
        values = [None] * len(texts) if pattern_problem else extract_values(
            texts, self.pattern.text(), self.group.value(), basename=False,
            prefix=self.prefix.text(), suffix=self.suffix.text())
        self._values = None if pattern_problem else values
        shown = list(zip(texts, values))[:PREVIEW_ROWS]
        self.preview.setRowCount(len(shown))
        for i, (text, value) in enumerate(shown):
            self.preview.setItem(i, 0, QTableWidgetItem(text))
            self.preview.setItem(i, 1, QTableWidgetItem("" if value is None else value))
        hits = sum(v is not None for v in values)
        more = f" (first {PREVIEW_ROWS} shown)" if len(values) > PREVIEW_ROWS else ""
        self.match_note.setText(problem or f"{hits} of {len(values)} file(s) match{more}")
        self._update_buttons()

    def _problem(self) -> str | None:
        """Why the column cannot be added now, else None."""
        return (check_pattern(self.pattern.text(), self.group.value())
                or check_name(self.new_name.text().strip(), self.table, self.replace.isChecked()))

    def _update_buttons(self) -> None:
        ws = self.ctx.workspace if self.ctx else None
        draft = self._current_draft()
        # a file typed by hand is edited too, but only a draft is protected by "Restart"
        editable = self.table is not None and draft is not None and bool(ws) and not ws.read_only
        hits = sum(v is not None for v in (self._values or []))
        self.add_btn.setEnabled(editable and self._problem() is None and hits > 0)
        self.remove_btn.setEnabled(editable and bool(self.columns.selected()))
        tip = "" if editable else "Select or create a draft first: columns are only added to a draft."
        self.add_btn.setToolTip(tip or "Write the column into the draft. Restart the draft to go back to the original.")

    def _excel_open(self, path: Path) -> bool:
        return excel_lock(path).exists() and QMessageBox.question(
            self, "File open in Excel",
            f"{path.name} seems to be open in Excel: it cannot be changed from here and your unsaved changes "
            "would be lost.\n\nTry anyway?") != QMessageBox.StandardButton.Yes

    def add_column(self) -> None:
        draft = self._current_draft()
        if draft is None or self.table is None or self._values is None or self._problem():
            return
        if self._excel_open(draft.path):
            return
        name, values = self.new_name.text().strip(), self._values
        missing = sum(v is None for v in values)
        if missing and QMessageBox.question(
                self, "Add the column",
                f"{missing} of {len(values)} file(s) do not match: their cell stays empty.\n\n"
                f"Add the column '{name}' to the draft '{draft.name}'?") != QMessageBox.StandardButton.Yes:
            return
        try:
            metatable.add_column(draft.path, "pheno", name, values, overwrite=self.replace.isChecked())
        except metatable.MetaError as e:
            QMessageBox.warning(self, "Add the column", str(e))
            return
        self._reload_table()
        self.match_note.setText(f"Column '{name}' added to the draft '{draft.name}'.")

    def remove_columns(self) -> None:
        draft, names = self._current_draft(), self.columns.selected()
        if draft is None or not names or self._excel_open(draft.path):
            return
        if QMessageBox.question(
                self, "Remove columns",
                f"Remove {', '.join(names)} from the draft '{draft.name}'?\n"
                "Restart the draft to get the original back.") != QMessageBox.StandardButton.Yes:
            return
        try:
            for n in names:
                metatable.drop_column(draft.path, "pheno", n, protected=KEPT)
        except metatable.MetaError as e:
            QMessageBox.warning(self, "Remove columns", str(e))
        self._reload_table()

    # ---- drafts: a copy of the metadata to edit, kept outside the steps
    def _build_draft_row(self) -> QWidget:
        self.draft_combo = QComboBox()
        self.draft_combo.setToolTip("Copies of <name>-meta.xlsx that this tool edits, kept in the workspace "
                                    "(not in a step)")
        self.new_btn = QPushButton("New draft…")
        self.new_btn.setToolTip("Copy <name>-meta.xlsx of the flowBunch")
        self.open_btn = QPushButton("Open")
        self.open_btn.setToolTip("Open the draft in Excel")
        self.restart_btn = QPushButton("Restart")
        self.restart_btn.setToolTip("Copy the original again (your edited copy is kept in a backup folder)")
        self.delete_btn = QPushButton("Delete")
        self.draft_note = QLabel()
        self.draft_note.setWordWrap(True)
        self.draft_note.setStyleSheet("color: gray")
        buttons = QHBoxLayout()
        buttons.setContentsMargins(0, 0, 0, 0)
        for w in (self.draft_combo, self.new_btn, self.open_btn, self.restart_btn, self.delete_btn):
            buttons.addWidget(w)
        buttons.setStretch(0, 1)
        outer = QVBoxLayout()
        outer.setContentsMargins(0, 0, 0, 0)
        outer.addLayout(buttons)
        outer.addWidget(self.draft_note)
        row = QWidget()
        row.setLayout(outer)
        self.draft_combo.activated.connect(lambda _: self._draft_chosen())
        self.new_btn.clicked.connect(self.new_draft)
        self.open_btn.clicked.connect(self.open_draft)
        self.restart_btn.clicked.connect(self.restart_draft)
        self.delete_btn.clicked.connect(self.delete_draft)
        return row

    def _source(self) -> tuple[str, Path] | None:
        """(draft key, the metadata file of the flowBunch) for the selected folder, else None."""
        folder = self.flowbunch_dir.path()
        if not folder or not Path(folder).is_dir():
            return None
        names = flowbunch_names(Path(folder))
        if len(names) != 1:
            return None
        meta = Path(folder) / f"{names[0]}-meta.xlsx"
        ref = self.flowbunch_dir.ref()
        key = Drafts.source_key(ref.step if ref else "", folder)
        return (key, meta) if meta.is_file() else None

    def _current_draft(self):
        return self.draft_combo.currentData()

    def _refresh_drafts(self, select: str = "") -> None:
        """List the drafts of the selected flowBunch; select `select`, else the one in use."""
        drafts, source = self.drafts, self._source()
        found = drafts.list(source[0]) if drafts and source else []
        in_use = self._meta_path()
        self.draft_combo.blockSignals(True)
        self.draft_combo.clear()
        self.draft_combo.addItem(NO_DRAFT, None)
        for d in found:
            self.draft_combo.addItem(d.name, d)
        index = 0
        for i, d in enumerate(found, start=1):
            if d.name == select or (not select and in_use and d.path == in_use):
                index = i
        self.draft_combo.setCurrentIndex(index)
        self.draft_combo.blockSignals(False)
        self._update_draft_buttons(source)
        self._reload_table()

    def _sync_draft_choice(self) -> None:
        """The metadata field was changed by hand: the draft in the list follows."""
        d, text = self._current_draft(), self.meta_file.path()
        if d is not None and (not text or Path(text) != d.path):
            self._refresh_drafts()
        elif d is None and text:
            self._refresh_drafts()
        else:
            self._update_draft_buttons(self._source())
            self._reload_table()

    def _update_draft_buttons(self, source) -> None:
        ws = self.ctx.workspace if self.ctx else None
        can_write = bool(ws) and not ws.read_only
        d = self._current_draft()
        self.new_btn.setEnabled(can_write and source is not None)
        self.open_btn.setEnabled(d is not None)
        for b in (self.restart_btn, self.delete_btn):
            b.setEnabled(can_write and d is not None)
        if not ws:
            tip = "Open a workspace first"
        elif ws.read_only:
            tip = "This workspace is open read-only"
        elif source is None:
            tip = "Select a flowBunch folder first"
        else:
            tip = ""
        self.new_btn.setToolTip(tip or "Copy <name>-meta.xlsx of the flowBunch")
        note = ""
        if d is not None and self.drafts and self.drafts.source_changed(d):
            note = "The original metadata file changed since this draft was copied."
        self.draft_note.setText(note)

    def _draft_chosen(self) -> None:
        d = self._current_draft()
        if d is not None:
            self.meta_file.set_path(d.path)
            if not self.label_edit.text().strip() or self.label_edit.text() == self._auto_label:
                self._auto_label = f"annotate_{d.name}"
                self.label_edit.setText(self._auto_label)
        self._update_draft_buttons(self._source())
        self._reload_table()

    def new_draft(self) -> None:
        source, drafts = self._source(), self.drafts
        if not drafts or source is None:
            return
        key, meta = source
        name, ok = QInputDialog.getText(self, "New draft", "Name of the draft:", text=drafts.next_name(key))
        name = name.strip()
        if not ok or not name:
            return
        if (err := Drafts.check_name(name)):
            QMessageBox.warning(self, "New draft", err)
            return
        ref = self.flowbunch_dir.ref()
        try:
            draft = drafts.create(key, name, meta, ref.step if ref else "")
        except DraftError as e:
            QMessageBox.warning(self, "New draft", str(e))
            return
        self._refresh_drafts(select=draft.name)
        self._draft_chosen()

    def open_draft(self) -> None:
        d = self._current_draft()
        if d is not None:
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(d.path)))

    def restart_draft(self) -> None:
        d, drafts = self._current_draft(), self.drafts
        if d is None or not drafts:
            return
        if QMessageBox.question(
                self, "Restart the draft",
                f"Copy the original metadata again into '{d.name}'?\n"
                "Your edited copy is kept in the backup folder of the draft.") != QMessageBox.StandardButton.Yes:
            return
        try:
            d = drafts.restart(d)
        except DraftError as e:
            QMessageBox.warning(self, "Restart the draft", str(e))
            return
        self._refresh_drafts(select=d.name)

    def delete_draft(self) -> None:
        d, drafts = self._current_draft(), self.drafts
        if d is None or not drafts:
            return
        used = drafts.users(d, self.ctx.registry) if self.ctx and self.ctx.registry else []
        text = f"Delete the draft '{d.name}' and the copy of the metadata it holds?"
        if used:
            text += f"\n\nSteps that used it: {', '.join(used)}. Their Re-run will not find the file."
        if QMessageBox.question(self, "Delete the draft", text) != QMessageBox.StandardButton.Yes:
            return
        try:
            drafts.delete(d)
        except DraftError as e:
            QMessageBox.warning(self, "Delete the draft", str(e))
            return
        if self._meta_path() == d.path:
            self.meta_file.edit.clear()
        self._refresh_drafts()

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
        p = self._meta_path()
        if p is None:
            return "Select or create a draft of the metadata, and annotate it."
        if not p.is_file():
            return "The metadata file does not exist."
        if p.suffix.lower() != ".xlsx":
            return "The metadata file must be an Excel file (.xlsx)."
        if excel_lock(p).exists() and QMessageBox.question(
                self, "File open in Excel",
                f"{p.name} seems to be open in Excel: changes that are not saved are not read.\n\n"
                "Run anyway?") != QMessageBox.StandardButton.Yes:
            return "Save and close the metadata file in Excel, then run again."
        return None

    def collect_parameters(self) -> dict:
        meta = self.meta_file.path()
        d = self._current_draft()
        return {
            "flowbunch_dir": str(Path(self.flowbunch_dir.path()).resolve()),
            "meta_file": str(Path(meta).resolve()) if meta else None,
            "draft": d.name if d is not None and meta and Path(meta) == d.path else None,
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
            warns.append(f"Metadata file not found: {meta}")
        self._refresh_drafts(select=p.get("draft") or "")
        return warns
