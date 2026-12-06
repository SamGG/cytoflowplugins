"""Control panel: clustering, selection, markers in use, Apply / Cancel, and where the panel is docked."""
from __future__ import annotations

import re

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtWidgets import (QAbstractItemView, QApplication, QComboBox, QDoubleSpinBox, QGridLayout, QGroupBox, QHBoxLayout, QLabel,
                               QListWidget, QListWidgetItem, QMenu, QMessageBox, QPushButton, QToolButton,
                               QVBoxLayout, QWidget)

from ..model.compare import SPREADS
from ..model.session import CLUSTERING, MARKERS, SELECTION, UNDO_LIMIT, Session
from .common import Hub

LEFT, RIGHT = Qt.DockWidgetArea.LeftDockWidgetArea, Qt.DockWidgetArea.RightDockWidgetArea


class ControlPanel(QWidget):
    dock_side = Signal(Qt.DockWidgetArea)
    apply = Signal()
    cancel = Signal()

    def __init__(self, session: Session, hub: Hub):
        super().__init__()
        self.s = session
        lay = QVBoxLayout(self)

        top = QHBoxLayout()
        self.mode = QLabel()
        top.addWidget(self.mode, 1)
        self.position = QToolButton()
        self.position.setText("Panel")
        self.position.setToolTip("Where this panel is docked")
        self.position.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        menu = QMenu(self.position)
        self.dock_left = menu.addAction("Dock on the left", lambda: self.dock_side.emit(LEFT))
        self.dock_right = menu.addAction("Dock on the right", lambda: self.dock_side.emit(RIGHT))
        self.position.setMenu(menu)
        top.addWidget(self.position)
        lay.addLayout(top)

        box = QGroupBox("Clustering")
        bl = QVBoxLayout(box)
        self.clustering = QComboBox()
        self.clustering.addItems([c.name for c in session.inputs.clusterings])
        self.clustering.setToolTip("The clustering copied for editing. Choosing another one drops the edits")
        self.clustering.currentTextChanged.connect(self._clustering_chosen)
        bl.addWidget(self.clustering)
        grid = QGridLayout()
        self.merge_button = QPushButton("Merge")
        self.merge_button.setToolTip("Merge the selected clusters into the one with the smallest number (Ctrl+M)")
        self.new_button = QPushButton("New cluster")
        self.new_button.setToolTip("Put the selected cells, or the cells of the selected clusters, into one new "
                                   "cluster (Ctrl+N)")
        self.unassign_button = QPushButton("Unassign")
        self.unassign_button.setToolTip("Mark the selected cells, or the cells of the selected clusters, "
                                        "unassigned (Del)")
        self.undo_button = QPushButton("Undo")
        self.undo_button.setToolTip(f"Undo the last edit (Ctrl+Z); the last {UNDO_LIMIT} edits can be undone")
        for i, (b, fn) in enumerate(((self.merge_button, self.merge), (self.new_button, self.new_cluster),
                                     (self.unassign_button, self.unassign), (self.undo_button, self.undo))):
            b.clicked.connect(fn)
            grid.addWidget(b, i // 2, i % 2)
        bl.addLayout(grid)
        self.history = QListWidget()
        self.history.setToolTip("The edits, in order")
        self.history.setMaximumHeight(90)
        self.history.setWordWrap(True)
        bl.addWidget(self.history)
        lay.addWidget(box)

        box = QGroupBox("Spread")
        box.setToolTip("Spread of a cluster on a marker, used by the comparison and the PCA. It is raised to the "
                       "floor at least; IQR_marker is the median of the spreads of the clusters")
        bl = QHBoxLayout(box)
        self.spread = QComboBox()
        self.spread.addItems(list(SPREADS))
        self.spread.setCurrentText(session.spread_name)
        self.spread.setToolTip("Quantiles whose distance is the spread")
        bl.addWidget(self.spread)
        bl.addWidget(QLabel("floor"))
        self.floor = QDoubleSpinBox()
        self.floor.setRange(0, 10)
        self.floor.setSingleStep(0.1)
        self.floor.setDecimals(2)
        self.floor.setValue(session.floor)
        self.floor.setToolTip("Smallest spread, on the transformed scale")
        bl.addWidget(self.floor)
        self.spread_timer = QTimer(self, singleShot=True, interval=300)
        self.spread_timer.timeout.connect(self._spread_chosen)
        self.spread.currentTextChanged.connect(lambda *a: self.spread_timer.start())
        self.floor.valueChanged.connect(lambda *a: self.spread_timer.start())
        lay.addWidget(box)

        box = QGroupBox("Selection")
        bl = QVBoxLayout(box)
        self.selection = QLabel()
        self.selection.setWordWrap(True)
        bl.addWidget(self.selection)
        row = QHBoxLayout()
        row.addWidget(QLabel("Gate:"))
        self.combine = QComboBox()
        for how, text in (("replace", "replace"), ("add", "add"), ("remove", "remove"),
                          ("intersect", "intersect")):
            self.combine.addItem(text, how)
        self.combine.setToolTip("How a new gate changes the selection: replace it, add its cells, remove its "
                                "cells, or keep only the cells in both (the cells of selected clusters count)")
        self.combine.currentIndexChanged.connect(lambda *a: session.set_combine(self.combine.currentData()))
        row.addWidget(self.combine, 1)
        bl.addLayout(row)
        clear = QPushButton("Clear selection")
        clear.clicked.connect(session.clear_selection)
        bl.addWidget(clear)
        lay.addWidget(box)

        box = QGroupBox("Markers")
        box.setToolTip("Markers of the heatmaps, the comparison and the PCA (unless it has its own)")
        bl = QVBoxLayout(box)
        self.markers = QListWidget()
        self.markers.setToolTip("Check the markers in use; drag a marker to change the order of the markers in "
                                "the views")
        self.markers.setDragDropMode(QAbstractItemView.DragDropMode.InternalMove)
        for j in session.marker_order:
            item = QListWidgetItem(session.inputs.names[j])
            item.setData(Qt.ItemDataRole.UserRole, j)
            item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            item.setCheckState(Qt.CheckState.Checked if j in session.markers_on else Qt.CheckState.Unchecked)
            self.markers.addItem(item)
        self.markers_timer = QTimer(self, singleShot=True, interval=150)
        self.markers_timer.timeout.connect(self._markers_chosen)
        self.markers.itemChanged.connect(lambda item: self.markers_timer.start())
        self.markers.model().rowsMoved.connect(lambda *a: self.markers_timer.start())
        bl.addWidget(self.markers, 1)
        row = QGridLayout()
        for i, (text, tip, fn) in enumerate((
                ("All", "Use every marker", lambda: self.check_all(Qt.CheckState.Checked)),
                ("None", "Use no marker", lambda: self.check_all(Qt.CheckState.Unchecked)),
                ("Copy", "Copy the names of the markers in use, separated by tabs", self.copy_markers),
                ("Paste", "Use the markers named in the clipboard (separated by tabs or lines)",
                 self.paste_markers))):
            b = QPushButton(text)
            b.setToolTip(tip)
            b.clicked.connect(lambda checked=False, f=fn: f())
            row.addWidget(b, i // 2, i % 2)
        bl.addLayout(row)
        self.markers_note = QLabel()
        self.markers_note.setWordWrap(True)
        self.markers_note.setVisible(False)
        bl.addWidget(self.markers_note)
        lay.addWidget(box, 1)

        row = QHBoxLayout()
        self.apply_button = QPushButton("Apply")
        self.apply_button.setToolTip("Keep this clustering and close")
        self.apply_button.clicked.connect(self.apply)
        self.cancel_button = QPushButton("Cancel")
        self.cancel_button.setToolTip("Close without keeping anything")
        self.cancel_button.clicked.connect(self.cancel)
        row.addWidget(self.apply_button)
        row.addWidget(self.cancel_button)
        lay.addLayout(row)

        hub.changed.connect(self.on_change)
        self.on_change(SELECTION)

    def check_all(self, state: Qt.CheckState) -> None:
        self._note("")
        for i in range(self.markers.count()):
            self.markers.item(i).setCheckState(state)

    def checked_names(self) -> list[str]:
        return [self.markers.item(i).text() for i in range(self.markers.count())
                if self.markers.item(i).checkState() == Qt.CheckState.Checked]

    def copy_markers(self) -> None:
        names = self.checked_names()
        QApplication.clipboard().setText("\t".join(names))
        self._note(f"{len(names)} marker names copied")

    def paste_markers(self, text: str | None = None) -> None:
        """Check exactly the markers named in the text (the clipboard by default); unknown names are listed. A
        text without any known name changes nothing."""
        if text is None:
            text = QApplication.clipboard().text()
        names = [t.strip() for t in re.split(r"[\t\r\n]+", text or "") if t.strip()]
        known = {self.markers.item(i).text(): i for i in range(self.markers.count())}
        found = {known[n] for n in names if n in known}
        unknown = list(dict.fromkeys(n for n in names if n not in known))
        if not found:
            self._note("No marker name in the clipboard" if not names else
                       f"No known marker in the clipboard ({len(unknown)} unknown names)")
            return
        for i in range(self.markers.count()):
            self.markers.item(i).setCheckState(Qt.CheckState.Checked if i in found else Qt.CheckState.Unchecked)
        note = f"{len(found)} markers pasted"
        if unknown:
            shown = ", ".join(unknown[:5]) + (", ..." if len(unknown) > 5 else "")
            note += f"; unknown: {shown}"
        self._note(note)

    def _note(self, text: str) -> None:
        self.markers_note.setText(text)
        self.markers_note.setVisible(bool(text))

    def marker_of(self, row: int) -> int:
        return int(self.markers.item(row).data(Qt.ItemDataRole.UserRole))

    def _markers_chosen(self) -> None:
        order = [self.marker_of(i) for i in range(self.markers.count())]
        on = [self.marker_of(i) for i in range(self.markers.count())
              if self.markers.item(i).checkState() == Qt.CheckState.Checked]
        if order != self.s.marker_order:
            self.s.marker_order = order        # one notification for both
        if on != self.s.markers_on:
            self.s.set_markers(on)

    def _show_markers(self) -> None:
        """The list in the order of the session, its markers in use checked."""
        s = self.s
        self.markers.blockSignals(True)
        if [self.marker_of(i) for i in range(self.markers.count())] != s.marker_order:
            states = {self.marker_of(i): self.markers.item(i).flags() for i in range(self.markers.count())}
            self.markers.clear()
            for j in s.marker_order:
                item = QListWidgetItem(s.inputs.names[j])
                item.setData(Qt.ItemDataRole.UserRole, j)
                item.setFlags(states[j])
                self.markers.addItem(item)
        for i in range(self.markers.count()):
            self.markers.item(i).setCheckState(
                Qt.CheckState.Checked if self.marker_of(i) in s.markers_on else Qt.CheckState.Unchecked)
        self.markers.blockSignals(False)

    def _spread_chosen(self) -> None:
        self.s.set_spread(self.spread.currentText(), round(self.floor.value(), 2))

    def _clustering_chosen(self, name: str) -> None:
        if not name or name == self.s.clustering.name:
            return
        if self.s.edited and not self.confirm(
                f"Copy {name} instead of {self.s.clustering.name}? The {len(self.s.history)} edits are dropped."):
            self.clustering.blockSignals(True)
            self.clustering.setCurrentText(self.s.clustering.name)
            self.clustering.blockSignals(False)
            return
        self.s.set_clustering(name)

    def confirm(self, text: str) -> bool:
        """Asks the user; tests replace it."""
        answer = QMessageBox.question(self, "Refine clusters", text)
        return answer == QMessageBox.StandardButton.Yes

    # ---- edits (the buttons, and the Edit menu of the window)
    def merge(self) -> None:
        if self.s.can_merge():
            self.s.merge()

    def new_cluster(self) -> None:
        if self.s.can_change_cells():
            self.s.new_cluster()

    def unassign(self) -> None:
        if self.s.can_change_cells():
            self.s.unassign()

    def undo(self) -> None:
        if self.s.can_undo():
            self.s.undo()

    def edits_state(self) -> None:
        s = self.s
        self.merge_button.setEnabled(s.can_merge())
        self.new_button.setEnabled(s.can_change_cells())
        self.unassign_button.setEnabled(s.can_change_cells())
        self.undo_button.setEnabled(s.can_undo())
        if self.history.count() != len(s.history) or (
                s.history and self.history.item(self.history.count() - 1).text() != s.history[-1]):
            self.history.clear()
            self.history.addItems(s.history)
            self.history.scrollToBottom()

    def on_change(self, what: str) -> None:
        if what in (SELECTION, CLUSTERING):
            self.edits_state()
            s = self.s
            self.mode.setText(f"<b>Mode: {s.mode}</b>")
            if s.mode == "cells":
                n = int(s.cell_mask.sum())
                touched = int((s.selected_counts()[1:] > 0).sum())
                self.selection.setText(f"{n:,} cells ({100 * n / max(s.inputs.n, 1):.1f}%), "
                                       f"in {touched} clusters")
            elif s.clusters:
                n = int(s.counts[[c for c in s.clusters if c < len(s.counts)]].sum())
                names = ", ".join(str(c) for c in sorted(s.clusters))
                self.selection.setText(f"{len(s.clusters)} clusters ({n:,} cells): {names}")
            else:
                self.selection.setText("No cluster selected")
        if what == CLUSTERING and self.clustering.currentText() != self.s.clustering.name:
            self.clustering.setCurrentText(self.s.clustering.name)
        if what == MARKERS:
            self._show_markers()
