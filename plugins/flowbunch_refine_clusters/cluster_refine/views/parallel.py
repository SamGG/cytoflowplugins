"""Parallel coordinates and violins: the markers in use as vertical axes (one common scale, the transformed
values), in the order of the control panel. Never a line per cell, never cells.

Layers (menu "..."):
- cluster lines: one line per cluster through its medians; with a cluster selection the others are grey, in cell
  mode all are grey and one black line goes through the medians of the selected cells;
- spread bands: between the quantiles of the spread, for the selected clusters (and the selected cells);
- violins: of the selected clusters (the first MAX_VIOLINS) and of the selected cells (black outline);
- background violin: all the cells, or balanced (every cluster counts for at most 500 cells), in grey.

Boxes: with the Box button on, drag along an axis to draw a box on it (one per marker). The boxes select the
cells inside every box (combined with the selection as a gate is), or the clusters whose median is inside every
box. A box can be moved or resized (its handles), or removed (right-click). The boxes stay while the selection is
the one they made."""
from __future__ import annotations

import numpy as np
import pyqtgraph as pg
from PySide6.QtCore import QPointF, Qt, QTimer
from PySide6.QtGui import QAction, QActionGroup, QBrush, QColor, QPainterPath, QPen
from PySide6.QtWidgets import (QGraphicsPathItem, QHBoxLayout, QLabel, QMenu, QSizePolicy, QToolButton,
                               QVBoxLayout, QWidget)

from ..model.compare import SPREADS
from ..model.session import CLUSTERING, MARKERS, SELECTION, SPREAD, Session
from ..model.stats import quantiles_of
from ..model.violin import (CAP, COARSE, background, cells_in_boxes, clusters_in_boxes, selection_hist,
                            shape)
from .common import DIM, Hub, ctrl, plot_widget, small_combo, tick_step

MAX_VIOLINS = 8
HALF = 0.42                      # half width of a violin, in axis spacings
BOX_HALF = 0.16                  # half width of a box
PICK = 6                         # pixels around a line that still pick it
AXIS_PEN = pg.mkPen((170, 170, 170), width=1)
SEL_PEN = pg.mkPen((0, 0, 0), width=2.5)
BOX_PEN = pg.mkPen((200, 0, 0), width=2)


def path_item(path: QPainterPath, pen: QPen | None, brush: QBrush | None, z: float) -> QGraphicsPathItem:
    item = QGraphicsPathItem(path)
    item.setPen(pen if pen is not None else QPen(Qt.PenStyle.NoPen))
    item.setBrush(brush if brush is not None else QBrush(Qt.BrushStyle.NoBrush))
    item.setZValue(z)
    return item


class Box(pg.ROI):
    """A box on the axis k: moves and resizes vertically only."""

    def __init__(self, k: int, lo: float, hi: float):
        super().__init__((k - BOX_HALF, lo), (2 * BOX_HALF, hi - lo), pen=BOX_PEN, movable=True, removable=True)
        self.k = k
        self.addScaleHandle([0.5, 1], [0.5, 0])
        self.addScaleHandle([0.5, 0], [0.5, 1])
        self.setZValue(30)
        self.sigRegionChanged.connect(self._keep_on_axis)

    def _keep_on_axis(self) -> None:
        p, s = self.pos(), self.size()
        if abs(p.x() - (self.k - BOX_HALF)) > 1e-9 or abs(s.x() - 2 * BOX_HALF) > 1e-9:
            self.setSize(pg.Point(2 * BOX_HALF, s.y()), update=False, finish=False)
            self.setPos(pg.Point(self.k - BOX_HALF, p.y()), finish=False)

    def limits(self) -> tuple[float, float]:
        y, h = self.pos().y(), self.size().y()
        return (min(y, y + h), max(y, y + h))


