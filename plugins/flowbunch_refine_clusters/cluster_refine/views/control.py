"""Control panel: clustering, selection, markers in use, Apply / Cancel, and where the panel is docked."""
from __future__ import annotations

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtWidgets import (QComboBox, QGroupBox, QHBoxLayout, QLabel, QListWidget, QListWidgetItem, QMenu,
                               QPushButton, QToolButton, QVBoxLayout, QWidget)

from ..model.session import CLUSTERING, MARKERS, SELECTION, Session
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
        self.clustering.currentTextChanged.connect(self._clustering_chosen)
        bl.addWidget(self.clustering)
        lay.addWidget(box)

        box = QGroupBox("Selection")
        bl = QVBoxLayout(box)
        self.selection = QLabel()
        self.selection.setWordWrap(True)
        bl.addWidget(self.selection)
        clear = QPushButton("Clear selection")
        clear.clicked.connect(session.clear_selection)
        bl.addWidget(clear)
        lay.addWidget(box)

        box = QGroupBox("Markers")
        box.setToolTip("Markers shown by the heatmaps (and later the other cluster views)")
        bl = QVBoxLayout(box)
        self.markers = QListWidget()
        for name in session.inputs.names:
            item = QListWidgetItem(name)
            item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            item.setCheckState(Qt.CheckState.Checked)
            self.markers.addItem(item)
        self.markers_timer = QTimer(self, singleShot=True, interval=150)
        self.markers_timer.timeout.connect(self._markers_chosen)
        self.markers.itemChanged.connect(lambda item: self.markers_timer.start())
        bl.addWidget(self.markers, 1)
        row = QHBoxLayout()
        for text, state in (("All", Qt.CheckState.Checked), ("None", Qt.CheckState.Unchecked)):
            b = QPushButton(text)
            b.clicked.connect(lambda checked=False, st=state: self.check_all(st))
            row.addWidget(b)
        bl.addLayout(row)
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
        for i in range(self.markers.count()):
            self.markers.item(i).setCheckState(state)

    def _markers_chosen(self) -> None:
        on = [i for i in range(self.markers.count())
              if self.markers.item(i).checkState() == Qt.CheckState.Checked]
        if on != self.s.markers_on:
            self.s.set_markers(on)

    def _clustering_chosen(self, name: str) -> None:
        if name and name != self.s.clustering.name:
            self.s.set_clustering(name)

    def on_change(self, what: str) -> None:
        if what in (SELECTION, CLUSTERING):
            s = self.s
            self.mode.setText("<b>Mode: clusters</b>")
            if s.clusters:
                n = int(s.counts[[c for c in s.clusters if c < len(s.counts)]].sum())
                names = ", ".join(str(c) for c in sorted(s.clusters))
                self.selection.setText(f"{len(s.clusters)} clusters ({n:,} cells): {names}")
            else:
                self.selection.setText("No cluster selected")
        if what == CLUSTERING and self.clustering.currentText() != self.s.clustering.name:
            self.clustering.setCurrentText(self.s.clustering.name)
        if what == MARKERS:
            self.markers.blockSignals(True)
            for i in range(self.markers.count()):
                self.markers.item(i).setCheckState(
                    Qt.CheckState.Checked if i in self.s.markers_on else Qt.CheckState.Unchecked)
            self.markers.blockSignals(False)
