"""Pieces shared by the views: plot widgets, colours, the Qt side of the session notifications."""
from __future__ import annotations

import numpy as np
import pyqtgraph as pg
from PySide6.QtCore import QObject, Qt, Signal
from PySide6.QtWidgets import QComboBox, QLabel

from ..io import MAX_CODE

DIM = (225, 225, 225, 255)        # clusters that are not selected
BACKGROUND = (255, 255, 255, 255)
UNASSIGNED = (150, 150, 150, 255)


class Hub(QObject):
    """Session notifications as a Qt signal: views redraw from the event loop, once per change."""
    changed = Signal(str)


def palette(n: int = MAX_CODE + 1) -> np.ndarray:
    """RGBA colour of every code: hues spread by the golden ratio, code 0 (unassigned) in grey."""
    i = np.arange(n)
    h = (i * 0.618034) % 1
    s = np.where(i % 2, 0.75, 0.95)
    v = np.where(i % 3, 0.85, 0.65)

    def channel(m):
        k = (m + h * 6) % 6
        return v - v * s * np.clip(np.minimum(k, 4 - k), 0, 1)

    lut = np.empty((n, 4), np.uint8)
    lut[:, 0], lut[:, 1], lut[:, 2] = (255 * channel(5)), (255 * channel(3)), (255 * channel(1))
    lut[:, 3] = 255
    lut[0] = UNASSIGNED
    return lut


def diverging(n: int = 256) -> np.ndarray:
    """Blue - white - red lookup table (n x 4), for values centred on 0."""
    t = np.linspace(-1, 1, n)[:, None]
    blue, white, red = np.array([33, 102, 172.]), np.array([247, 247, 247.]), np.array([178, 24, 43.])
    rgb = np.where(t < 0, white + (blue - white) * -t, white + (red - white) * t)
    return np.hstack([rgb, np.full((n, 1), 255.)]).round().astype(np.uint8)


def cluster_name(session, code: int, width: int = 14) -> str:
    label = session.label(code)
    return f"{code} {label[:width]}" if label else str(code)


def plot_widget() -> pg.PlotWidget:
    """A white plot with black axes, without the pyqtgraph menu and buttons."""
    pw = pg.PlotWidget(background="w")
    pw.hideButtons()
    pw.setMenuEnabled(False)
    for name in ("left", "bottom"):
        ax = pw.getAxis(name)
        ax.setPen("k")
        ax.setTextPen("k")
    return pw


def small_combo(items=(), chars: int = 3) -> QComboBox:
    """A combo box whose long items never widen its dock (the list still shows them in full)."""
    cb = QComboBox()
    cb.addItems(list(items))
    cb.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
    cb.setMinimumContentsLength(chars)
    return cb


def coming(what: str) -> QLabel:
    label = QLabel(f"{what}\n(not available yet)")
    label.setAlignment(Qt.AlignmentFlag.AlignCenter)
    label.setWordWrap(True)
    label.setEnabled(False)
    return label


def tick_step(count: int, pixels: float, per_label: float) -> int:
    """Show one label every `step` items so that labels get `per_label` pixels each."""
    room = max(int(pixels // per_label), 1)
    return max(1, -(-count // room))


def ctrl(ev) -> bool:
    return bool(ev.modifiers() & Qt.KeyboardModifier.ControlModifier)
