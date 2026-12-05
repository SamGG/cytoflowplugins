"""2D view of all the cells: two axes (embedding axes or markers), coloured by cluster or by density."""
from __future__ import annotations

import numpy as np
import pyqtgraph as pg
from PySide6.QtCore import QRectF, Qt, QTimer
from PySide6.QtWidgets import QComboBox, QHBoxLayout, QVBoxLayout, QWidget

from ..model.raster import raster
from ..model.session import CLUSTERING, SELECTION, Session
from .common import BACKGROUND, DIM, Hub, ctrl, plot_widget

COLOURS = ("cluster", "density")


class Plot2D(QWidget):
    def __init__(self, session: Session, hub: Hub, lut: np.ndarray, x: str, y: str, colour: str = "cluster"):
        super().__init__()
        self.s, self.lut = session, lut
        self.sources = {}                     # axis name -> (array, row)
        for e in session.inputs.embeddings:
            for a, axis in enumerate(e.axes):
                self.sources[axis] = (e.xy, a)
        for j, name in enumerate(session.inputs.names):
            self.sources.setdefault(name, (session.inputs.x, j))
        names = list(self.sources)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(2)
        bar = QHBoxLayout()
        self.cx, self.cy, self.cc = QComboBox(), QComboBox(), QComboBox()
        for cb, items, value in ((self.cx, names, x), (self.cy, names, y), (self.cc, COLOURS, colour)):
            cb.addItems(items)
            cb.setCurrentText(value if value in items else items[0])
            bar.addWidget(cb)
        self.cx.setToolTip("Horizontal axis")
        self.cy.setToolTip("Vertical axis")
        self.cc.setToolTip("Colour of the cells")
        bar.addStretch()
        lay.addLayout(bar)
        self.pw = plot_widget()
        self.pw.setToolTip("Click: select the cluster of a cell (Ctrl: add or remove). Drag: move. "
                           "Wheel: zoom. Double-click: whole view.")
        self.vb = self.pw.getViewBox()
        self.vb.disableAutoRange()
        self.img = pg.ImageItem(axisOrder="row-major")
        self.vb.addItem(self.img)
        lay.addWidget(self.pw)

        self.key = None                        # view for which owner was computed
        self.owner = self.pix = None
        self.size = (0, 0)
        self.redraw_timer = QTimer(self, singleShot=True, interval=0)
        self.redraw_timer.timeout.connect(self.redraw)
        self.range_timer = QTimer(self, singleShot=True, interval=30)
        self.range_timer.timeout.connect(self.redraw)
        self.vb.sigRangeChanged.connect(lambda *a: self.range_timer.start())
        self.pw.scene().sigMouseClicked.connect(self.clicked)
        hub.changed.connect(self.on_change)
        self.cx.currentIndexChanged.connect(self.set_axes)
        self.cy.currentIndexChanged.connect(self.set_axes)
        self.cc.currentIndexChanged.connect(self.redraw_timer.start)
        self.set_axes()

    def on_change(self, what: str) -> None:
        if what in (CLUSTERING, SELECTION):
            self.redraw_timer.start()

    def set_axes(self, *args) -> None:
        ax, ay = self.cx.currentText(), self.cy.currentText()
        (a, i), (b, j) = self.sources[ax], self.sources[ay]
        self.xs, self.ys = a[i], b[j]
        order = self.s.order
        self.px, self.py = self.xs[order], self.ys[order]
        self.key = None
        self.pw.setLabel("bottom", ax)
        self.pw.setLabel("left", ay)
        self.whole_view()

    def whole_view(self) -> None:
        def span(v):
            v = v[np.isfinite(v)]
            if not len(v):
                return (0.0, 1.0)
            lo, hi = np.percentile(v, [0.1, 99.9])
            return (lo, hi) if hi > lo else (lo - 0.5, hi + 0.5)
        self.vb.setRange(xRange=span(self.px), yRange=span(self.py), padding=0.02)
        self.redraw_timer.start()

    def redraw(self) -> None:
        (x0, x1), (y0, y1) = self.vb.viewRange()
        dpr = self.devicePixelRatioF()
        w, h = max(int(self.vb.width() * dpr), 2), max(int(self.vb.height() * dpr), 2)
        key = (x0, x1, y0, y1, w, h)
        if key != self.key:                    # positions changed: which cell is in which pixel
            self.owner, self.pix = raster(self.px, self.py, (x0, y0, x1, y1), w, h)
            self.key, self.size = key, (w, h)
        owner = self.owner
        drawn = owner >= 0
        rgba = np.empty((w * h, 4), np.uint8)
        rgba[:] = BACKGROUND
        if self.cc.currentText() == "density":
            v = np.log1p(np.bincount(self.pix, minlength=w * h).astype(np.float32))
            v /= max(float(v.max()), 1.0)
            lut = pg.colormap.get("inferno").getLookupTable(nPts=256, alpha=True)
            rgba[drawn] = lut[(v[drawn] * 255).astype(np.int32)]
        else:
            lut = self.lut
            if self.s.clusters:
                lut = np.empty_like(self.lut)
                lut[:] = DIM
                sel = [c for c in self.s.clusters if 0 <= c < len(lut)]
                lut[sel] = self.lut[sel]
            rgba[drawn] = lut[self.s.ocodes[owner[drawn]]]
        self.img.setImage(rgba.reshape(h, w, 4), autoLevels=False)
        self.img.setRect(QRectF(x0, y0, x1 - x0, y1 - y0))

    def cluster_at(self, x: float, y: float) -> int | None:
        """Cluster of the cell drawn at a point of the view, None if no cell is drawn there."""
        if self.key is None:
            return None
        x0, x1, y0, y1, w, h = self.key
        ix, iy = int((x - x0) / (x1 - x0) * w), int((y - y0) / (y1 - y0) * h)
        if 0 <= ix < w and 0 <= iy < h and self.owner[iy * w + ix] >= 0:
            return int(self.s.ocodes[self.owner[iy * w + ix]])
        return None

    def clicked(self, ev) -> None:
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
