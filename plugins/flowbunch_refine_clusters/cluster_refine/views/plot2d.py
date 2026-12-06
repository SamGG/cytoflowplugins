"""2D views of cells drawn as an image: two axes (embedding axes or markers), coloured by cluster or by
density. CellPlot draws any set of cells and holds the polygon gate tool; Plot2D shows all the cells on axes
chosen by the user.

Drawing: the cells are drawn in a fixed random order (Session.order), so that where cells overlap the one on
top is a fair draw. With a selection, the other cells are drawn first in grey and the selected cells on top.

Gates: with the Gate button on, clicks add the vertices of a polygon; a double-click, or a click on the first
vertex, closes it and selects its cells (combined with the selection as the control panel says: replace, add,
remove, intersect); a right-click cancels. On a density view, a threshold keeps only the cells of the pixels
at least that dense. The polygon stays drawn while the selection it made still holds. While it is the last gate
and the selection has not changed since, it can be edited (its vertices are drawn as squares): drag a vertex, or
Shift+drag inside it to move it all; on release its cells are combined again with the selection it found."""
from __future__ import annotations

import numpy as np
import pyqtgraph as pg
from PySide6.QtCore import QRectF, Qt, QTimer
from PySide6.QtGui import QAction, QActionGroup
from PySide6.QtWidgets import (QHBoxLayout, QLabel, QMenu, QSpinBox, QToolButton, QVBoxLayout, QWidget,
                               QWidgetAction)

from ..model.pca import best_axes
from ..model.raster import dilate, in_polygon, limits, raster, span
from ..model.session import CLUSTERING, SELECTION, Session
from .common import BACKGROUND, DIM, Hub, ctrl, plot_widget, small_combo

COLOURS = ("cluster", "density")
BIG = 1                          # enlarged dots: 1 pixel more on each side, 3 times the width
LOW_DENSITY = (232, 232, 232, 255)
GATE_PEN = pg.mkPen((200, 0, 0), width=2)
DRAW_PEN = pg.mkPen((200, 0, 0), width=1.5, style=Qt.PenStyle.DashLine)
CLOSE_PIXELS = 8                 # a click this close to the first vertex closes the polygon


def box_sum(a: np.ndarray, width: int) -> np.ndarray:
    """Sum of every width x width square centred on each pixel (cut at the borders)."""
    h, w = a.shape
    r0, r1 = width // 2, width - width // 2
    c = np.zeros((h + 1, w + 1), np.float64)
    c[1:, 1:] = a.cumsum(0).cumsum(1)
    y0 = np.clip(np.arange(h) - r0, 0, h)
    y1 = np.clip(np.arange(h) + r1, 0, h)
    x0 = np.clip(np.arange(w) - r0, 0, w)
    x1 = np.clip(np.arange(w) + r1, 0, w)
    out = c[y1][:, x1] - c[y0][:, x1] - c[y1][:, x0] + c[y0][:, x0]
    return out.astype(np.float32)


