"""GUI of the 'Validate flowBunch design' tool."""
from __future__ import annotations

import re
from pathlib import Path

from PySide6.QtCore import QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QDoubleSpinBox, QHBoxLayout, QInputDialog, QLabel, QMessageBox, QPushButton,
    QSpinBox, QVBoxLayout, QWidget,
)

from cytoflowgui.api import DraftError, Drafts, ToolPlugin

# the files of a flowBunch folder: <name>-flowBunch.rds, or the .RData of older versions
SNAPSHOT = re.compile(r"^(?P<name>.+)-(flowBunch\.rds|fcsBunch\.RData)$")
NO_DRAFT = "(none: use the flowBunch metadata)"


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
        f.addRow("Drafted metadata:", self._build_draft_row())
        f.addRow("Edited metadata:", self.meta_file)
        f.addRow("Required (errors):", self.require_batch)
        f.addRow("", self.require_condition)
        f.addRow("", self.require_ref_file)
        f.addRow("", self.require_ref_batch)
        f.addRow("Min. files per batch / condition:", self.min_files)
        f.addRow("Max. files ratio between conditions:", self.group_ratio)
        f.addRow("Min. files per group (batch × condition):", self.min_group)
        f.addRow("Max. cells ratio:", self.count_ratio)

        self._auto_label = ""                    # the step label proposed from the draft name
        self.flowbunch_dir.edit.textChanged.connect(lambda _: self._refresh_drafts())
        self.meta_file.edit.textChanged.connect(lambda _: self._sync_draft_choice())
        self._refresh_drafts()

    # ---- drafts: a copy of the metadata to edit, kept outside the steps
    def _build_draft_row(self) -> QWidget:
        self.draft_combo = QComboBox()
        self.draft_combo.setToolTip("Copies of <name>-meta.xlsx that you edit, kept in the workspace "
                                    "(not in a step)")
        self.new_btn = QPushButton("New draft…")
        self.new_btn.setToolTip("Copy <name>-meta.xlsx of the flowBunch and open the copy in Excel")
        self.open_btn = QPushButton("Open")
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
        in_use = Path(self.meta_file.path()) if self.meta_file.path() else None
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

    def _sync_draft_choice(self) -> None:
        """The metadata field was changed by hand: the draft in the list follows."""
        d, text = self._current_draft(), self.meta_file.path()
        if d is not None and (not text or Path(text) != d.path):
            self._refresh_drafts()
        elif d is None and text:
            self._refresh_drafts()
        else:
            self._update_draft_buttons(self._source())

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
        self.new_btn.setToolTip(tip or "Copy <name>-meta.xlsx of the flowBunch and open the copy in Excel")
        note = ""
        if d is not None and self.drafts and self.drafts.source_changed(d):
            note = "The original metadata file changed since this draft was copied."
        self.draft_note.setText(note)

    def _draft_chosen(self) -> None:
        d = self._current_draft()
        if d is not None:
            self.meta_file.set_path(d.path)
            if not self.label_edit.text().strip() or self.label_edit.text() == self._auto_label:
                self._auto_label = f"validate_{d.name}"
                self.label_edit.setText(self._auto_label)
        self._update_draft_buttons(self._source())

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
            self._warn("New draft", err)
            return
        ref = self.flowbunch_dir.ref()
        try:
            draft = drafts.create(key, name, meta, ref.step if ref else "")
        except DraftError as e:
            self._warn("New draft", str(e))
            return
        self._refresh_drafts(select=draft.name)
        self._draft_chosen()
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(draft.path)))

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
            self._warn("Restart the draft", str(e))
            return
        self._refresh_drafts(select=d.name)
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(d.path)))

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
            self._warn("Delete the draft", str(e))
            return
        if self.meta_file.path() and Path(self.meta_file.path()) == d.path:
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
        meta = self.meta_file.path()
        if meta:
            p = Path(meta)
            if not p.is_file():
                return "The edited metadata file does not exist."
            if p.suffix.lower() != ".xlsx":
                return "The edited metadata file must be an Excel file (.xlsx)."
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
        meta = p.get("meta_file") or ""
        self.meta_file.edit.setText(meta)
        if meta and not Path(meta).is_file():
            warns.append(f"Edited metadata file not found: {meta}")
        self._refresh_drafts(select=p.get("draft") or "")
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