class ParallelView(QWidget):
    TIP = ("Markers as axes; drag an axis sideways to move its marker. Lines: cluster medians (click: select the "
           "cluster, Ctrl: add or remove). Violins and "
           "spread bands: the selected clusters and cells. Box: drag along an axis to draw a box; the boxes select "
           "the cells (or clusters) inside every box; right-click a box to remove it")

    def __init__(self, session: Session, hub: Hub, lut: np.ndarray):
        super().__init__()
        self.s, self.lut = session, lut
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(2)
        bar = QHBoxLayout()
        self.box_button = QToolButton()
        self.box_button.setText("Box")
        self.box_button.setCheckable(True)
        self.box_button.setToolTip("Draw a box: drag along an axis")
        bar.addWidget(self.box_button)
        self.box_mode = small_combo(["cells", "clusters"], chars=6)
        self.box_mode.setToolTip("The boxes select the cells inside every box (combined as a gate is), or the "
                                 "clusters whose median is inside every box")
        self.box_mode.currentIndexChanged.connect(lambda *a: self.apply_boxes())
        bar.addWidget(self.box_mode)
        self.state = QLabel()
        self.state.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        bar.addWidget(self.state, 1)
        self.menu = QMenu(self)
        self.layers = {}
        for key, text, on in (("lines", "Cluster lines", True), ("bands", "Spread bands", True),
                              ("violins", "Violins", True), ("background", "Background violin", True)):
            a = self.menu.addAction(text)
            a.setCheckable(True)
            a.setChecked(on)
            a.toggled.connect(lambda *x: self.redraw())
            self.layers[key] = a
        sub = self.menu.addMenu("Background of")
        group = QActionGroup(self)
        self.balanced = QAction(f"Balanced: at most {CAP} cells per cluster", self, checkable=True)
        everything = QAction("All the cells", self, checkable=True)
        for a in (self.balanced, everything):
            group.addAction(a)
            sub.addAction(a)
        self.balanced.setChecked(True)
        self.balanced.toggled.connect(lambda *x: self.redraw())
        self.menu.addSeparator()
        self.menu.addAction("Remove the boxes", self.clear_boxes)
        button = QToolButton()
        button.setText("...")
        button.setToolTip("Layers and options of this view")
        button.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        button.setMenu(self.menu)
        bar.addWidget(button)
        lay.addLayout(bar)

        self.pw = plot_widget()
        self.pw.setToolTip(self.TIP)
        self.vb = self.pw.getViewBox()
        self.vb.setMouseEnabled(False, False)
        lay.addWidget(self.pw)
        self.items: list = []                  # what redraw() made
        self.boxes: dict[int, Box] = {}        # marker index -> box
        self.box_version = None                # Session.sel_version the boxes made
        self.box_token = None                  # Session.gate_token() of the cells they selected
        self.drawing = None                    # (k, y0, item) while a box is drawn
        self._applying = False
        self._pan = self.vb.mouseDragEvent
        self.vb.mouseDragEvent = self._drag
        self.moving = None                     # axis being moved
        self.drop_line = pg.InfiniteLine(angle=90, pen=pg.mkPen((220, 0, 0), width=3))
        self.drop_line.setZValue(40)
        self.drop_line.setVisible(False)
        self.vb.addItem(self.drop_line)
        self.markers: list[int] = []
        self.median = np.empty((0, 0))
        self._sel_key, self._sel = None, None
        self.timer = QTimer(self, singleShot=True, interval=0)
        self.timer.timeout.connect(self.redraw)
        hub.changed.connect(self.on_change)
        self.pw.scene().sigMouseClicked.connect(self.clicked)
        self.pw.scene().sigMouseMoved.connect(self.hover)
        self.vb.sigResized.connect(lambda *a: self.ticks())
        self.redraw()

    def on_change(self, what: str) -> None:
        if self._applying:
            self.timer.start()
            return
        if what == SELECTION and self.boxes and self.s.sel_version != self.box_version:
            self.drop_boxes()                  # another selection: the boxes no longer hold
        if what in (CLUSTERING, MARKERS) and self.boxes:
            self.drop_boxes()
        if what in (CLUSTERING, MARKERS, SPREAD, SELECTION):
            self.timer.start()

    # ---- scale
    def y_range(self) -> tuple[float, float]:
        inp = self.s.inputs
        if not self.markers:
            return (0.0, 1.0)
        return (float(inp.lo[self.markers].min()), float(inp.hi[self.markers].max()))

    def levels(self, j: int, step: int = COARSE) -> np.ndarray:
        """Centres of the coarse bins of marker j, on the marker scale."""
        inp, nb = self.s.inputs, self.s.stats.nb
        width = (inp.hi[j] - inp.lo[j]) / nb * step
        return inp.lo[j] + (np.arange(nb // step) + 0.5) * width

    # ---- drawing
    def selection_hist(self) -> np.ndarray | None:
        """(markers, levels) histogram of the selected cells, in cell mode; None otherwise."""
        s = self.s
        if s.cell_mask is None:
            return None
        key = (s.sel_version, tuple(self.markers))
        if key != self._sel_key:
            self._sel = selection_hist(s.bins, s.cell_mask, self.markers, s.stats.nb)
            self._sel_key = key
        return self._sel

    def redraw(self) -> None:
        s = self.s
        for item in self.items:
            self.vb.removeItem(item)
        self.items = []
        self.markers = list(s.markers_on)
        m = len(self.markers)
        if not m:
            self.state.setText("no marker in use")
            return
        lo, hi = self.y_range()
        x = np.arange(m, dtype=np.float64)
        axes = pg.PlotCurveItem(np.repeat(x, 2), np.tile([lo, hi], m), pen=AXIS_PEN, connect="pairs")
        self._add(axes, 0)
        present = s.present
        self.median = s.median[present][:, self.markers] if len(present) else np.empty((0, m))
        chosen = [c for c in s.selected()] if s.mode == "clusters" else []
        shown = chosen[:MAX_VIOLINS]
        sel_h = self.selection_hist()

        if self.layers["background"].isChecked():
            bg = background(s.stats.H[self.markers], s.counts, self.balanced.isChecked())
            self._violins(shape(bg), None, QBrush(QColor(200, 200, 200, 150)), z=1)
        if self.layers["bands"].isChecked():
            for c in shown:
                col = self.lut[c]
                self._band(s.q_low[c, self.markers], s.q_high[c, self.markers], QColor(*col[:3], 60))
            if sel_h is not None:
                q = quantiles_of(sel_h[:, None, :], s.inputs.lo[self.markers], s.inputs.hi[self.markers],
                                 list(SPREADS[s.spread_name]))
                self._band(q[0, 0], q[1, 0], QColor(0, 0, 0, 40))
        if self.layers["violins"].isChecked():
            for c in shown:
                col = self.lut[c]
                self._violins(shape(s.stats.H[self.markers, c]), QPen(QColor(*col[:3]), 0),
                              QBrush(QColor(*col[:3], 50)), z=3)
            if sel_h is not None and sel_h.sum():
                pen = QPen(QColor(0, 0, 0), 0)
                pen.setWidthF(1.6)
                pen.setCosmetic(True)
                self._violins(shape(sel_h), pen, None, z=4)
        if self.layers["lines"].isChecked() and len(present):
            self._lines(present, set(chosen), sel_h)
        self.ticks()
        self.vb.setRange(xRange=(-0.6, m - 0.4), yRange=(lo, hi), padding=0.02)
        note = f"{len(present)} clusters"
        if len(chosen) > MAX_VIOLINS:
            note += f"; violins of the first {MAX_VIOLINS} selected"
        self.state.setText(note)

    def _add(self, item, z: float) -> None:
        item.setZValue(z)
        self.vb.addItem(item)
        self.items.append(item)

    def _lines(self, present: np.ndarray, chosen: set[int], sel_h) -> None:
        s, m = self.s, len(self.markers)
        x = np.arange(m, dtype=np.float64)
        grey = (~np.isin(present, list(chosen))) if chosen else np.full(len(present), s.mode == "cells")
        if grey.any():                         # the grey lines as one item, NaN between them
            ys = np.hstack([self.median[grey], np.full((grey.sum(), 1), np.nan)]).ravel()
            xs = np.tile(np.append(x, np.nan), grey.sum())
            self._add(pg.PlotCurveItem(xs, ys, pen=pg.mkPen(DIM[:3], width=1), connect="finite"), 5)
        width = 2.5 if chosen else 1.2
        for i in np.flatnonzero(~grey):
            c = int(present[i])
            self._add(pg.PlotCurveItem(x, self.median[i], pen=pg.mkPen(tuple(self.lut[c][:3]), width=width)), 6)
        if sel_h is not None and sel_h.sum():
            med = quantiles_of(sel_h[:, None, :], s.inputs.lo[self.markers], s.inputs.hi[self.markers], [0.5])
            self._add(pg.PlotCurveItem(x, med[0, 0], pen=SEL_PEN), 7)

    def _band(self, low: np.ndarray, high: np.ndarray, colour: QColor) -> None:
        x = np.arange(len(low), dtype=np.float64)
        ok = np.isfinite(low) & np.isfinite(high)
        if ok.sum() < 1:
            return
        path = QPainterPath()
        pts = [QPointF(a, b) for a, b in zip(x[ok], high[ok])] + \
              [QPointF(a, b) for a, b in zip(x[ok][::-1], low[ok][::-1])]
        path.moveTo(pts[0])
        for p in pts[1:]:
            path.lineTo(p)
        path.closeSubpath()
        self._add(path_item(path, None, QBrush(colour), 2), 2)

    def _violins(self, widths: np.ndarray, pen: QPen | None, brush: QBrush | None, z: float) -> None:
        """One item: the violins of every marker (widths: markers x bins, widest point 1)."""
        path = QPainterPath()
        for k, j in enumerate(self.markers):
            w = widths[k]
            on = np.flatnonzero(w > 1e-3)
            if not len(on):
                continue
            a, b = on[0], on[-1] + 1
            y = self.levels(j)[a:b]
            v = w[a:b] * HALF
            path.moveTo(QPointF(k + v[0], y[0]))
            for yy, vv in zip(y[1:], v[1:]):
                path.lineTo(QPointF(k + vv, yy))
            for yy, vv in zip(y[::-1], v[::-1]):
                path.lineTo(QPointF(k - vv, yy))
            path.closeSubpath()
        if pen is not None:
            pen = QPen(pen)
            pen.setCosmetic(True)
        self._add(path_item(path, pen, brush, z), z)

    def ticks(self) -> None:
        names = self.s.inputs.names
        step = tick_step(len(self.markers), self.vb.width(), 40)
        self.pw.getAxis("bottom").setTicks([[(k, names[j]) for k, j in enumerate(self.markers)][::step]])

    # ---- picking
    def line_at(self, scene_pos) -> int | None:
        """Cluster whose line passes closest to a point of the scene (within PICK pixels)."""
        if not len(self.median) or not self.layers["lines"].isChecked() or not self.markers:
            return None
        p = self.vb.mapSceneToView(scene_pos)
        m = len(self.markers)
        t = min(max(p.x(), 0.0), m - 1.0)
        k = min(int(t), max(m - 2, 0))
        f = t - k if m > 1 else 0.0
        y = self.median[:, k] * (1 - f) + (self.median[:, min(k + 1, m - 1)] * f if m > 1 else 0)
        (_, _), (y0, y1) = self.vb.viewRange()
        per_pixel = (y1 - y0) / max(self.vb.height(), 1)
        d = np.abs(y - p.y()) / per_pixel
        if not np.isfinite(d).any():
            return None
        i = int(np.nanargmin(d))
        return int(self.s.present[i]) if d[i] <= PICK else None

    def clicked(self, ev) -> None:
        pos = ev.scenePos()
        if ev.button() != Qt.MouseButton.LeftButton or not self.vb.sceneBoundingRect().contains(pos):
            return
        if self.box_button.isChecked():
            return
        c = self.line_at(pos)
        if c is not None:
            self.s.select_clusters([c], add=ctrl(ev))

    def hover(self, pos) -> None:
        if not self.markers or not self.vb.sceneBoundingRect().contains(pos):
            return
        p = self.vb.mapSceneToView(pos)
        k = int(round(p.x()))
        if not 0 <= k < len(self.markers):
            return
        text = f"{self.s.inputs.names[self.markers[k]]}: {p.y():.2f}"
        c = self.line_at(pos)
        if c is not None:
            text += f"; cluster {c}, median {self.s.median[c, self.markers[k]]:.2f}"
        self.state.setText(text)

    # ---- boxes
    def axis_at(self, x: float) -> int | None:
        k = int(round(x))
        return k if 0 <= k < len(self.markers) and abs(x - k) <= 0.45 else None

    def _drag(self, ev, axis=None) -> None:
        if ev.button() != Qt.MouseButton.LeftButton:
            self._pan(ev, axis=axis)
            return
        if not self.box_button.isChecked():
            self._move_axis(ev)
            return
        ev.accept()
        p = self.vb.mapSceneToView(ev.scenePos())
        if ev.isStart():
            down = self.vb.mapSceneToView(ev.buttonDownScenePos())
            k = self.axis_at(down.x())
            if k is None:
                return
            item = pg.PlotCurveItem(pen=pg.mkPen((200, 0, 0), width=1.5, style=Qt.PenStyle.DashLine))
            item.setZValue(30)
            self.vb.addItem(item)
            self.drawing = (k, down.y(), item)
        if self.drawing is None:
            return
        k, y0, item = self.drawing
        a, b = k - BOX_HALF, k + BOX_HALF
        item.setData([a, b, b, a, a], [y0, y0, p.y(), p.y(), y0])
        if ev.isFinish():
            self.vb.removeItem(item)
            self.drawing = None
            self.box_button.setChecked(False)
            if abs(p.y() - y0) > 0:
                self.add_box(k, min(y0, p.y()), max(y0, p.y()))

    def _move_axis(self, ev) -> None:
        """Drag an axis sideways: its marker moves (in every view)."""
        ev.accept()
        m = len(self.markers)
        x = self.vb.mapSceneToView(ev.scenePos()).x()
        if ev.isStart():
            self.moving = self.axis_at(self.vb.mapSceneToView(ev.buttonDownScenePos()).x())
        if self.moving is None:
            return
        gap = int(min(max(np.ceil(x), 0), m))      # the gap between the axes gap - 1 and gap
        self.drop_line.setPos(gap - 0.5)
        self.drop_line.setVisible(True)
        if ev.isFinish():
            self.drop_line.setVisible(False)
            a, self.moving = self.moving, None
            self.move_axis(a, gap)

    def move_axis(self, a: int, gap: int) -> None:
        """Move the axis a to the gap before the axis `gap` (len(axes): after the last one)."""
        if not 0 <= a < len(self.markers):
            return
        position = gap - 1 if gap > a else gap
        if position != a:
            self.s.move_marker(self.markers[a], position)

    def add_box(self, k: int, lo: float, hi: float) -> None:
        """A box on the axis k (replaces the one there), then the selection."""
        if k in self.boxes:
            self.vb.removeItem(self.boxes.pop(k))
        box = Box(k, lo, hi)
        box.sigRegionChangeFinished.connect(lambda *a: self.apply_boxes())
        box.sigRemoveRequested.connect(self.remove_box)
        self.vb.addItem(box)
        self.boxes[k] = box
        self.apply_boxes()

    def remove_box(self, box: Box) -> None:
        self.vb.removeItem(box)
        self.boxes = {k: b for k, b in self.boxes.items() if b is not box}
        self.apply_boxes()

    def box_limits(self) -> dict[int, tuple[float, float]]:
        """{marker: (low, high)} of the boxes."""
        return {self.markers[k]: b.limits() for k, b in self.boxes.items()}

    def apply_boxes(self) -> None:
        if not self.boxes:
            self.box_version = self.box_token = None
            return
        s, limits = self.s, self.box_limits()
        self._applying = True                  # the selection about to be made is the boxes' own
        try:
            if self.box_mode.currentText() == "clusters":
                self.box_token = None
                s.select_clusters(clusters_in_boxes(s.median, s.present, limits))
            else:
                cells = cells_in_boxes(s.inputs.x, limits)
                if not s.reselect_cells(self.box_token, cells):
                    s.select_cells(cells)
                self.box_token = s.gate_token()
        finally:
            self._applying = False
        self.box_version = s.sel_version

    def drop_boxes(self) -> None:
        for b in self.boxes.values():
            self.vb.removeItem(b)
        self.boxes = {}
        self.box_version = self.box_token = None

    def clear_boxes(self) -> None:
        """Remove the boxes (the selection stays)."""
        self.drop_boxes()