class CellPlot(QWidget):
    """Subclasses fill self.bar (a row of controls above the plot), end it with add_options() (the Gate button
    and the menu of the plot, self.menu, where they may add items) and call set_points(cells, px, py): the cells
    (indices, in the drawing order) and their coordinates."""
    TIP = ("Click: select the cluster of a cell (Ctrl: add or remove). Drag: move. Wheel: zoom. "
           "Double-click: whole view. Gate: click the vertices, double-click or click the first vertex to close, "
           "right-click to cancel. The last gate: drag a vertex to move it, Shift+drag inside it to move it all.")

    def __init__(self, session: Session, hub: Hub, lut: np.ndarray):
        super().__init__()
        self.s, self.lut = session, lut
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(2)
        self.bar = QHBoxLayout()
        lay.addLayout(self.bar)
        self.pw = plot_widget()
        self.pw.setToolTip(self.TIP)
        self.vb = self.pw.getViewBox()
        self.vb.disableAutoRange()
        self.img = pg.ImageItem(axisOrder="row-major")
        self.vb.addItem(self.img)
        lay.addWidget(self.pw)

        self.menu = QMenu(self)
        self.enlarge = self.menu.addAction("Enlarge dots")
        self.enlarge.setCheckable(True)
        self.enlarge.setChecked(True)
        self.enlarge.setToolTip("Draw every cell 3 times bigger")
        self.enlarge.toggled.connect(lambda *a: self.redraw_timer.start())

        self.gate_button = QToolButton()
        self.gate_button.setText("Gate")
        self.gate_button.setCheckable(True)
        self.gate_button.setToolTip("Draw a polygon gate: click the vertices, double-click or click the first "
                                    "vertex to close, right-click to cancel")
        self.gate_button.toggled.connect(self._gate_toggled)
        self.poly: list[tuple[float, float]] | None = None      # the gate being drawn
        self.rubber = pg.PlotCurveItem(pen=DRAW_PEN)
        self.gate_item = pg.PlotCurveItem(pen=GATE_PEN)
        for item in (self.rubber, self.gate_item):
            item.setZValue(20)
            item.setVisible(False)
            self.vb.addItem(item)
        self.gate_poly: list[tuple[float, float]] | None = None  # the last gate applied, while it holds
        self.gate_epoch: int | None = None
        self.gate_token: int | None = None     # Session.gate_token() when this plot made the last gate
        self.handles = pg.ScatterPlotItem(symbol="s", size=8, pen=GATE_PEN, brush=pg.mkBrush(255, 255, 255))
        self.handles.setZValue(21)
        self.handles.setVisible(False)
        self.vb.addItem(self.handles)
        self._edit = None                      # gate being edited: ("vertex", k) or ("move", start, polygon)
        self._pan = self.vb.mouseDragEvent     # drags edit the gate when they start on it, else pan
        self.vb.mouseDragEvent = self._drag
        self.threshold = 0.0                                     # density gate, fraction of the colour scale
        self.density_width = 1                                   # pixels: density counted in squares this wide

        self.cells = np.empty(0, np.int32)
        self.px = self.py = np.empty(0, np.float32)
        self.key = None                        # view for which owner was computed
        self.owner = self.pix = None
        self.top = None                        # owner of the selected cells (drawn on top), -1 elsewhere
        self.top_key = None
        self._sel_key, self._sel = None, None
        self.shown = None                      # owner as drawn (enlarged dots cover their neighbours)
        self.density = None                    # density per pixel, 0-1 (log), when coloured by density
        self.size = (0, 0)
        self.redraw_timer = QTimer(self, singleShot=True, interval=0)
        self.redraw_timer.timeout.connect(self.redraw)
        self.range_timer = QTimer(self, singleShot=True, interval=30)
        self.range_timer.timeout.connect(self.redraw)
        self.vb.sigRangeChanged.connect(lambda *a: self.range_timer.start())
        self.vb.sigResized.connect(lambda *a: self.range_timer.start())     # same range, more or fewer pixels
        self.pw.scene().sigMouseClicked.connect(self.clicked)
        self.pw.scene().sigMouseMoved.connect(self._moved)
        hub.changed.connect(self._gate_check)

    def add_options(self) -> None:
        self.bar.addWidget(self.gate_button)
        button = QToolButton()
        button.setText("...")
        button.setToolTip("Options of this plot")
        button.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        button.setMenu(self.menu)
        self.bar.addWidget(button)

    def colour(self) -> str:
        return "cluster"

    def set_points(self, cells: np.ndarray, px: np.ndarray, py: np.ndarray, whole: bool = True) -> None:
        self.cells, self.px, self.py = cells, px, py
        self.key = self.top_key = self._sel_key = None
        if self.gate_poly is not None:         # other coordinates: the polygon means nothing any more
            self.drop_gate()
        if whole:
            self.whole_view()
        else:
            self.redraw_timer.start()

    def whole_view(self) -> None:
        self.vb.setRange(xRange=span(self.px), yRange=span(self.py), padding=0.02)
        self.redraw_timer.start()

    # ---- drawing
    def selected_of_cells(self) -> np.ndarray | None:
        """For each of self.cells, is it selected? None when nothing is selected."""
        key = (self.s.sel_version, id(self.cells), len(self.cells))
        if key != self._sel_key:
            m = self.s.selection_mask()
            self._sel = None if m is None else m[self.cells]
            self._sel_key = key
        return self._sel

    def redraw(self) -> None:
        (x0, x1), (y0, y1) = self.vb.viewRange()
        dpr = self.devicePixelRatioF()
        w, h = max(int(self.vb.width() * dpr), 2), max(int(self.vb.height() * dpr), 2)
        key = (x0, x1, y0, y1, w, h)
        rect = (x0, y0, x1, y1)
        if key != self.key:                    # positions changed: which cell is in which pixel
            self.owner, self.pix = raster(self.px, self.py, rect, w, h)
            self.key, self.size = key, (w, h)
        big = self.enlarge.isChecked()
        base = dilate(self.owner.reshape(h, w), BIG).ravel() if big else self.owner
        rgba = np.empty((w * h, 4), np.uint8)
        rgba[:] = BACKGROUND
        top = None
        if self.colour() == "density":
            counts = np.bincount(self.pix, minlength=w * h).astype(np.float32)
            if self.density_width > 1:
                counts = box_sum(counts.reshape(h, w), self.density_width).ravel()
            v = np.log1p(counts)
            v /= max(float(v.max()), 1.0)
            self.density = v
            if big:
                v = dilate(v.reshape(h, w), BIG).ravel()
            lut = pg.colormap.get("inferno").getLookupTable(nPts=256, alpha=True)
            drawn = base >= 0
            rgba[drawn] = lut[(v[drawn] * 255).astype(np.int32)]
            if self.threshold > 0:
                rgba[drawn & (v < self.threshold)] = LOW_DENSITY
        else:
            self.density = None
            codes = self.s.codes
            sel = self.selected_of_cells()
            if sel is None:
                drawn = base >= 0
                rgba[drawn] = self.lut[codes[self.cells[base[drawn]]]]
            else:
                tkey = (key, self._sel_key)
                if tkey != self.top_key:       # selected cells only, drawn on top of the grey ones
                    sub = np.flatnonzero(sel)
                    t, _ = raster(self.px[sub], self.py[sub], rect, w, h)
                    self.top = np.where(t >= 0, sub[np.maximum(t, 0)] if len(sub) else -1, -1)
                    self.top_key = tkey
                top = dilate(self.top.reshape(h, w), BIG).ravel() if big else self.top
                rgba[base >= 0] = DIM
                on = top >= 0
                rgba[on] = self.lut[codes[self.cells[top[on]]]]
        self.shown = base if top is None else np.where(top >= 0, top, base)
        self.img.setImage(rgba.reshape(h, w, 4), autoLevels=False)
        self.img.setRect(QRectF(x0, y0, x1 - x0, y1 - y0))

    def cluster_at(self, x: float, y: float) -> int | None:
        """Cluster of the cell drawn at a point of the view, None if no cell is drawn there."""
        if self.key is None:
            return None
        x0, x1, y0, y1, w, h = self.key
        ix, iy = int((x - x0) / (x1 - x0) * w), int((y - y0) / (y1 - y0) * h)
        owner = self.owner if self.shown is None else self.shown
        if 0 <= ix < w and 0 <= iy < h and owner[iy * w + ix] >= 0:
            return int(self.s.codes[self.cells[owner[iy * w + ix]]])
        return None

    def clicked(self, ev) -> None:
        if self.poly is not None:
            self._gate_click(ev)
            return
        pos = ev.scenePos()
        if ev.button() != Qt.MouseButton.LeftButton or not self.vb.sceneBoundingRect().contains(pos):
            return
        if ev.double():
            self.whole_view()
            return
        pt = self.vb.mapSceneToView(pos)
        c = self.cluster_at(pt.x(), pt.y())
        if c is not None:
            self.s.select_clusters([c], add=ctrl(ev))
        elif not ctrl(ev):
            self.s.clear_selection()

    # ---- gates
    def _gate_toggled(self, on: bool) -> None:
        if on:
            self.poly = []
            self.vb.setCursor(Qt.CursorShape.CrossCursor)
        elif self.poly is not None:
            self.cancel_gate()

    def _stop_drawing(self) -> None:
        self.poly = None
        self.rubber.setVisible(False)
        self.vb.unsetCursor()
        self.gate_button.blockSignals(True)
        self.gate_button.setChecked(False)
        self.gate_button.blockSignals(False)

    def _gate_click(self, ev) -> None:
        pos = ev.scenePos()
        if ev.button() == Qt.MouseButton.RightButton:
            self.cancel_gate()
            return
        if ev.button() != Qt.MouseButton.LeftButton or not self.vb.sceneBoundingRect().contains(pos):
            return
        if ev.double():
            self.close_gate()
            return
        if len(self.poly) >= 3:
            first = self.vb.mapViewToScene(pg.Point(*self.poly[0]))
            if (first - pos).manhattanLength() <= CLOSE_PIXELS:
                self.close_gate()
                return
        pt = self.vb.mapSceneToView(pos)
        self.add_vertex(pt.x(), pt.y())

    def add_vertex(self, x: float, y: float) -> None:
        if self.poly is None:
            self.gate_button.setChecked(True)
        self.poly.append((float(x), float(y)))
        if len(self.poly) == 1:
            self.gate_started()
        self._show_rubber(self.poly)

    def _moved(self, pos) -> None:
        if self.poly and self.vb.sceneBoundingRect().contains(pos):
            p = self.vb.mapSceneToView(pos)
            self._show_rubber(self.poly + [(p.x(), p.y())])
        elif self.poly is None and self._edit is None:
            if self.editable() and self.vertex_at(pos) is not None:
                self.vb.setCursor(Qt.CursorShape.SizeAllCursor)
            else:
                self.vb.unsetCursor()

    def _show_rubber(self, pts) -> None:
        xs, ys = zip(*pts)
        self.rubber.setData(list(xs), list(ys))
        self.rubber.setVisible(True)

    def close_gate(self) -> None:
        poly = self.poly or []
        self._stop_drawing()
        if len(poly) >= 3:
            self.apply_gate(poly)
        else:
            self.gate_cancelled()

    def cancel_gate(self) -> None:
        self._stop_drawing()
        self.gate_cancelled()

    def gate_cells(self, poly) -> np.ndarray:
        """Cells inside the polygon (and, on a density view with a threshold, in dense enough pixels)."""
        idx = in_polygon(self.px, self.py, poly)
        if self.colour() == "density" and self.threshold > 0 and self.density is not None and self.key:
            x0, x1, y0, y1, w, h = self.key
            ix = np.floor((self.px[idx] - x0) * (w / (x1 - x0))).astype(np.int64)
            iy = np.floor((self.py[idx] - y0) * (h / (y1 - y0))).astype(np.int64)
            inside = (ix >= 0) & (ix < w) & (iy >= 0) & (iy < h)
            idx, ix, iy = idx[inside], ix[inside], iy[inside]
            idx = idx[self.density[iy * w + ix] >= self.threshold]
        return self.cells[idx]

    def apply_gate(self, poly) -> None:
        cells = self.gate_cells(poly)
        self.gate_epoch = self.gate_token = None   # this plot's previous polygon gives way to the new one
        self.gate_poly = [tuple(p) for p in poly]
        self._show_gate()
        self.s.select_cells(cells)
        self.gate_epoch = self.s.gate_epoch
        self.gate_token = self.s.gate_token()
        self._show_gate()

    def _show_gate(self) -> None:
        xs, ys = zip(*(self.gate_poly + self.gate_poly[:1]))
        self.gate_item.setData(list(xs), list(ys))
        self.gate_item.setVisible(True)
        self.handles.setData([p[0] for p in self.gate_poly], [p[1] for p in self.gate_poly])
        self.handles.setVisible(self.editable())

    def drop_gate(self) -> None:
        """Remove the polygon (the selection stays)."""
        self.gate_poly, self.gate_epoch, self.gate_token, self._edit = None, None, None, None
        self.gate_item.setVisible(False)
        self.handles.setVisible(False)

    def _gate_check(self, what: str) -> None:
        if what != SELECTION:
            return
        if self.gate_epoch is not None and self.gate_epoch != self.s.gate_epoch:
            self.drop_gate()
            self.gate_removed()
        elif self.gate_poly is not None:
            self.handles.setVisible(self.editable())

    # ---- editing the last gate: drag a vertex, or Shift+drag inside the polygon to move it all
    def editable(self) -> bool:
        """The polygon of this plot made the selection as it is (the last gate, nothing changed since)."""
        return (self.gate_poly is not None and self.poly is None and self.gate_token is not None
                and self.gate_token == self.s.gate_token())

    def vertex_at(self, scene_pos) -> int | None:
        for k, (x, y) in enumerate(self.gate_poly or []):
            if (self.vb.mapViewToScene(pg.Point(x, y)) - scene_pos).manhattanLength() <= CLOSE_PIXELS:
                return k
        return None

    def _drag(self, ev, axis=None) -> None:
        if ev.isStart() and ev.button() == Qt.MouseButton.LeftButton and self.editable():
            down = ev.buttonDownScenePos()
            k = self.vertex_at(down)
            if k is not None:
                self._edit = ("vertex", k)
            elif ev.modifiers() & Qt.KeyboardModifier.ShiftModifier:
                p = self.vb.mapSceneToView(down)
                if len(in_polygon(np.array([p.x()]), np.array([p.y()]), self.gate_poly)):
                    self._edit = ("move", (p.x(), p.y()), list(self.gate_poly))
        if self._edit is None:
            self._pan(ev, axis=axis)
            return
        ev.accept()
        p = self.vb.mapSceneToView(ev.scenePos())
        self.move_gate(self._edit, p.x(), p.y())
        if ev.isFinish():
            self._edit = None
            self.regate()

    def move_gate(self, edit, x: float, y: float) -> None:
        """Move a vertex to (x, y), or the whole polygon by the distance from its start point to (x, y)."""
        if edit[0] == "vertex":
            self.gate_poly[edit[1]] = (float(x), float(y))
        else:
            (x0, y0), poly = edit[1], edit[2]
            self.gate_poly = [(px + x - x0, py + y - y0) for px, py in poly]
        self._show_gate()

    def regate(self) -> None:
        """The polygon was edited: its cells replace those of the gate in the selection."""
        if self.s.reselect_cells(self.gate_token, self.gate_cells(self.gate_poly)):
            self.gate_token = self.s.gate_token()
        self._show_gate()

    # hooks for subclasses
    def gate_started(self) -> None:
        pass

    def gate_cancelled(self) -> None:
        pass

    def gate_removed(self) -> None:
        pass


