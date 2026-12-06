"""PCA of the selected cells, or of the cells of the selected clusters (all the clusters when none is selected).

Following (default): refitted when the selection, the clustering, the spread or the markers change. Stopped: the
axes stay, and the cells selected since then are projected on them. Frozen by a gate: from the first vertex of a
gate drawn on the PCA and while that gate holds, the axes and the cells shown stay (only their colours follow the
selection); Following ends it, removes the polygon and keeps the selected cells. The PCA uses the markers of the
other views, or its own subset."""
from __future__ import annotations

import math

import numpy as np
import pyqtgraph as pg
from PySide6.QtCore import QPointF, Qt, QTimer, Signal
from PySide6.QtWidgets import (QCheckBox, QDialog, QDialogButtonBox, QLabel, QListWidget, QListWidgetItem,
                               QSizePolicy, QToolButton, QVBoxLayout)

from ..model.pca import Fit, balanced, cap_for, fit, project, top_markers
from ..model.raster import span
from ..model.session import CLUSTERING, MARKERS, SELECTION, SPREAD, Session
from .common import Hub
from .plot2d import CellPlot

PER_AXIS = 2                       # marker vectors per axis
VECTOR_SPAN = 0.4                  # the longest vector, as a fraction of the extent of the cells
VECTOR_COLOUR = (20, 20, 20)
SAME_TIP = 0.1                     # tips closer than this fraction of the longest vector share a label


def vectors(f: Fit, px: np.ndarray, py: np.ndarray, names: list[str]) -> list[tuple[str, float, float]]:
    """(label, x, y) of the arrows: the loadings of the top markers on the two axes, scaled so that the
    longest one spans VECTOR_SPAN of the extent of the cells (0.1-99.9 %). Arrows whose tips nearly meet
    share one label ("M06, M10", on the first; the others get "")."""
    top = top_markers(f, PER_AXIS)
    if not top or not len(px):
        return []
    load = f.loadings(len(names))[top]
    longest = float(np.hypot(load[:, 0], load[:, 1]).max()) or 1.0
    ext = [hi - lo for lo, hi in (span(px), span(py))]
    k = VECTOR_SPAN * float(min(ext) or 1.0) / longest
    out = [[names[j], float(a * k), float(b * k)] for j, (a, b) in zip(top, load)]
    near = SAME_TIP * longest * k
    for i in range(1, len(out)):
        for head in out[:i]:
            if head[0] and math.hypot(head[1] - out[i][1], head[2] - out[i][2]) < near:
                head[0] += ", " + out[i][0]
                out[i][0] = ""
                break
    return [tuple(v) for v in out]


