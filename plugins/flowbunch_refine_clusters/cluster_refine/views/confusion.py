"""Confusion matrix: the clusters being edited (rows) against a reference clustering (columns), matching clusters
on the diagonal (Hungarian assignment). A click on a square selects the cells shared by the two clusters."""
from __future__ import annotations

import numpy as np
import pyqtgraph as pg
from PySide6.QtCore import QRectF, Qt, QTimer
from PySide6.QtWidgets import QHBoxLayout, QLabel, QVBoxLayout, QWidget

from ..model.confusion import Confusion, confusion
from ..model.session import CLUSTERING, Session
from .common import Hub, ctrl, plot_widget, small_combo, tick_step

DISPLAYS = {"counts": "cells", "row": "% of the edited cluster (row)", "col": "% of the reference cluster (column)"}
LABEL_PIXELS = 22                 # room for one tick label
TEXT_W, TEXT_H, TEXT_MAX = 30, 15, 900   # numbers in the squares: smallest square, most squares


def blues(n: int = 256) -> np.ndarray:
    t = np.linspace(0, 1, n)[:, None]
    rgb = np.array([255, 255, 255.]) + (np.array([8, 48, 107.]) - 255) * t
    return np.hstack([rgb, np.full((n, 1), 255.)]).round().astype(np.uint8)