class Plot2D(CellPlot):
    def __init__(self, session: Session, hub: Hub, lut: np.ndarray, x: str, y: str, colour: str = "cluster"):
        super().__init__(session, hub, lut)
        self.sources = {}                     # axis name -> (array, row)
        for e in session.inputs.embeddings:
            for a, axis in enumerate(e.axes):
                self.sources[axis] = (e.xy, a)
        for j, name in enumerate(session.inputs.names):
            self.sources.setdefault(name, (session.inputs.x, j))
        names = list(self.sources)

        self.cx, self.cy = small_combo(names), small_combo(names)
        for cb, value in ((self.cx, x), (self.cy, y)):
            cb.setCurrentText(value if value in names else names[0])
            self.bar.addWidget(cb, 1)
        self.cx.setToolTip("Horizontal axis")
        self.cy.setToolTip("Vertical axis")
        # the colour of the cells, in the menu (a combo would widen the dock)
        sep = self.menu.insertSeparator(self.enlarge)
        group = QActionGroup(self)
        self.colour_actions = {}
        for name in COLOURS:
            a = QAction(f"Colour by {name}", self, checkable=True)
            group.addAction(a)
            self.menu.insertAction(sep, a)
            a.toggled.connect(lambda on: on and self.redraw_timer.start())
            self.colour_actions[name] = a
        self.colour_actions[colour if colour in COLOURS else COLOURS[0]].setChecked(True)
        swap = QAction("Swap the axes", self)
        swap.setToolTip("X becomes Y and Y becomes X")
        swap.triggered.connect(self.swap_axes)
        self.menu.insertAction(sep, swap)
        self.menu.addSeparator()
        self.add_density_threshold()
        self.add_options()
        hub.changed.connect(self.on_change)
        self.cx.currentIndexChanged.connect(self.set_axes)
        self.cy.currentIndexChanged.connect(self.set_axes)
        self.set_axes()

    def whole_view(self) -> None:
        """From the smallest to the largest value, with a margin of 5% of the range on each side."""
        self.vb.setRange(xRange=limits(self.px), yRange=limits(self.py), padding=0)
        self.redraw_timer.start()

    def set_colour(self, name: str) -> None:
        self.colour_actions[name].setChecked(True)

    def add_density_threshold(self) -> None:
        box = QWidget()
        row = QHBoxLayout(box)
        row.setContentsMargins(8, 2, 8, 2)
        row.addWidget(QLabel("Density gate: pixels at least"))
        self.threshold_box = QSpinBox()
        self.threshold_box.setRange(0, 99)
        self.threshold_box.setSuffix(" %")
        self.threshold_box.setToolTip("With the colour 'density': a gate keeps only the cells of the pixels at "
                                      "least this dense (% of the colour scale); lighter pixels are shown in grey")
        self.threshold_box.valueChanged.connect(self.set_threshold)
        row.addWidget(self.threshold_box)
        action = QWidgetAction(self.menu)
        action.setDefaultWidget(box)
        self.menu.addAction(action)
        box = QWidget()
        row = QHBoxLayout(box)
        row.setContentsMargins(8, 2, 8, 2)
        row.addWidget(QLabel("Density width"))
        self.width_box = QSpinBox()
        self.width_box.setRange(1, 25)
        self.width_box.setSuffix(" px")
        self.width_box.setToolTip("With the colour 'density': the cells are counted in squares this wide around "
                                  "each pixel (1: the pixel alone); a wider square gives a smoother density")
        self.width_box.valueChanged.connect(self.set_density_width)
        row.addWidget(self.width_box)
        action = QWidgetAction(self.menu)
        action.setDefaultWidget(box)
        self.menu.addAction(action)

    def set_density_width(self, pixels: int) -> None:
        self.density_width = int(pixels)
        if self.width_box.value() != pixels:
            self.width_box.setValue(pixels)
        self.redraw_timer.start()

    def swap_axes(self) -> None:
        """X becomes Y and Y becomes X."""
        x, y = self.cx.currentText(), self.cy.currentText()
        for cb, value in ((self.cx, y), (self.cy, x)):
            cb.blockSignals(True)
            cb.setCurrentText(value)
            cb.blockSignals(False)
        self.set_axes()

    def set_axis_names(self, names: list[str]) -> None:
        """Order of the names in the two axis lists (the axes shown stay)."""
        names = [n for n in names if n in self.sources]
        for cb in (self.cx, self.cy):
            current = cb.currentText()
            if [cb.itemText(i) for i in range(cb.count())] == names:
                continue
            cb.blockSignals(True)
            cb.clear()
            cb.addItems(names)
            cb.setCurrentText(current)
            cb.blockSignals(False)

    def set_threshold(self, percent: int) -> None:
        self.threshold = percent / 100
        if self.threshold_box.value() != percent:
            self.threshold_box.setValue(percent)
        self.redraw_timer.start()

    def colour(self) -> str:
        return next(name for name, a in self.colour_actions.items() if a.isChecked())

    def on_change(self, what: str) -> None:
        if what in (CLUSTERING, SELECTION):
            self.redraw_timer.start()

    def follow_pca(self, pca) -> None:
        """Add the option 'Axes from the PCA' (on): after each fit of the PCA, X is the marker most correlated
        with PC1 and Y another one most correlated with PC2. Choosing an axis by hand turns it off."""
        self.pca = pca
        self.pca_axes = QAction("Axes from the PCA", self, checkable=True)
        self.pca_axes.setToolTip("X: the marker most correlated with PC1; Y: the marker most correlated with PC2 "
                                 "(another one), updated with the PCA")
        self.menu.insertAction(self.menu.actions()[0], self.pca_axes)
        self.menu.insertSeparator(self.menu.actions()[1])
        self.pca_axes.setChecked(True)
        self.pca_axes.toggled.connect(lambda on: on and self.axes_from_pca())
        pca.refitted.connect(self.axes_from_pca)
        self.axes_from_pca()

    def axes_from_pca(self) -> None:
        if not self.pca_axes.isChecked() or self.pca.fitted is None:
            return
        best = best_axes(self.pca.fitted)
        if best is None:
            return
        names = self.s.inputs.names
        x, y = names[best[0]], names[best[1]]
        if (x, y) == (self.cx.currentText(), self.cy.currentText()):
            return
        for cb, value in ((self.cx, x), (self.cy, y)):
            cb.blockSignals(True)
            cb.setCurrentText(value)
            cb.blockSignals(False)
        self.set_axes(auto=True)

    def set_axes(self, *args, auto: bool = False) -> None:
        if not auto and getattr(self, "pca_axes", None) is not None:
            self.pca_axes.setChecked(False)    # chosen by hand
        ax, ay = self.cx.currentText(), self.cy.currentText()
        (a, i), (b, j) = self.sources[ax], self.sources[ay]
        self.xs, self.ys = a[i], b[j]
        order = self.s.order
        self.pw.setLabel("bottom", ax)
        self.pw.setLabel("left", ay)
        self.set_points(order, self.xs[order], self.ys[order])