class PcaView(CellPlot):
    TIP = CellPlot.TIP + " Axes fitted on a balanced sample, each marker divided by its IQR_marker."
    refitted = Signal()                       # new axes (self.fitted)

    def __init__(self, session: Session, hub: Hub, lut: np.ndarray):
        super().__init__(session, hub, lut)
        self.fitted = None                    # model.pca.Fit
        self.own_markers: list[int] | None = None
        self.frozen_gate = False
        self._follow_before = True
        self.follow = QToolButton()
        self.follow.setCheckable(True)
        self.follow.setChecked(True)
        self.follow.setToolTip("Following: the axes are fitted again when the selection changes. "
                               "Stopped: the axes stay")
        self.follow.toggled.connect(self._follow_toggled)
        self.bar.addWidget(self.follow)
        self.state = QLabel()
        self.state.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)   # never widens the dock
        self.bar.addWidget(self.state, 1)
        self.show_vectors = self.menu.addAction("Marker vectors")
        self.show_vectors.setCheckable(True)
        self.show_vectors.setChecked(True)
        self.show_vectors.setToolTip(f"The {PER_AXIS} markers that weigh most on each axis, as arrows")
        self.show_vectors.toggled.connect(lambda *a: self.draw_vectors())
        self.menu.addSeparator()
        self.markers_action = self.menu.addAction("Markers...", self.choose_markers)
        self.markers_action.setToolTip("Markers of the PCA: those of the other views, or a subset")
        self.add_options()
        self.vectors: list[tuple[str, float, float]] = []      # marker, tip x, tip y
        self.vector_items: list = []
        self.drawn_vectors: list[tuple[str, float, float]] = []   # what vector_items show
        self.vb.sigRangeChanged.connect(lambda *a: self.orient_vectors())
        self.vb.sigResized.connect(lambda *a: self.orient_vectors())
        self.timer = QTimer(self, singleShot=True, interval=30)    # after the other views are repainted
        self.timer.timeout.connect(self.update_pca)
        hub.changed.connect(self.on_change)
        self._follow_toggled(True)

    @property
    def following(self) -> bool:
        return self.follow.isChecked()

    def markers(self) -> list[int]:
        return self.s.markers_on if self.own_markers is None else self.own_markers

    def set_markers(self, markers: list[int] | None) -> None:
        """None: the markers of the other views."""
        self.own_markers = None if markers is None else sorted({int(i) for i in markers})
        self.update_pca(refit=True)

    def _follow_toggled(self, on: bool) -> None:
        if on and self.frozen_gate:            # leaving a gate: the polygon goes, the selected cells stay
            self.frozen_gate = False
            self.drop_gate()
        self.follow.setText("Following" if on else "Stopped")
        if on:
            self.update_pca(refit=True)
        else:
            self._show_state()

    # frozen by a gate: from its first vertex, while the gate holds (axes and cells stay)
    def gate_started(self) -> None:
        if not self.frozen_gate:
            self.frozen_gate = True
            self._follow_before = self.following
            self.follow.blockSignals(True)
            self.follow.setChecked(False)
            self.follow.blockSignals(False)
            self.follow.setText("Frozen (gate)")
            self._show_state()

    def gate_cancelled(self) -> None:
        if self.gate_poly is None:              # no gate of this plot holds: freeze no more
            self._unfreeze()

    def gate_removed(self) -> None:
        self._unfreeze()

    def _unfreeze(self) -> None:
        if not self.frozen_gate:
            return
        self.frozen_gate = False
        self.follow.blockSignals(True)
        self.follow.setChecked(self._follow_before)
        self.follow.blockSignals(False)
        self.follow.setText("Following" if self._follow_before else "Stopped")
        self.timer.start()

    def on_change(self, what: str) -> None:
        if self.frozen_gate:
            if what in (SELECTION, CLUSTERING):
                self.redraw_timer.start()      # same cells, new colours
            return
        if what in (SELECTION, CLUSTERING, SPREAD) or (what == MARKERS and self.own_markers is None):
            self.timer.start()

    def content(self) -> tuple[np.ndarray, np.ndarray]:
        """(cells in the drawing order, their clusters): the selected cells, else the cells of the selected
        clusters, else all the cells."""
        s = self.s
        if s.cell_mask is not None:
            cells = s.order[s.cell_mask[s.order]]
            return cells, np.unique(s.codes[cells])
        clusters = s.selected()
        if not len(clusters):
            clusters = s.present
        return s.cells_of(clusters), clusters

    def update_pca(self, refit: bool | None = None) -> None:
        if self.frozen_gate:
            self.redraw_timer.start()
            return
        s = self.s
        cells, clusters = self.content()
        self.clusters = clusters
        refit = (self.following or self.fitted is None) if refit is None else refit
        if refit:
            sample = cells[balanced(s.codes[cells], cap_for(len(clusters)))]
            new = fit(s.inputs.x, sample, self.markers(), s.iqr_marker, self.fitted)
            if new is not None or self.fitted is None or self.following:
                self.fitted = new
        if self.fitted is None:
            self.set_points(np.empty(0, np.int32), np.empty(0, np.float32), np.empty(0, np.float32), whole=False)
            self.vectors = []
            self.draw_vectors()
            self._show_state()
            return
        px, py = project(s.inputs.x, cells, self.fitted)
        v = self.fitted.variance * 100
        self.pw.setLabel("bottom", f"PC1 ({v[0]:.0f}%)")
        self.pw.setLabel("left", f"PC2 ({v[1]:.0f}%)")
        if refit or not self.vectors:
            self.vectors = vectors(self.fitted, px, py, s.inputs.names)
        self.set_points(cells, px, py, whole=bool(refit))
        self.draw_vectors()
        self._show_state()
        if refit:
            self.refitted.emit()

    # ---- marker vectors
    def draw_vectors(self) -> None:
        for item in self.vector_items:
            self.vb.removeItem(item)
        self.vector_items = []
        self.drawn_vectors = []
        if not self.show_vectors.isChecked():
            return
        self.drawn_vectors = list(self.vectors)   # self.vectors may change before the next drawing
        pen = pg.mkPen(VECTOR_COLOUR, width=1.5)
        for name, x, y in self.drawn_vectors:
            line = pg.PlotCurveItem([0, x], [0, y], pen=pen)
            head = pg.ArrowItem(pos=(x, y), headLen=9, tipAngle=35, brush=VECTOR_COLOUR, pen=None)
            text = pg.TextItem(name, color=VECTOR_COLOUR, fill=pg.mkBrush(255, 255, 255, 200))
            text.setVisible(bool(name))
            text.setPos(x, y)
            for item in (line, head, text):
                item.setZValue(10)
                self.vb.addItem(item)
            self.vector_items += [line, head, text]
        self.orient_vectors()

    def orient_vectors(self) -> None:
        """Arrow heads and labels point away from the centre on the screen (the axes have different scales)."""
        if not self.vector_items:
            return
        origin = self.vb.mapViewToScene(QPointF(0, 0))
        for i, (name, x, y) in enumerate(self.drawn_vectors):
            tip = self.vb.mapViewToScene(QPointF(x, y))
            dx, dy = tip.x() - origin.x(), tip.y() - origin.y()       # scene: y goes down
            norm = math.hypot(dx, dy) or 1.0
            self.vector_items[3 * i + 1].setStyle(angle=math.degrees(math.atan2(-dy, -dx)))
            self.vector_items[3 * i + 2].setAnchor((0.5 - 0.6 * dx / norm, 0.5 - 0.6 * dy / norm))

    def _show_state(self) -> None:
        if self.fitted is None:
            self.state.setText("no marker" if not self.markers() else "too few cells")
            return
        if self.frozen_gate:
            self.state.setText(f"{len(self.cells):,} cells, frozen while the gate holds")
            return
        if self.s.cell_mask is not None:
            which = "selected cells"
        else:
            which = ("selected" if len(self.s.selected()) else "all") + " clusters"
        own = "" if self.own_markers is None else f", {len(self.fitted.markers)} own markers"
        self.state.setText(f"{which} ({len(self.cells):,} cells), fit on {self.fitted.cells:,}{own}")

    def choose_markers(self) -> None:
        d = MarkerDialog(self.s.inputs.names, self.own_markers, self.s.markers_on, self)
        if d.exec() == QDialog.DialogCode.Accepted:
            self.set_markers(d.chosen())


class MarkerDialog(QDialog):
    def __init__(self, names: list[str], own: list[int] | None, shared: list[int], parent=None):
        super().__init__(parent)
        self.setWindowTitle("Markers of the PCA")
        lay = QVBoxLayout(self)
        self.same = QCheckBox("The markers of the other views")
        self.same.setChecked(own is None)
        lay.addWidget(self.same)
        self.list = QListWidget()
        on = set(shared if own is None else own)
        for i, name in enumerate(names):
            item = QListWidgetItem(name)
            item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            item.setCheckState(Qt.CheckState.Checked if i in on else Qt.CheckState.Unchecked)
            self.list.addItem(item)
        self.list.setEnabled(own is not None)
        self.same.toggled.connect(lambda checked: self.list.setEnabled(not checked))
        lay.addWidget(self.list)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        lay.addWidget(buttons)

    def chosen(self) -> list[int] | None:
        if self.same.isChecked():
            return None
        return [i for i in range(self.list.count()) if self.list.item(i).checkState() == Qt.CheckState.Checked]