class ConfusionView(QWidget):
    def __init__(self, session: Session, hub: Hub):
        super().__init__()
        self.s = session
        self.c: Confusion | None = None
        self._key = None
        self.texts: list[pg.TextItem] = []
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(2)
        bar = QHBoxLayout()
        bar.addWidget(QLabel("vs"))
        self.reference = small_combo([c.name for c in session.inputs.clusterings], chars=6)
        self.reference.setToolTip("Reference clustering (columns); the rows are the clustering being edited")
        bar.addWidget(self.reference, 1)
        self.display = small_combo(chars=6)
        for key, text in DISPLAYS.items():
            self.display.addItem(text, key)
        self.display.setToolTip("What the squares show")
        bar.addWidget(self.display, 1)
        lay.addLayout(bar)
        self.pw = plot_widget()
        self.pw.setToolTip("Click a square: select the cells shared by the two clusters (Ctrl: add them)")
        self.vb = self.pw.getViewBox()
        self.vb.invertY(True)
        self.vb.setMouseEnabled(False, False)
        self.img = pg.ImageItem(axisOrder="row-major")
        self.img.setLookupTable(blues())
        self.vb.addItem(self.img)
        self.marks = pg.ScatterPlotItem(symbol="t2", size=10, brush=pg.mkBrush(220, 0, 0), pen=None)
        self.vb.addItem(self.marks)
        lay.addWidget(self.pw, 1)
        self.info = QLabel()
        self.info.setWordWrap(True)
        lay.addWidget(self.info)
        self.timer = QTimer(self, singleShot=True, interval=0)
        self.timer.timeout.connect(self.refresh)
        hub.changed.connect(self.on_change)
        self.reference.currentIndexChanged.connect(lambda *a: self.timer.start())
        self.display.currentIndexChanged.connect(lambda *a: self.timer.start())
        self.pw.scene().sigMouseClicked.connect(self.clicked)
        self.pw.scene().sigMouseMoved.connect(self.hover)
        self.vb.sigResized.connect(lambda *a: self.ticks())
        self._source = session.clustering.name
        self.reference.setCurrentText(self._source)
        self.refresh()

    def on_change(self, what: str) -> None:
        if what == CLUSTERING and self.s.clustering.name != self._source:
            self._source = self.s.clustering.name              # a new copy: compare with its source
            self.reference.setCurrentText(self._source)
        self.timer.start()

    def mode(self) -> str:
        return self.display.currentData()

    def reference_codes(self) -> np.ndarray:
        return self.s.inputs.clustering(self.reference.currentText()).codes

    def values(self) -> np.ndarray:
        c = self.c
        return {"counts": c.counts, "row": c.row_percent(), "col": c.col_percent()}[self.mode()]

    def refresh(self) -> None:
        s = self.s
        key = (s.codes_version, self.reference.currentText())
        if key != self._key:
            self._key = key
            self.c = confusion(s.codes, self.reference_codes())
        c, v = self.c, self.values()
        if self.mode() == "counts":
            img = np.log10(1 + v) / max(np.log10(1 + v.max(initial=0)), 1e-9)
        else:
            img = v / 100
        self.img.setImage(img.astype(np.float32), levels=(0, 1), autoLevels=False)
        self.img.setRect(QRectF(0, 0, img.shape[1], img.shape[0]))
        sel = [i for i, code in enumerate(c.rows) if code in s.clusters]
        self.marks.setData([-0.5] * len(sel), [i + 0.5 for i in sel])
        self.vb.setRange(xRange=(-1, max(img.shape[1], 1)), yRange=(0, max(img.shape[0], 1)), padding=0)
        self.pw.setLabel("left", f"{s.clustering.name}, edited")
        self.pw.setLabel("bottom", self.reference.currentText())
        self.info.setText(f"{c.matched} matched pairs on the diagonal. Point at a square to read it")
        self.ticks()

    def ticks(self) -> None:
        c = self.c
        if c is None:
            return
        step = tick_step(len(c.rows), self.vb.height(), LABEL_PIXELS * 0.7)
        self.pw.getAxis("left").setTicks([[(i + 0.5, str(k)) for i, k in enumerate(c.rows)][::step]])
        step = tick_step(len(c.cols), self.vb.width(), LABEL_PIXELS)
        self.pw.getAxis("bottom").setTicks([[(i + 0.5, str(k)) for i, k in enumerate(c.cols)][::step]])
        self.numbers()

    def numbers(self) -> None:
        """The value in each square, when the squares are large enough."""
        for t in self.texts:
            self.vb.removeItem(t)
        self.texts = []
        c = self.c
        r, k = c.counts.shape
        if not r or not k or r * k > TEXT_MAX:
            return
        if self.vb.width() / (k + 1) < TEXT_W or self.vb.height() / r < TEXT_H:
            return
        v = self.values()
        light = (np.log10(1 + v) / max(np.log10(1 + v.max(initial=0)), 1e-9) if self.mode() == "counts"
                 else v / 100) < 0.55
        for i in range(r):
            for j in range(k):
                if v[i, j] <= 0:
                    continue
                text = f"{int(v[i, j])}" if self.mode() == "counts" else f"{v[i, j]:.0f}"
                t = pg.TextItem(text, color="k" if light[i, j] else "w", anchor=(0.5, 0.5))
                t.setPos(j + 0.5, i + 0.5)
                self.vb.addItem(t)
                self.texts.append(t)

    def square(self, pos) -> tuple[int, int] | None:
        if self.c is None or not self.vb.sceneBoundingRect().contains(pos):
            return None
        p = self.vb.mapSceneToView(pos)
        i, j = int(np.floor(p.y())), int(np.floor(p.x()))
        if 0 <= i < len(self.c.rows) and 0 <= j < len(self.c.cols):
            return i, j
        return None

    def describe(self, i: int, j: int) -> str:
        c = self.c
        a, b = int(c.rows[i]), int(c.cols[j])
        n = int(c.counts[i, j])
        return (f"edited {a} x {self.reference.currentText()} {b}: {n:,} cells, "
                f"{c.row_percent()[i, j]:.1f}% of {a}, {c.col_percent()[i, j]:.1f}% of {b}")

    def hover(self, pos) -> None:
        ij = self.square(pos)
        if ij is not None:
            self.info.setText(self.describe(*ij))

    def select_square(self, i: int, j: int, add: bool = False) -> None:
        a, b = int(self.c.rows[i]), int(self.c.cols[j])
        cells = np.flatnonzero((self.s.codes == a) & (self.reference_codes() == b))
        if len(cells):
            self.s.select_cells(cells, "add" if add else "replace")

    def clicked(self, ev) -> None:
        if ev.button() != Qt.MouseButton.LeftButton:
            return
        ij = self.square(ev.scenePos())
        if ij is not None:
            self.select_square(*ij, add=ctrl(ev))
