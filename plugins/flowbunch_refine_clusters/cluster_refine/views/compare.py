"""Comparison of the selected clusters (rows) on the markers in use (columns), in four displays.

The reference is the plain mean of the medians of the selected clusters, or all the cells when one cluster is
selected. IQR_marker is the reference spread of each marker (see model.compare); markers whose IQR_marker is the
floor are marked with *."""
from __future__ import annotations

import numpy as np
import pyqtgraph as pg
from PySide6.QtCore import QRectF, Qt, QTimer
from PySide6.QtWidgets import QCheckBox, QHBoxLayout, QLabel, QVBoxLayout, QWidget

from ..model.compare import Comparison, marker_order
from ..model.session import Session
from .common import Hub, cluster_name, ctrl, diverging, plot_widget, small_combo, tick_step
from .heatmap import COLUMN_PIXELS, ROW_PIXELS

DISPLAYS = {
    "scaled": "(median - reference) / IQR_marker",
    "diff": "median - reference",
    "ratio": "spread / IQR_marker",
    "median": "medians, reference on top",
}


class CompareHeatmap(QWidget):
    def __init__(self, session: Session, hub: Hub):
        super().__init__()
        self.s = session
        self.c: Comparison | None = None
        self.values = np.zeros((0, 0))
        self.rows: list[str] = []
        self.cols = np.empty(0, np.int64)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(2)
        bar = QHBoxLayout()
        self.display = small_combo(chars=8)
        for key, text in DISPLAYS.items():
            self.display.addItem(text, key)
        self.display.setToolTip("What the colours show")
        bar.addWidget(self.display, 1)
        self.sort = QCheckBox("Sort")
        self.sort.setToolTip("Sort the markers: the largest (median - reference) / IQR_marker first")
        bar.addWidget(self.sort)
        lay.addLayout(bar)
        self.pw = plot_widget()
        self.pw.setToolTip("Ctrl+click a row: remove the cluster from the selection. "
                           "* IQR_marker is the floor (a marker low in most clusters)")
        self.vb = self.pw.getViewBox()
        self.vb.invertY(True)
        self.vb.setMouseEnabled(False, False)
        self.img = pg.ImageItem(axisOrder="row-major")
        self.vb.addItem(self.img)
        self.empty = pg.TextItem("Select clusters to compare them", color="k", anchor=(0.5, 0.5))
        self.vb.addItem(self.empty)
        lay.addWidget(self.pw, 1)
        self.legend, self.info = QLabel(), QLabel()        # colours; the value under the mouse
        for label in (self.legend, self.info):
            label.setWordWrap(True)
            lay.addWidget(label)
        self.timer = QTimer(self, singleShot=True, interval=0)
        self.timer.timeout.connect(self.refresh)
        hub.changed.connect(lambda what: self.timer.start())
        self.display.currentIndexChanged.connect(lambda *a: self.timer.start())   # not start(index): a delay
        self.sort.toggled.connect(lambda *a: self.timer.start())
        self.pw.scene().sigMouseClicked.connect(self.clicked)
        self.pw.scene().sigMouseMoved.connect(self.hover)
        self.vb.sigResized.connect(lambda *a: self.ticks())
        self.refresh()

    def mode(self) -> str:
        return self.display.currentData()

    def refresh(self) -> None:
        s = self.s
        self.c = c = s.comparison()
        self.empty.setVisible(c is None)
        if c is None:
            self.values, self.rows, self.cols = np.zeros((0, 0)), [], np.empty(0, np.int64)
            self.img.clear()
            self.vb.setRange(xRange=(0, 1), yRange=(0, 1), padding=0)
            self.empty.setPos(0.5, 0.5)
            self.ticks()
            self.legend.setText("")
            self.info.setText("")
            return
        order = marker_order(c.scaled) if self.sort.isChecked() else np.arange(len(c.markers))
        self.cols = c.markers[order]
        names = [cluster_name(s, k) for k in c.clusters]
        mode = self.mode()
        if mode == "median":
            v = np.vstack([c.reference, c.median])[:, order]
            lo, hi = s.inputs.lo[self.cols], s.inputs.hi[self.cols]
            img = (v - lo) / (hi - lo)
            self.rows = ["reference"] + names
            self.img.setLookupTable(pg.colormap.get("viridis").getLookupTable(nPts=256))
            levels, legend = (0, 1), "colour: each marker from its lower to its upper limit"
        else:
            v = {"scaled": c.scaled, "diff": c.diff, "ratio": c.ratio}[mode][:, order]
            img = np.log2(v) if mode == "ratio" else v
            self.rows = names
            finite = np.abs(img[np.isfinite(img)])
            lim = max(float(finite.max()) if finite.size else 0.0, 1e-6)
            self.img.setLookupTable(diverging())
            levels = (-lim, lim)
            legend = (f"blue x{2 ** -lim:.2g} ... red x{2 ** lim:.2g} (white 1)" if mode == "ratio"
                      else f"blue {-lim:.3g} ... red {lim:.3g} (white 0)")
        self.values = v
        self.img.setImage(np.nan_to_num(img, nan=float(np.mean(levels))).astype(np.float32), levels=levels,
                          autoLevels=False)
        self.img.setRect(QRectF(0, 0, img.shape[1], img.shape[0]))
        self.vb.setRange(xRange=(0, img.shape[1]), yRange=(0, img.shape[0]), padding=0)
        self.ticks()
        flagged = int(c.flagged.sum())
        self.legend.setText(f"Reference: {c.reference_name}. {legend}"
                            + (f". {flagged} markers at the floor (*)" if flagged else ""))
        self.info.setText("Point at a square to read its values")

    def ticks(self) -> None:
        names = self.s.inputs.names
        flagged = set(self.c.markers[self.c.flagged].tolist()) if self.c is not None else set()
        step = tick_step(len(self.rows), self.vb.height(), ROW_PIXELS)
        self.pw.getAxis("left").setTicks([[(i + 0.5, r) for i, r in enumerate(self.rows)][::step]])
        step = tick_step(len(self.cols), self.vb.width(), COLUMN_PIXELS)
        self.pw.getAxis("bottom").setTicks(
            [[(i + 0.5, names[j] + ("*" if j in flagged else "")) for i, j in enumerate(self.cols)][::step]])

    def cell(self, pos) -> tuple[int, int] | None:
        if self.c is None or not self.vb.sceneBoundingRect().contains(pos):
            return None
        p = self.vb.mapSceneToView(pos)
        r, k = int(np.floor(p.y())), int(np.floor(p.x()))
        if 0 <= r < len(self.rows) and 0 <= k < len(self.cols):
            return r, k
        return None

    def describe(self, r: int, k: int) -> str:
        """Text for the value at row r, column k of the display."""
        c, j = self.c, int(self.cols[k])
        col = int(np.flatnonzero(c.markers == j)[0])
        name = self.s.inputs.names[j]
        mode = self.mode()
        if mode == "median" and r == 0:
            return f"reference, {name}: {c.reference[col]:.3g} ({c.reference_name})"
        i = r - 1 if mode == "median" else r
        code = int(c.clusters[i])
        ref = c.median[i, col] - c.diff[i, col]
        text = (f"{cluster_name(self.s, code, 30)}, {name}: median {c.median[i, col]:.3g}, reference {ref:.3g}, "
                f"spread {c.ratio[i, col] * self.s.iqr_marker[j]:.3g}, IQR_marker {self.s.iqr_marker[j]:.3g}")
        if mode != "median":
            text += f" -> {DISPLAYS[mode]} = {self.values[r, k]:.3g}"
        return text

    def hover(self, pos) -> None:
        rk = self.cell(pos)
        if rk is not None:
            self.info.setText(self.describe(*rk))

    def clicked(self, ev) -> None:
        if ev.button() != Qt.MouseButton.LeftButton or not ctrl(ev):
            return
        rk = self.cell(ev.scenePos())
        if rk is None:
            return
        r = rk[0] - (1 if self.mode() == "median" else 0)
        if r >= 0:
            self.s.select_clusters([int(self.c.clusters[r])], add=True)
